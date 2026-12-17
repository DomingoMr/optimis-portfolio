#!/usr/bin/env python3
"""Diagnose the local Optimis snapshot using disposable data and loopback services.

No CSV datasets or .env files are loaded. Geocoding is deterministic and OSRM is a
local HTTP stub; FastAPI, PostgreSQL, OR-Tools, coordinator and PDF generation are real.
Requires the project requirements plus pypdf and a loopback PostgreSQL service whose
PGUSER can create databases. Set PGHOST, PGPORT, PGUSER and PGPASSWORD explicitly.
"""

import argparse
import copy
import io
import json
import os
import secrets
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse, urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
API_PORT = 18083
OSRM_PORT = 5001


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def serve_fixture():
    """Private test entry point, never a deployment command."""
    parsed = urlparse(os.environ.get("DATABASE_URL", ""))
    require(os.environ.get("OPTIMIS_DIAGNOSTIC") == "1", "Only the diagnostic runner starts this fixture")
    require(parsed.hostname == "127.0.0.1" and parsed.path.startswith("/optimis_diagnostico_"),
            "The fixture requires its own loopback diagnostic database")
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    sys.path.insert(0, str(ROOT / "app"))
    import requests
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from services import optimizacion_service

    actual_request = requests.Session.request

    def loopback_only(self, method, url, **kwargs):
        require(urlparse(url).hostname in {"localhost", "127.0.0.1"}, "External requests are disabled in diagnostics")
        return actual_request(self, method, url, **kwargs)

    requests.Session.request = loopback_only

    class SyntheticGeocoder:
        def obtener_coordenadas(self, addresses):
            return ({address: (-3.7 + index * 0.001, 40.4)
                     for index, address in enumerate(addresses) if address != "MISSING_DEMO"},
                    [address for address in addresses if address == "MISSING_DEMO"])

    optimizacion_service.Geocodificador = SyntheticGeocoder

    class OSRMHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            # OSRM separates coordinates with semicolons; urlparse would treat
            # them as path parameters and truncate the coordinate list.
            parsed_path = urlsplit(self.path).path
            if not parsed_path.startswith(("/table/v1/foot/", "/table/v1/driving/")):
                self.send_error(404)
                return
            size = len(parsed_path.rsplit("/", 1)[-1].split(";"))
            payload = json.dumps({"code": "Ok", "durations": [
                [0 if left == right else 120 for right in range(size)] for left in range(size)
            ]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", OSRM_PORT), OSRMHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    from server import app
    import uvicorn
    try:
        uvicorn.run(app, host="127.0.0.1", port=API_PORT, log_level="warning", access_log=False)
    finally:
        server.shutdown()
        server.server_close()


def diagnose(log_dir, *, demo_evidence=False):
    import psycopg2
    from psycopg2 import sql
    from pypdf import PdfReader

    log_dir = (ROOT / log_dir).resolve()
    require(not log_dir.exists() or not any(log_dir.iterdir()), "Use a new or empty --log-dir")
    log_dir.mkdir(parents=True, exist_ok=True)
    host = os.environ.get("PGHOST", "127.0.0.1")
    require(host in {"127.0.0.1", "localhost"}, "PostgreSQL must be loopback")
    require(os.environ.get("PGUSER") and os.environ.get("PGPASSWORD"), "Set PGUSER and PGPASSWORD")
    port = os.environ.get("PGPORT", "5432")
    require(port.isdigit(), "PGPORT must be numeric")
    for service_port in (API_PORT, OSRM_PORT):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", service_port))
    for font in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "LICENSE_DEJAVU"):
        require((ROOT / "app/assets/fonts" / font).is_file(), "The packaged PDF resource is missing: " + font)

    database = "optimis_diagnostico_" + uuid4().hex[:12]
    user, password = os.environ["PGUSER"], os.environ["PGPASSWORD"]
    operator_token = secrets.token_urlsafe(32)
    connection = psycopg2.connect(host="127.0.0.1", port=int(port), user=user, password=password,
                                  dbname="postgres", connect_timeout=5)
    connection.autocommit = True
    process = None
    handle = None
    created = False
    summary = {"status": "failed", "checks": [], "issues": [], "cleanup": False,
               "network": "loopback only; synthetic geocoder and OSRM HTTP stub"}
    evidence = {
        "schemaVersion": 1,
        "synthetic": True,
        "routingFixture": {"offDiagonalSeconds": 120, "coordinates": "synthetic"},
        "dataset": {"project": {}, "workers": [], "users": []},
        "plans": {},
        "cases": {},
        "exchanges": [],
    } if demo_evidence else None
    evidence_pdfs = {}
    opener = build_opener(ProxyHandler({}))
    started = time.monotonic()

    def check(label, condition=True):
        require(condition, label)
        summary["checks"].append(label)
        print("PASS", label, flush=True)

    def request(path, method="GET", body=None, expected=200, timeout=180, *, authenticate=True, extra_headers=None):
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if authenticate:
            headers["Authorization"] = "Bearer " + operator_token
        headers.update(extra_headers or {})
        req = Request(f"http://127.0.0.1:{API_PORT}" + path, method=method, headers=headers,
                      data=json.dumps(body).encode() if body is not None else None)
        try:
            response = opener.open(req, timeout=timeout)
        except HTTPError as error:
            response = error
        with response:
            content = response.read()
            if evidence is not None:
                # Registrar únicamente el contrato HTTP sintético. Nunca incluir
                # cabeceras, credenciales ni el entorno del proceso.
                evidence["exchanges"].append({
                    "method": method,
                    "path": path,
                    "status": response.status,
                    "requestJson": copy.deepcopy(body),
                    "responseType": response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower(),
                })
            detail = content.decode(errors="replace")[:1200].replace(password, "[redacted]") if response.status >= 400 else ""
            require(response.status == expected, f"{method} {path}: expected {expected}, got {response.status}; {detail}")
            parsed_content = (None if not content else json.loads(content)
                              if response.headers.get("Content-Type", "").startswith("application/json")
                              else content)
            return parsed_content, response.headers

    def project(name, *, capture_evidence=False):
        result, _ = request("/proyectos/", "POST", {"nombre": name, "sede_central": "SEDE_DEMO"}, 201)
        if capture_evidence and evidence is not None:
            evidence["dataset"]["project"] = {
                key: result[key] for key in ("nombre", "sede_central")
            }
        return result["id"]

    def worker(project_id, name="W1", *, capture_evidence=False):
        result, _ = request(f"/proyectos/{project_id}/trabajadores/", "POST", {
            "nombre": name, "turno_1_inicio": "08:00", "turno_1_fin": "14:00",
        }, 201)
        if capture_evidence and evidence is not None:
            evidence["dataset"]["workers"].append(copy.deepcopy(result))
        return result["id"]

    def beneficiary(project_id, name, address, hour="09:00", *, capture_evidence=False):
        result = request(f"/proyectos/{project_id}/usuarios/", "POST", {
            "nombre": name, "direccion": address, "restriccion": "hard", "trabajadores_fijos": ["W1"],
            "visitas": [{"dia_semana": "lunes", "hora": hour, "duracion_minutos": 30, "flexibilidad_minutos": 0}],
        }, 201)[0]
        if capture_evidence and evidence is not None:
            evidence["dataset"]["users"].append(copy.deepcopy(result))
        return result

    try:
        with connection.cursor() as cursor:
            cursor.execute("SHOW server_version")
            summary["postgresVersion"] = cursor.fetchone()[0]
            cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            created = True
        env = {key: value for key, value in os.environ.items()
               if key in {"PATH", "HOME", "TMPDIR", "LANG", "LC_ALL"}}
        env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHON_DOTENV_DISABLED": "1",
                    "OPTIMIS_API_TOKEN": operator_token, "OPTIMIS_DOCS_ENABLED": "true",
                    "OPTIMIS_AUTO_CREATE_SCHEMA": "false", "OPTIMIS_MAX_BODY_BYTES": "4096",
                    "OPTIMIS_CORS_ORIGINS": "https://frontend.test",
                    "OPTIMIS_DIAGNOSTIC": "1", "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1",
                    "DATABASE_URL": f"postgresql+psycopg2://{quote(user, safe='')}:{quote(password, safe='')}@127.0.0.1:{port}/{database}"})
        # Bootstrap the freshly created database with the real, versioned schema.
        # The API starts with auto-create disabled, matching normal deployment.
        with (log_dir / "migrations.log").open("w") as migration_log:
            migration = subprocess.run(
                [sys.executable, "-m", "alembic", "-c", str(ROOT / "app/alembic.ini"), "upgrade", "head"],
                cwd=ROOT, env=env, stdout=migration_log, stderr=subprocess.STDOUT, timeout=45,
            )
        require(migration.returncode == 0, "Alembic upgrade failed; inspect migrations.log")
        check("Fresh PostgreSQL schema created by Alembic with API auto-create disabled")
        summary["schemaBootstrap"] = "alembic upgrade head; OPTIMIS_AUTO_CREATE_SCHEMA=false"
        handle = (log_dir / "api.log").open("w")
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--serve"],
            cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + 40
        while True:
            require(process.poll() is None, "API exited during startup; inspect api.log")
            try:
                health, _ = request("/", timeout=3, authenticate=False)
                break
            except (OSError, URLError):
                require(time.monotonic() < deadline, "API startup timed out")
                time.sleep(0.25)
        check("FastAPI startup and health", health["status"] == "ok")
        request("/proyectos/", expected=401, authenticate=False)
        request("/proyectos/", expected=401, authenticate=False, extra_headers={"Authorization": "Bearer invalid"})
        request("/openapi.json", expected=401, authenticate=False)
        check("Data and OpenAPI reject missing or invalid operator credentials")
        _, headers = request("/proyectos/", "OPTIONS", authenticate=False,
            extra_headers={"Origin": "https://frontend.test", "Access-Control-Request-Method": "POST",
                           "Access-Control-Request-Headers": "authorization,content-type"})
        check("CORS allows only configured origin without cookies",
              headers.get("Access-Control-Allow-Origin") == "https://frontend.test"
              and not headers.get("Access-Control-Allow-Credentials"))
        request("/proyectos/", "OPTIONS", expected=400, authenticate=False,
            extra_headers={"Origin": "https://evil.test", "Access-Control-Request-Method": "POST"})
        request("/", expected=400, authenticate=False, extra_headers={"Host": "evil.test"})
        check("Untrusted origins and hosts are rejected")
        api_schema, _ = request("/openapi.json")
        check("OpenAPI schema", "/proyectos/{proyecto_id}/optimizar" in api_schema["paths"])
        page, _ = request("/docs")
        check("Swagger HTML", b"swagger" in page.lower())
        rejected, _ = request("/proyectos/", "POST", {"nombre": "PRIVATE_INPUT_DEMO", "sede_central": {}}, 422)
        check("Validation response omits private inputs", "PRIVATE_INPUT_DEMO" not in json.dumps(rejected) and '"input"' not in json.dumps(rejected))
        request("/proyectos/", "POST", {"nombre": "x" * 5000, "sede_central": "SEDE_DEMO"}, 413)
        check("Oversized body rejected before persistence")
        request("/proyectos/missing", expected=404)
        check("Missing project returns 404")

        identifier = project("PROYECTO_DEMO_ñ_🚀", capture_evidence=demo_evidence)
        worker_id = worker(identifier, capture_evidence=demo_evidence)
        first = beneficiary(identifier, "DEMO_A", "DIRECCION_A", capture_evidence=demo_evidence)
        beneficiary(identifier, "DEMO_B", "DIRECCION_B", "10:00", capture_evidence=demo_evidence)
        users, _ = request(f"/proyectos/{identifier}/usuarios/")
        check("Project, worker and visits persist", len(users) == 2 and len(users[0]["visitas"]) == 1)
        request(f"/proyectos/{identifier}/optimizar", "POST", {"modo_planificacion": "invalid"}, 422)
        check("Invalid planning mode rejected")
        request(f"/proyectos/{identifier}/optimizar", "POST", {"tiempo_extra_semanal_max_minutos": 1441}, 422)
        request(f"/proyectos/{identifier}/trabajadores/bulk", "POST", [{
            "nombre": "DEMO_WORKER", "turno_1_inicio": "08:00", "turno_1_fin": "12:00",
        }] * 101, 413)
        check("Solver parameters and bulk length are bounded")

        for mode in ("coordinador", "optimizador"):
            start = time.monotonic()
            pdf, headers = request(f"/proyectos/{identifier}/optimizar", "POST", {
                "modo_planificacion": mode, "continuidad_activa": False, "modo_ruta": "walking",
            })
            document = PdfReader(io.BytesIO(pdf))
            text = "\n".join(page.extract_text() or "" for page in document.pages)
            check(f"{mode}: actual PDF with expected synthetic names", pdf.startswith(b"%PDF") and "DEMO_A" in text and "DEMO_B" in text)
            check(f"{mode}: PDF response headers", headers.get("Content-Type", "").startswith("application/pdf") and "attachment" in headers.get("Content-Disposition", ""))
            check(f"{mode}: Unicode project name downloads safely", "filename*=UTF-8''" in headers.get("Content-Disposition", ""))
            (log_dir / f"{mode}.pdf").write_bytes(pdf)
            summary.setdefault("runs", {})[mode] = {"pages": len(document.pages), "durationSeconds": round(time.monotonic() - start, 2)}
            plans, _ = request(f"/proyectos/{identifier}/planificaciones")
            plan = next(item for item in plans if item["parametros"]["modo_planificacion"] == mode)
            check(f"{mode}: two assigned visits and 60 service minutes persisted",
                  plan["resumen"]["resumen_dias"]["lunes"]["asignadas"] == 2
                  and sum(item["minutos_visitas"] for item in plan["resumen"]["stats_trabajadores"].values()) == 60)
            if evidence is not None:
                evidence["plans"][mode] = copy.deepcopy(plan)
        history, _ = request(f"/proyectos/{identifier}/planificaciones")
        check("Both planning runs persisted in PostgreSQL", len(history) == 2 and {p["parametros"]["modo_planificacion"] for p in history} == {"coordinador", "optimizador"})

        partial = project("PARCIAL_DEMO")
        worker(partial)
        beneficiary(partial, "DEMO_VALID", "DIRECCION_A")
        beneficiary(partial, "DEMO_UNKNOWN", "MISSING_DEMO", "10:00")
        partial_pdf, _ = request(f"/proyectos/{partial}/optimizar", "POST", {"modo_planificacion": "coordinador"})
        partial_history, _ = request(f"/proyectos/{partial}/planificaciones")
        monday = partial_history[0]["resumen"]["resumen_dias"]["lunes"]
        check("Partial plan persists its missing-coordinate visit and returns PDF",
              partial_pdf.startswith(b"%PDF") and monday["asignadas"] == 1
              and len(monday["sin_coord"]) == 1 and monday["sin_coord"][0]["nombre_usuario"] == "DEMO_UNKNOWN")
        if evidence is not None:
            evidence["cases"]["missing_coordinates"] = {
                "plan": copy.deepcopy(partial_history[0]), "pdf": "parcial.pdf",
            }
            evidence_pdfs["parcial.pdf"] = partial_pdf

        unknown = project("SIN_COORDENADAS_DEMO")
        worker(unknown)
        beneficiary(unknown, "DEMO_ALL_UNKNOWN", "MISSING_DEMO")
        unknown_pdf, _ = request(f"/proyectos/{unknown}/optimizar", "POST", {"modo_planificacion": "coordinador"})
        unknown_history, _ = request(f"/proyectos/{unknown}/planificaciones")
        monday = unknown_history[0]["resumen"]["resumen_dias"]["lunes"]
        check("All-unknown coordinates yield an explicit unassigned plan",
              unknown_pdf.startswith(b"%PDF") and monday["total"] == 1 and monday["asignadas"] == 0
              and len(monday["sin_coord"]) == 1)

        omitted = project("VISITA_PENDIENTE_DEMO")
        worker(omitted)
        pending, _ = request(f"/proyectos/{omitted}/usuarios/", "POST", {
            "nombre": "DEMO_PENDING", "direccion": "DIRECCION_A", "restriccion": "HARD",
            "trabajadores_fijos": ["ABSENT_WORKER"],
            "visitas": [{"dia_semana": "LUNES", "hora": "09:00", "duracion_minutos": 30, "flexibilidad_minutos": 0}],
        }, 201)
        check("Day and restriction are normalized", pending["restriccion"] == "hard" and pending["visitas"][0]["dia_semana"] == "lunes")
        omitted_pdf, _ = request(f"/proyectos/{omitted}/optimizar", "POST", {"modo_planificacion": "coordinador"})
        omitted_history, _ = request(f"/proyectos/{omitted}/planificaciones")
        pending_summary = omitted_history[0]["resumen"]
        check("Unassignable fixed visits persist without relaxing Friday restrictions",
              omitted_pdf.startswith(b"%PDF") and pending_summary["stats_usuarios"] == {}
              and len(pending_summary["resumen_dias"]["viernes"]["omitidas"]) == 1)
        if evidence is not None:
            evidence["cases"]["unassignable_fixed_worker"] = {
                "plan": copy.deepcopy(omitted_history[0]), "pdf": "no_asignable.pdf",
            }
            evidence_pdfs["no_asignable.pdf"] = omitted_pdf

        request(f"/proyectos/{identifier}/trabajadores/", "POST", {
            "nombre": "INVALID_WORKER", "turno_1_inicio": "99:00", "turno_1_fin": "12:00",
        }, 422)
        request(f"/proyectos/{identifier}/trabajadores/{worker_id}", "PUT", {"turno_1_fin": "07:00"}, 422)
        check("Invalid hours and inverted partial shift update return 422")
        request(f"/proyectos/{identifier}/usuarios/{first['id']}", "PUT", {"trabajadores_fijos": []}, 422)
        check("Partial update cannot remove required fixed workers")
        changed, _ = request(f"/proyectos/{identifier}/usuarios/{first['id']}", "PUT", {
            "visitas": [{"dia_semana": "MARTES", "hora": "10:15", "duracion_minutos": 45}],
        })
        changed_users, _ = request(f"/proyectos/{identifier}/usuarios/")
        persisted_user = next(user for user in changed_users if user["id"] == first["id"])
        check("Visit replacement persists and can be read back",
              len(changed["visitas"]) == 1 and persisted_user["visitas"][0]["dia_semana"] == "martes"
              and persisted_user["visitas"][0]["duracion_minutos"] == 45)

        second = project("SEGUNDO_DEMO")
        projects_page, _ = request("/proyectos/?limit=1&offset=1")
        request("/proyectos/?limit=101", expected=422)
        check("Pagination is bounded", len(projects_page) == 1)
        request(f"/proyectos/{second}/usuarios/{first['id']}", "PUT", {"nombre": "NO_CAMBIAR"}, 404)
        check("Cross-project ID update rejected")
        request(f"/proyectos/{identifier}/usuarios/{first['id']}", "DELETE", expected=204)
        users, _ = request(f"/proyectos/{identifier}/usuarios/")
        check("Delete beneficiary and visits", len(users) == 1)
        updated, _ = request(f"/proyectos/{identifier}/trabajadores/{worker_id}", "PUT", {"turno_1_fin": "15:00"})
        workers, _ = request(f"/proyectos/{identifier}/trabajadores/")
        check("Worker update persisted", updated["turno_1_fin"] == "15:00"
              and next(item for item in workers if item["id"] == worker_id)["turno_1_fin"] == "15:00")
        with psycopg2.connect(host="127.0.0.1", port=int(port), user=user, password=password, dbname=database) as db:
            with db.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM planificaciones")
                check("SQL confirms both complete and three partial plans persisted", cursor.fetchone()[0] == 5)
                cursor.execute("SELECT count(*) FROM visitas_usuario WHERE usuario_id = %s", (first["id"],))
                check("SQL confirms deleted beneficiary visits removed", cursor.fetchone()[0] == 0)
        summary["status"] = "completed_with_findings" if summary["issues"] else "passed"
    except Exception as error:
        summary["error"] = str(error)
    finally:
        cleanup_errors = []
        if process and process.poll() is None:
            try:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                cleanup_errors.append("Could not stop the owned API process")
        if handle:
            handle.close()
        if created:
            try:
                with connection.cursor() as cursor:
                    cursor.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))
            except Exception:
                cleanup_errors.append("Could not remove the diagnostic database")
        connection.close()
        summary["cleanup"] = not cleanup_errors
        if cleanup_errors:
            summary["cleanupErrors"] = cleanup_errors
            summary["status"] = "failed"
        summary["durationSeconds"] = round(time.monotonic() - started, 2)
        # Los snapshots anteriores al CRUD se mantienen en memoria. Publicar el
        # manifiesto solo al completar las 35 comprobaciones y la limpieza real.
        if (evidence is not None and summary["status"] == "passed"
                and len(summary["checks"]) == 35 and summary["cleanup"]):
            for filename, pdf in evidence_pdfs.items():
                (log_dir / filename).write_bytes(pdf)
            (log_dir / "demo-evidence.json").write_text(
                json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        (log_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2), flush=True)
    return 0 if summary["status"] == "passed" else 2 if summary["status"] == "completed_with_findings" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--demo-evidence", action="store_true",
                        help="Conservar snapshots sintéticos y PDFs adicionales tras validar y limpiar los recursos")
    parser.add_argument("--log-dir", default=".local-validation/functional-validation")
    args = parser.parse_args()
    if args.serve:
        serve_fixture()
    else:
        def interrupted(signum, _frame):
            raise RuntimeError(f"Diagnostic interrupted by signal {signum}")
        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        sys.exit(diagnose(args.log_dir, demo_evidence=args.demo_evidence))

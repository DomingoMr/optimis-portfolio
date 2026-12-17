#!/usr/bin/env python3
"""Rehearse Optimis with synthetic data and export an offline presentation.

Default: start a disposable Compose PostgreSQL service, then stop only that
project and remove its volume. --existing-db uses explicit loopback PG* settings.
Neither mode loads .env or historical CSV files. The API and solver run natively.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
EXPORTS = (
    "summary.json", "demo-evidence.json", "coordinador.pdf", "optimizador.pdf",
    "parcial.pdf", "no_asignable.pdf",
)


class DemoError(RuntimeError):
    """An actionable message containing no credentials or provider responses."""


def prepare_output_dir(value: str) -> Path:
    """Reserve a fresh directory inside ignored local output; never overwrite."""
    target = ROOT / value
    base = ROOT / ".local-validation"
    if ".." in target.parts or target == base or not target.is_relative_to(base):
        raise DemoError("El destino debe estar dentro de .local-validation/.")
    for path in (target, *target.parents):
        if path == ROOT:
            break
        if path.is_symlink():
            raise DemoError("El destino no puede contener enlaces simbólicos.")
    if target.exists():
        raise DemoError("El destino ya existe. Elige un directorio nuevo.")
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    return target


@contextmanager
def temporary_environment(values: dict[str, str]):
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def free_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def database_environment(output: Path, *, existing: bool):
    """Keep credentials in memory and scope Docker cleanup to a unique project."""
    if existing:
        if os.environ.get("PGHOST", "127.0.0.1") not in {"127.0.0.1", "localhost"}:
            raise DemoError("--existing-db solo admite PostgreSQL en loopback.")
        port = os.environ.get("PGPORT", "5432")
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            raise DemoError("PGPORT debe ser un puerto válido.")
        if not all(os.environ.get(key) for key in ("PGUSER", "PGPASSWORD")):
            raise DemoError("Define PGUSER y PGPASSWORD para --existing-db.")
        yield {"mode": "existing-loopback", "projectName": None, "cleanup": True}
        return

    if shutil.which("docker") is None:
        raise DemoError("Se necesita Docker Compose o la opción --existing-db.")
    name = "optimis-demo-" + uuid4().hex[:12]
    port = str(free_loopback_port())
    password = secrets.token_urlsafe(32)
    pg_values = {"PGHOST": "127.0.0.1", "PGPORT": port, "PGUSER": "optimis_demo", "PGPASSWORD": password}
    # Do not let an ambient Compose file, .env, API key or production setting
    # alter the disposable database. Preserve only normal process essentials.
    env = {key: value for key, value in os.environ.items()
           if key in {"PATH", "HOME", "TMPDIR", "LANG", "LC_ALL"}}
    env.update({"POSTGRES_USER": "optimis_demo", "POSTGRES_DB": "postgres",
                "POSTGRES_PASSWORD": password, "OPTIMIS_API_TOKEN": secrets.token_urlsafe(32),
                "COMPOSE_DB_PORT": port})
    command = ["docker", "compose", "--env-file", "/dev/null", "--project-name", name,
               "-f", str(ROOT / "compose.yaml")]
    metadata = {"mode": "owned-compose", "projectName": name, "cleanup": False}
    metadata_path = output / "environment.json"
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n")
    metadata_path.chmod(0o600)
    log_path = output / "database.log"
    with log_path.open("x") as log:
        log_path.chmod(0o600)
        try:
            result = subprocess.run(
                [*command, "up", "--detach", "--no-build", "--wait", "--wait-timeout", "90", "db"],
                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=180,
            )
            if result.returncode:
                raise DemoError("No se pudo iniciar PostgreSQL; consulta database.log.")
            with temporary_environment(pg_values):
                yield metadata
        finally:
            try:
                result = subprocess.run(
                    [*command, "down", "--volumes", "--remove-orphans", "--timeout", "10"],
                    cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=45,
                )
                metadata["cleanup"] = result.returncode == 0
            except (OSError, subprocess.TimeoutExpired) as error:
                metadata["cleanupErrorType"] = type(error).__name__
            finally:
                metadata_path.write_text(json.dumps(metadata, indent=2) + "\n")
            if not metadata["cleanup"]:
                raise DemoError("Falló la limpieza de " + name + "; consulta environment.json y database.log.")


def source_snapshot() -> dict:
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                         stderr=subprocess.DEVNULL, timeout=5).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT,
                                             text=True, stderr=subprocess.DEVNULL, timeout=5).strip())
        return {"commit": commit, "dirty": dirty}
    except (OSError, subprocess.SubprocessError):
        return {"commit": None, "dirty": True}


def rehearse(output: Path, *, existing: bool) -> None:
    # Import only after checking the environment; no database or application is
    # initialized by importing this driver. validate_local sets its own child env.
    from validate_local import diagnose
    from demo_report import render_report

    source = source_snapshot()
    print("Ejecutando API, PostgreSQL, ambos motores y PDF con datos sintéticos…", flush=True)
    print("La búsqueda de OR-Tools puede consumir unos 60 segundos en este caso.", flush=True)
    log_path = output / "rehearsal.log"
    with database_environment(output, existing=existing) as environment:
        with log_path.open("x") as log:
            log_path.chmod(0o600)
            with redirect_stdout(log), redirect_stderr(log):
                code = diagnose(str(output / "validation"), demo_evidence=True)
        if code:
            raise DemoError("La validación no terminó correctamente; consulta rehearsal.log y validation/summary.json.")
    # Report only after API, owned database and (if used) Compose resources stop.
    for name in EXPORTS:
        source_file = output / "validation" / name
        if not source_file.is_file() or source_file.is_symlink():
            raise DemoError("Falta una evidencia de la demostración: " + name)
        shutil.copyfile(source_file, output / name)
        (output / name).chmod(0o600)
    render_report(output, source=source, environment=environment)
    print("Demostración completada. API y base de prueba cerradas; recursos propios eliminados.", flush=True)
    print("Informe: " + str(output / "index.html"), flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--existing-db", action="store_true", help="Usar PG* de una instancia de desarrollo en loopback")
    parser.add_argument("--output-dir", default=".local-validation/demo-" + uuid4().hex[:12])
    args = parser.parse_args(argv)
    output = None
    try:
        if any(importlib.util.find_spec(name) is None for name in ("psycopg2", "pypdf", "fastapi")):
            raise DemoError("Instala requirements-validation.txt en el entorno Python 3.13 antes de ejecutar la demo.")
        output = prepare_output_dir(args.output_dir)
        def interrupted(_signum, _frame):
            raise DemoError("Demostración interrumpida; se ha solicitado la limpieza de los recursos propios.")
        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        rehearse(output, existing=args.existing_db)
    except Exception as error:
        if output:
            (output / "failure.json").write_text(json.dumps({"status": "failed", "errorType": type(error).__name__}) + "\n")
        message = str(error) if isinstance(error, DemoError) else "Fallo de la demo (" + type(error).__name__ + ")."
        print(message, file=sys.stderr)
        if output:
            print("Evidencias locales: " + str(output), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

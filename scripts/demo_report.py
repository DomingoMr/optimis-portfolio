"""Render a self-contained, offline report from the completed synthetic HTTP run."""

from __future__ import annotations

from html import escape
import json
import math
from pathlib import Path
from typing import Any


GENERATOR = "optimis-demo-report"
MARKER = "<!-- optimis-demo-report:1 -->"
MODES = {"coordinador": "Coordinador", "optimizador": "OR-Tools"}
CASES = {
    "missing_coordinates": ("Dirección sin coordenadas", "parcial.pdf"),
    "unassignable_fixed_worker": ("Trabajador fijo no disponible", "no_asignable.pdf"),
}
ARTIFACTS = {
    "coordinador.pdf": "PDF · Coordinador",
    "optimizador.pdf": "PDF · OR-Tools",
    "parcial.pdf": "PDF · Resultado parcial",
    "no_asignable.pdf": "PDF · Visita no asignable",
    "demo-evidence.json": "Evidencia HTTP y planes",
    "summary.json": "Resultado de las comprobaciones",
}
FORBIDDEN_KEYS = {"authorization", "proxyauthorization", "cookie", "setcookie", "headers",
                  "password", "passwd", "apitoken", "apikey", "accesstoken", "refreshtoken"}
DAYS = {"lunes": "Lunes", "martes": "Martes", "miercoles": "Miércoles", "jueves": "Jueves", "viernes": "Viernes"}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def public_data(value: Any) -> None:
    """Never render a capture containing headers or credential fields."""
    if isinstance(value, dict):
        for key, child in value.items():
            require(str(key).lower().replace("-", "").replace("_", "") not in FORBIDDEN_KEYS,
                    "La captura contiene un campo de credenciales o cabeceras no permitido.")
            public_data(child)
    elif isinstance(value, list):
        for child in value:
            public_data(child)


def number(value: Any, *, integer: bool = False) -> int | float:
    require(not isinstance(value, bool) and isinstance(value, (int, float)), "Una métrica no es numérica.")
    require(math.isfinite(value) and value >= 0, "Una métrica no es finita o es negativa.")
    require(not integer or isinstance(value, int), "Un contador no es entero.")
    return value


def read_json(root: Path, name: str) -> dict:
    file = root / name
    require(file.is_file() and not file.is_symlink(), "Falta un JSON de evidencia regular.")
    require(file.stat().st_size <= 10_000_000, "La captura supera el tamaño permitido.")
    value = json.loads(file.read_text(encoding="utf-8"))
    require(isinstance(value, dict), "La evidencia debe ser un objeto JSON.")
    return value


def unique_incidents(days: dict, key: str) -> list[dict]:
    unique = {}
    for day, data in days.items():
        records = data.get(key, [])
        require(isinstance(records, list), "Las incidencias deben ser listas.")
        for record in records:
            require(isinstance(record, dict) and isinstance(record.get("visita_id"), str),
                    "Una incidencia no identifica la visita.")
            item = unique.setdefault(record["visita_id"], {
                "visitId": record["visita_id"], "user": str(record.get("nombre_usuario", "")), "days": [],
            })
            item["days"].append(day)
    return list(unique.values())


def plan_data(plan: dict) -> dict:
    require(isinstance(plan, dict), "Falta un plan persistido.")
    summary, parameters = plan.get("resumen"), plan.get("parametros")
    require(isinstance(summary, dict) and isinstance(parameters, dict), "El plan no contiene resumen y parámetros.")
    require(parameters.get("modo_planificacion") in MODES, "El plan no identifica un motor válido.")
    days, workers = summary.get("resumen_dias"), summary.get("stats_trabajadores")
    expected = summary.get("visitas_planificadas_usuario")
    require(isinstance(days, dict) and isinstance(workers, dict) and isinstance(expected, dict),
            "Faltan las estadísticas reales de visitas o trabajadores.")
    assigned = sum(number(worker["n_visitas"], integer=True) for worker in workers.values())
    assigned_by_day = sum(number(day["asignadas"], integer=True) for day in days.values())
    require(assigned == assigned_by_day, "Las asignaciones diarias y por trabajador no coinciden.")
    planned = sum(number(value, integer=True) for value in expected.values())
    require(assigned <= planned, "El plan cuenta más asignaciones que visitas previstas.")
    missing, omitted = unique_incidents(days, "sin_coord"), unique_incidents(days, "omitidas")
    overtime = summary.get("horas_extra", {})
    require(isinstance(overtime, dict), "El presupuesto de horas extra no es un objeto.")
    metrics = {
        "plannedVisits": planned, "assignedVisits": assigned, "unassignedVisits": planned - assigned,
        "serviceMinutes": sum(number(worker["minutos_visitas"]) for worker in workers.values()),
        "travelMinutes": sum(number(worker["minutos_desplazamiento"]) for worker in workers.values()),
        "overtimeMinutes": sum(number(value) for values in overtime.values() for value in values.values()),
        "missingCoordinateVisits": len(missing), "omittedVisitObservations": len(omitted),
        "incidentVisits": len({item["visitId"] for item in missing + omitted}),
    }
    require(bool(assigned) == bool(metrics["serviceMinutes"]), "Visitas y minutos de servicio son incoherentes.")
    calendar = plan.get("calendario")
    require(isinstance(calendar, dict) and all(isinstance(worker_days, dict) and all(isinstance(text, str)
            for text in worker_days.values()) for worker_days in calendar.values()), "El calendario no es válido.")
    return {
        "id": str(plan.get("id", "")), "projectId": str(plan.get("proyecto_id", "")),
        "createdAt": str(plan.get("creada_en", "")), "parameters": parameters,
        "metrics": metrics, "calendar": calendar,
        "incidents": {"missingCoordinates": missing, "omitted": omitted},
    }


def dataset_data(dataset: dict) -> dict:
    require(isinstance(dataset, dict), "Falta el dataset sintético.")
    project, workers, users = dataset.get("project"), dataset.get("workers"), dataset.get("users")
    require(isinstance(project, dict) and isinstance(workers, list) and len(workers) >= 1
            and isinstance(users, list) and len(users) >= 2, "Se necesita al menos un trabajador y dos usuarios.")
    worker_fields = ("id", "nombre", "turno_1_inicio", "turno_1_fin", "turno_2_inicio", "turno_2_fin")
    user_fields = ("id", "nombre", "direccion", "restriccion", "trabajadores_fijos", "trabajadores_preferidos", "visitas")
    require(all(isinstance(item, dict) for item in workers + users), "El dataset no contiene respuestas HTTP válidas.")
    return {"project": {key: project.get(key, "") for key in ("nombre", "sede_central")},
            "workers": [{key: item[key] for key in worker_fields if key in item} for item in workers],
            "users": [{key: item[key] for key in user_fields if key in item} for item in users]}


def fmt(value: Any) -> str:
    return escape(str(value), quote=True)


def metric(value: int | float) -> str:
    return fmt(f"{value:g}".replace(".", ","))


def table(headers: list[str], rows: list[list[str]]) -> str:
    return '<div class="table-scroll"><table><thead><tr>' + "".join("<th>" + fmt(value) + "</th>" for value in headers) + \
        "</tr></thead><tbody>" + "".join("<tr>" + "".join("<td>" + value + "</td>" for value in row) + "</tr>" for row in rows) + "</tbody></table></div>"


def history_html(label: str, plan: dict) -> str:
    details = '<details><summary>Historial y calendario · ' + fmt(label) + '</summary><div class="detail-body">'
    details += '<dl><dt>Plan persistido</dt><dd class="mono">' + fmt(plan["id"]) + "</dd><dt>Creado</dt><dd>" + fmt(plan["createdAt"]) + "</dd></dl>"
    details += '<h4>Parámetros guardados</h4><pre>' + fmt(json.dumps(plan["parameters"], ensure_ascii=False, indent=2)) + '</pre>'
    for worker, worker_days in plan["calendar"].items():
        details += "<h4>" + fmt(worker) + "</h4>"
        for day in sorted(worker_days, key=lambda value: list(DAYS).index(value) if value in DAYS else 99):
            details += '<div class="calendar-day"><strong>' + fmt(DAYS.get(day, day)) + "</strong><pre>" + fmt(worker_days[day]) + "</pre></div>"
    return details + "</div></details>"


CSS = """
:root{color-scheme:light;--navy:#132c46;--teal:#007f78;--ink:#24374a;--muted:#597084;--line:#dce7eb;--wash:#f3f8f9}
*{box-sizing:border-box}body{margin:0;background:#f3f6f9;color:var(--ink);font:16px/1.65 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{max-width:980px;margin:40px auto;background:#fff;border:1px solid var(--line);border-radius:18px;overflow:hidden;box-shadow:0 12px 48px #132c460b}
header{padding:48px 52px 38px;background:var(--navy);color:white;border-bottom:5px solid var(--teal)}.eyebrow{font-size:.76rem;letter-spacing:.18em;font-weight:750;color:#92e0d4;margin:0 0 15px}
h1{font-size:clamp(2rem,4vw,2.85rem);line-height:1.16;letter-spacing:-.04em;margin:0 0 20px;max-width:760px}header p{max-width:760px;color:#d9e7ee;margin:0}
.badges{display:flex;flex-wrap:wrap;gap:8px;margin-top:24px}.badge{display:inline-block;font-size:.76rem;line-height:1.4;padding:6px 11px;border-radius:20px;background:#e6f4f1;color:#075e58;font-weight:700}header .badge{background:#ffffff14;color:#e3fcf4;border:1px solid #ffffff30}
section{padding:32px 52px;border-bottom:1px solid var(--line)}h2{font-size:1.4rem;line-height:1.35;letter-spacing:-.02em;color:var(--navy);margin:0 0 14px}h3{font-size:1.06rem;color:var(--navy);margin:25px 0 10px}h4{font-size:.94rem;color:var(--navy);margin:18px 0 8px}p{margin:10px 0 16px}.muted{color:var(--muted);font-size:.88rem}.lead{font-size:1.06rem}.note{border-left:3px solid var(--teal);background:var(--wash);padding:14px 18px;font-size:.91rem;border-radius:0 8px 8px 0}
.facts{display:flex;flex-wrap:wrap;gap:28px;padding:4px 0 10px}.fact strong{display:block;color:var(--navy);font-size:1.85rem;letter-spacing:-.04em}.fact span{font-size:.85rem;color:var(--muted)}
.table-scroll{overflow-x:auto;border:1px solid var(--line);border-radius:9px;margin:16px 0}table{width:100%;border-collapse:collapse;font-size:.9rem}th{text-align:left;color:var(--navy);background:var(--wash);font-size:.78rem;letter-spacing:.025em}td,th{padding:12px 14px;border-bottom:1px solid var(--line);vertical-align:top}tr:last-child td{border-bottom:0}td{overflow-wrap:anywhere}table td:first-child{font-weight:550}
.case{padding:20px 24px;border:1px solid var(--line);border-radius:10px;margin:18px 0;background:#fcfefe}.case h3{margin:0 0 10px}.case p{margin-bottom:8px}.case .facts{gap:20px}.case .fact strong{font-size:1.4rem}
a{color:var(--teal);text-decoration-thickness:1px;text-underline-offset:3px}.downloads{display:flex;flex-wrap:wrap;gap:10px}.downloads a{display:inline-block;border:1px solid #b7d7d2;border-radius:8px;padding:10px 14px;font-size:.86rem;text-decoration:none;background:#f8fcfb;font-weight:650}a:hover{background:#e8f4f1}a:focus-visible,summary:focus-visible{outline:3px solid #009e91;outline-offset:3px}
details{border:1px solid var(--line);border-radius:9px;margin:12px 0}summary{cursor:pointer;padding:15px 18px;font-weight:650;color:var(--navy);font-size:.92rem}.detail-body{padding:0 18px 18px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font: .8rem/1.6 ui-monospace,SFMono-Regular,Consolas,monospace;background:var(--wash);padding:14px;border-radius:7px;margin:6px 0 12px}.calendar-day{padding:10px 0;border-top:1px solid var(--line)}.calendar-day pre{margin-bottom:0}dl{font-size:.85rem}dt{font-weight:700;color:var(--navy)}dd{margin:0 0 10px;overflow-wrap:anywhere}.mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:.82rem}ul{padding-left:22px}li{margin:6px 0}.checks{font-size:.86rem;color:var(--muted)}footer{padding:24px 52px;color:var(--muted);font-size:.8rem;background:#fbfcfd}
@media(max-width:640px){main{margin:0;border:0;border-radius:0;box-shadow:none}header{padding:34px 24px}section{padding:28px 24px}footer{padding:22px 24px}.case{padding:18px}.facts{gap:20px}td,th{padding:10px;font-size:.82rem}}
@media print{body{background:white}main{margin:0;border:0;box-shadow:none;max-width:none}header{color:var(--navy);background:white}header p{color:var(--ink)}header .badge{color:var(--teal);border-color:var(--line)}section{break-inside:avoid}a{color:var(--ink)}}
"""


def html_report(report: dict) -> str:
    dataset, plans = report["dataset"], report["plans"]
    workers, users = dataset["workers"], dataset["users"]
    checks = report["checks"]
    source, environment = report["source"], report["environment"]
    html = '<!doctype html>\n' + MARKER + '\n<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
    html += '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'; connect-src \'none\'">'
    html += '<title>Optimis · Demostración técnica</title><style>' + CSS + '</style></head><body><main>'
    html += '<header><p class="eyebrow">OPTIMIS / DEMOSTRACIÓN TÉCNICA</p><h1>Del dato de asistencia al horario de trabajo.</h1><p class="lead">Una ejecución trazable del backend: datos sintéticos, dos motores de planificación y resultados guardados en PostgreSQL.</p><div class="badges">'
    html += ''.join('<span class="badge">' + label + '</span>' for label in ('API real', 'PostgreSQL real', 'OR-Tools real', 'Limpieza verificada')) + '</div></header>'
    html += '<section><h2>Una ejecución, evidencia completa</h2><div class="facts">'
    for count, label in ((len(workers), 'trabajadores de ejemplo'), (len(users), 'usuarios de ejemplo'), (len(checks), 'comprobaciones correctas')):
        html += '<div class="fact"><strong>' + metric(count) + '</strong><span>' + label + '</span></div>'
    html += '</div><p class="note">Las direcciones y coordenadas son ficticias. El geocodificador está sustituido y el servidor local de rutas devuelve <strong>120 segundos entre puntos distintos</strong>. No se consulta Google, Nominatim ni un servicio público de rutas.</p>'
    html += '<p>La API, las operaciones de base de datos, los planificadores y la generación de PDF sí se ejecutan. La matriz de rutas comprueba la integración; no representa desplazamientos geográficos reales.</p></section>'
    html += '<section><h2>Datos de entrada</h2><p><strong>Proyecto:</strong> ' + fmt(dataset['project']['nombre']) + '<br><span class="muted">Sede sintética: ' + fmt(dataset['project']['sede_central']) + '</span></p>'
    worker_rows = []
    for worker in workers:
        shifts = str(worker.get('turno_1_inicio', '')) + '–' + str(worker.get('turno_1_fin', ''))
        if worker.get('turno_2_inicio'):
            shifts += ' / ' + str(worker['turno_2_inicio']) + '–' + str(worker.get('turno_2_fin', ''))
        worker_rows.append([fmt(worker.get('nombre', '')), fmt(shifts)])
    html += table(['Trabajador', 'Turnos'], worker_rows)
    user_rows = []
    for user in users:
        visits = '; '.join(str(item.get('dia_semana', '')) + ' ' + str(item.get('hora', '')) + ' · ' + str(item.get('duracion_minutos', '')) + ' min' for item in user.get('visitas', []))
        user_rows.append([fmt(user.get('nombre', '')), fmt(user.get('direccion', '')), fmt(visits)])
    html += table(['Usuario', 'Dirección ficticia', 'Visitas solicitadas'], user_rows) + '</section>'
    html += '<section><h2>Dos motores, el mismo caso</h2><p>El coordinador aplica una heurística determinista; el segundo modo ejecuta OR-Tools. La comparación muestra el resultado observado en esta entrada pequeña.</p>'
    rows = []
    for label, key, unit in [('Visitas previstas', 'plannedVisits', ''), ('Visitas asignadas', 'assignedVisits', ''), ('Minutos de servicio', 'serviceMinutes', ' min'), ('Desplazamiento entre visitas', 'travelMinutes', ' min'), ('Horas extra', 'overtimeMinutes', ' min'), ('Visitas pendientes', 'unassignedVisits', ''), ('Visitas con incidencias observadas', 'incidentVisits', '')]:
        rows.append([fmt(label)] + [metric(plans[mode]['metrics'][key]) + unit for mode in MODES])
    html += table(['Métrica derivada del plan', 'Coordinador', 'OR-Tools'], rows)
    html += '<p class="note">Este caso no mide ahorro comercial, productividad humana ni tiempos reales de desplazamiento. No permite extrapolar una mejora porcentual a una empresa.</p></section>'
    html += '<section><h2>Qué ocurre cuando faltan datos o no hay una asignación válida</h2>'
    descriptions = {'missing_coordinates': 'La visita sin coordenadas queda identificada en el resultado parcial; el servicio válido puede planificarse y persistirse.', 'unassignable_fixed_worker': 'La ausencia del trabajador exigido deja la visita pendiente. El rescate conserva la restricción, también el viernes.'}
    for name, (label, _) in CASES.items():
        case = report['cases'][name]
        values = case['plan']['metrics']
        html += '<article class="case"><h3>' + label + '</h3><p>' + descriptions[name] + '</p><div class="facts">'
        for key, caption in [('assignedVisits', 'asignadas'), ('unassignedVisits', 'pendientes'), ('incidentVisits', 'visitas con incidencias')]:
            html += '<div class="fact"><strong>' + metric(values[key]) + '</strong><span>' + caption + '</span></div>'
        html += '</div><p class="muted">Las omisiones repetidas de una misma visita entre días se cuentan una sola vez.</p></article>'
    html += '</section><section><h2>Historial persistido y calendario real</h2><p class="muted">Contenido recuperado de las respuestas de historial de la API. Se conservan los identificadores, los parámetros y el texto del calendario.</p>'
    for mode, label in MODES.items():
        html += history_html(label, plans[mode])
    for name, (label, _) in CASES.items():
        html += history_html(label, report['cases'][name]['plan'])
    html += '</section><section><h2>Archivos de la ejecución</h2><div class="downloads">'
    html += ''.join('<a href="' + file + '">' + caption + '</a>' for file, caption in ARTIFACTS.items()) + '</div></section>'
    html += '<section><h2>Procedencia y limpieza</h2><dl><dt>Commit de origen</dt><dd class="mono">' + fmt(source['commit'] or 'No disponible') + '</dd><dt>Estado del código</dt><dd>' + ('Con cambios locales' if source['dirty'] else 'Sin cambios locales') + '</dd><dt>Entorno</dt><dd>' + ('Compose propio de esta ejecución' if environment['mode'] == 'owned-compose' else 'PostgreSQL preexistente en loopback') + '</dd>'
    if environment['projectName']:
        html += '<dt>Proyecto Compose</dt><dd class="mono">' + fmt(environment['projectName']) + '</dd>'
    html += '<dt>Recursos temporales</dt><dd>Retirados correctamente. Los PDF y la evidencia local se conservan.</dd></dl><details><summary>Comprobaciones ejecutadas (' + metric(len(checks)) + ')</summary><div class="detail-body"><ul class="checks">' + ''.join('<li>' + fmt(check) + '</li>' for check in checks) + '</ul></div></details>'
    exchanges = report.get('exchanges', [])
    if exchanges:
        rows = [[fmt(item.get('method', '')), fmt(item.get('path', '')), fmt(item.get('status', '')), fmt(item.get('responseType', ''))] for item in exchanges]
        html += '<details><summary>Registro HTTP sin cabeceras</summary><div class="detail-body">' + table(['Método', 'Ruta local', 'Estado', 'Respuesta'], rows) + '</div></details>'
    html += '</section><footer>Optimis · Informe local y autónomo. Sin JavaScript, recursos remotos ni datos de clientes. Las cifras proceden de esta ejecución sintética.</footer></main></body></html>'
    return html


def invalidate_owned_report(root: Path) -> None:
    """Remove an obsolete successful report, never an unrelated user document."""
    index = root / 'index.html'
    if index.is_file() and not index.is_symlink() and MARKER in index.read_text(encoding='utf-8')[:256]:
        index.unlink()
    report = root / 'report.json'
    if report.is_file() and not report.is_symlink():
        try:
            owned = json.loads(report.read_text(encoding='utf-8')).get('generator') == GENERATOR
        except (ValueError, AttributeError):
            owned = False
        if owned:
            report.unlink()


def render_report(output_dir, *, source: dict, environment: dict) -> dict:
    root = Path(output_dir)
    try:
        require(root.is_dir(), 'No existe el directorio de resultados.')
        summary, evidence = read_json(root, 'summary.json'), read_json(root, 'demo-evidence.json')
        for value in (summary, evidence, source, environment):
            public_data(value)
        require(summary.get('status') == 'passed' and summary.get('cleanup') is True,
                'La ejecución debe terminar correctamente y completar su limpieza.')
        require(evidence.get('schemaVersion') == 1 and not isinstance(evidence.get('schemaVersion'), bool)
                and evidence.get('synthetic') is True, 'La evidencia debe declarar esquema 1 y datos sintéticos.')
        routing = evidence.get('routingFixture')
        require(isinstance(routing, dict) and routing.get('coordinates') == 'synthetic'
                and routing.get('offDiagonalSeconds') == 120, 'La captura no acredita la matriz de rutas sintética esperada.')
        require(environment.get('mode') in {'owned-compose', 'existing-loopback'} and environment.get('cleanup') is True,
                'El entorno no acredita una limpieza correcta.')
        require(isinstance(source.get('dirty'), bool) and (source.get('commit') is None or isinstance(source.get('commit'), str)),
                'La procedencia del código no es válida.')
        require(environment.get('projectName') is None or isinstance(environment.get('projectName'), str),
                'El nombre de proyecto no es válido.')
        require(environment['mode'] != 'owned-compose' or bool(environment.get('projectName')),
                'Falta el nombre del proyecto Compose propio.')
        dataset = dataset_data(evidence.get('dataset'))
        plans, cases = evidence.get('plans'), evidence.get('cases')
        require(isinstance(plans, dict) and isinstance(cases, dict), 'Faltan los planes o casos de la captura.')
        normalized_plans = {mode: plan_data(plans.get(mode)) for mode in MODES}
        for mode, plan in normalized_plans.items():
            require(plan['parameters']['modo_planificacion'] == mode, 'El plan no corresponde al motor indicado.')
        normalized_cases = {}
        for name, (_, filename) in CASES.items():
            case = cases.get(name)
            require(isinstance(case, dict) and case.get('pdf') == filename, 'Un caso no enlaza su PDF permitido.')
            normalized_cases[name] = {'plan': plan_data(case.get('plan')), 'pdf': filename}
        require(normalized_cases['missing_coordinates']['plan']['metrics']['missingCoordinateVisits'] > 0,
                'El caso de coordenadas no muestra la incidencia esperada.')
        require(normalized_cases['unassignable_fixed_worker']['plan']['metrics']['unassignedVisits'] > 0,
                'El caso de trabajador fijo no deja ninguna visita pendiente.')
        for filename in ARTIFACTS:
            artifact = root / filename
            require(artifact.is_file() and not artifact.is_symlink(), 'Falta un artefacto local permitido.')
            if filename.endswith('.pdf'):
                with artifact.open('rb') as handle:
                    require(handle.read(5) == b'%PDF-', 'Un artefacto no contiene un PDF.')
        checks = summary.get('checks')
        require(isinstance(checks, list) and all(isinstance(check, str) for check in checks), 'Falta el registro de comprobaciones.')
        report = {'generator': GENERATOR, 'schemaVersion': 1, 'synthetic': True, 'status': 'passed', 'cleanup': True,
                  'routingFixture': {'coordinates': 'synthetic', 'offDiagonalSeconds': routing['offDiagonalSeconds']},
                  'source': {'commit': source.get('commit'), 'dirty': source['dirty']},
                  'environment': {'mode': environment['mode'], 'cleanup': True, 'projectName': environment.get('projectName')},
                  'dataset': dataset, 'plans': normalized_plans, 'cases': normalized_cases, 'checks': checks,
                  'artifacts': list(ARTIFACTS)}
        if 'exchanges' in evidence:
            require(isinstance(evidence['exchanges'], list), 'El registro HTTP no es una lista.')
            report['exchanges'] = [{key: item[key] for key in ('method', 'path', 'status', 'requestJson', 'responseType') if key in item}
                                   for item in evidence['exchanges'] if isinstance(item, dict)]
        html = html_report(report)
        for filename in ('index.html', 'report.json'):
            require(not (root / filename).is_symlink(), 'Un destino de informe es un enlace simbólico.')
            if (root / filename).exists():
                if filename == 'index.html':
                    require(MARKER in (root / filename).read_text(encoding='utf-8')[:256], 'El índice existente no pertenece a esta demostración.')
                else:
                    require(read_json(root, filename).get('generator') == GENERATOR, 'El JSON existente no pertenece a esta demostración.')
        (root / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        (root / 'index.html').write_text(html, encoding='utf-8')
        return report
    except (ValueError, KeyError, TypeError, OSError):
        invalidate_owned_report(root)
        raise

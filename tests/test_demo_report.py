"""Offline rendering uses persisted plan metrics and refuses misleading success."""

import copy
from html.parser import HTMLParser
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from demo_report import ARTIFACTS, render_report


SOURCE = {'commit': 'a' * 40, 'dirty': False}
ENVIRONMENT = {'mode': 'existing-loopback', 'cleanup': True, 'projectName': None}


def plan(mode, assigned=3, planned=3, service=95, travel=7, *, missing=False, omitted=False):
    incident = {'visita_id': 'VISIT_PENDING', 'nombre_usuario': 'DEMO_PENDING'}
    days = {'lunes': {'asignadas': assigned, 'total': planned,
                      'sin_coord': [incident] if missing else [], 'omitidas': [incident] if omitted else []}}
    if omitted:
        for day in ['martes', 'miercoles', 'jueves', 'viernes']:
            days[day] = {'asignadas': 0, 'total': planned, 'sin_coord': [], 'omitidas': [incident]}
    return {'id': 'PLAN_' + mode, 'proyecto_id': 'PROJECT_DEMO', 'creada_en': '2026-12-17T10:00:00Z',
            'parametros': {'modo_planificacion': mode},
            'calendario': {'WORKER_DEMO': {'lunes': '09:00 - Visita A\n10:00 - Visita B'}},
            'resumen': {'resumen_dias': days, 'visitas_planificadas_usuario': {'USER_DEMO': planned},
                        'stats_trabajadores': {'WORKER_DEMO': {'n_visitas': assigned, 'minutos_visitas': service,
                                                              'minutos_desplazamiento': travel}} if assigned else {},
                        'horas_extra': {}}}


class Links(HTMLParser):
    def __init__(self):
        super().__init__(); self.hrefs = []; self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.hrefs.extend(value for key, value in attrs if key == 'href')


class DemoReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.summary = {'status': 'passed', 'cleanup': True, 'checks': ['API and PostgreSQL', 'Planning and PDF']}
        self.evidence = {
            'schemaVersion': 1, 'synthetic': True,
            'routingFixture': {'coordinates': 'synthetic', 'offDiagonalSeconds': 120},
            'dataset': {'project': {'nombre': 'PROJECT_DEMO', 'sede_central': 'SEDE_DEMO'},
                        'workers': [{'id': 'W1', 'nombre': 'WORKER_DEMO', 'turno_1_inicio': '08:00', 'turno_1_fin': '14:00'}],
                        'users': [{'id': name, 'nombre': name, 'direccion': 'SYNTHETIC_' + name,
                                   'visitas': [{'dia_semana': 'lunes', 'hora': '09:00', 'duracion_minutos': 30}]}
                                  for name in ['USER_A', 'USER_B']]},
            'plans': {'coordinador': plan('coordinador'), 'optimizador': plan('optimizador', travel=5)},
            'cases': {'missing_coordinates': {'plan': plan('coordinador', 1, 2, 30, 0, missing=True), 'pdf': 'parcial.pdf'},
                      'unassignable_fixed_worker': {'plan': plan('coordinador', 0, 1, 0, 0, omitted=True), 'pdf': 'no_asignable.pdf'}},
            'exchanges': [{'method': 'POST', 'path': '/proyectos/', 'status': 201, 'requestJson': {'nombre': 'DEMO'}, 'responseType': 'application/json'}],
        }
        for filename in ['coordinador.pdf', 'optimizador.pdf', 'parcial.pdf', 'no_asignable.pdf']:
            (self.root / filename).write_bytes(b'%PDF-1.7\nSynthetic renderer fixture\n')
        self.save()

    def tearDown(self):
        self.temp.cleanup()

    def save(self):
        (self.root / 'summary.json').write_text(json.dumps(self.summary))
        (self.root / 'demo-evidence.json').write_text(json.dumps(self.evidence))

    def render(self, **overrides):
        return render_report(self.root, source=overrides.get('source', SOURCE),
                             environment=overrides.get('environment', ENVIRONMENT))

    def test_metrics_come_from_saved_plans_and_deduplicate_carried_visits(self):
        report = self.render()
        self.assertEqual(report['plans']['coordinador']['metrics']['assignedVisits'], 3)
        self.assertEqual(report['plans']['coordinador']['metrics']['serviceMinutes'], 95)
        self.assertEqual(report['plans']['coordinador']['metrics']['travelMinutes'], 7)
        self.assertEqual(report['plans']['optimizador']['metrics']['travelMinutes'], 5)
        pending = report['cases']['unassignable_fixed_worker']['plan']['metrics']
        self.assertEqual((pending['unassignedVisits'], pending['omittedVisitObservations']), (1, 1))
        self.evidence['plans']['optimizador']['resumen']['stats_trabajadores']['WORKER_DEMO']['minutos_visitas'] = 123
        self.save()
        self.assertEqual(self.render()['plans']['optimizador']['metrics']['serviceMinutes'], 123)
        self.assertEqual(json.loads((self.root / 'report.json').read_text())['routingFixture']['offDiagonalSeconds'], 120)

    def test_html_escapes_all_evidence_contexts_without_executable_content(self):
        attack = '<script>alert("demo")</script><img src="https://remote.test/x" onerror="x">'
        self.evidence['dataset']['project']['nombre'] = attack
        self.evidence['dataset']['workers'][0]['nombre'] = attack
        self.evidence['plans']['coordinador']['calendario'] = {attack: {'lunes': attack}}
        self.evidence['plans']['coordinador']['parametros']['note'] = attack
        self.evidence['exchanges'][0]['path'] = attack
        self.summary['checks'].append(attack)
        self.save()
        self.render(source={'commit': attack, 'dirty': True})
        html = (self.root / 'index.html').read_text()
        parser = Links(); parser.feed(html)
        self.assertNotIn(attack, html)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('script', parser.tags)
        self.assertNotIn('img', parser.tags)
        self.assertEqual(set(parser.hrefs), set(ARTIFACTS))

    def test_failed_or_unclean_execution_cannot_leave_an_old_green_index(self):
        for change in ({'status': 'failed'}, {'cleanup': False}):
            self.summary = {'status': 'passed', 'cleanup': True, 'checks': []}
            self.save(); self.render()
            self.summary.update(change); self.save()
            with self.assertRaises(ValueError):
                self.render()
            self.assertFalse((self.root / 'index.html').exists())
            self.assertFalse((self.root / 'report.json').exists())
        self.summary.update(status='passed', cleanup=True); self.save()
        with self.assertRaises(ValueError):
            self.render(environment={**ENVIRONMENT, 'cleanup': False})

    def test_only_allowed_existing_pdf_links_are_accepted(self):
        self.evidence['cases']['missing_coordinates']['pdf'] = 'https://remote.test/file.pdf'
        self.save()
        with self.assertRaises(ValueError):
            self.render()
        self.evidence['cases']['missing_coordinates']['pdf'] = 'parcial.pdf'; self.save()
        (self.root / 'parcial.pdf').unlink()
        with self.assertRaises(ValueError):
            self.render()
        self.assertFalse((self.root / 'index.html').exists())

    def test_synthetic_schema_route_and_credentials_are_validated(self):
        baseline = copy.deepcopy(self.evidence)
        for path, invalid in [('synthetic', False), ('schemaVersion', 2), ('routingFixture', {'coordinates': 'real', 'offDiagonalSeconds': 120})]:
            self.evidence = copy.deepcopy(baseline); self.evidence[path] = invalid; self.save()
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.render()
        self.evidence = copy.deepcopy(baseline)
        self.evidence['exchanges'][0]['headers'] = {'Authorization': 'synthetic-only'}
        self.save()
        with self.assertRaises(ValueError):
            self.render()

    def test_owned_environment_metadata_and_real_history_are_preserved(self):
        report = self.render(environment={'mode': 'owned-compose', 'cleanup': True, 'projectName': 'optimis-demo-unit'})
        self.assertEqual(report['environment']['projectName'], 'optimis-demo-unit')
        self.assertEqual(report['plans']['coordinador']['calendar'], self.evidence['plans']['coordinador']['calendario'])
        html = (self.root / 'index.html').read_text()
        self.assertIn('PLAN_coordinador', html)
        self.assertIn('optimis-demo-unit', html)
        self.assertIn('no mide ahorro comercial', html)


if __name__ == '__main__':
    unittest.main()

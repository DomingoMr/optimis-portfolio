"""Contratos semanales con modelos sintéticos y servicios geográficos sustituidos."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from core.data_model import GestorDatos
from core.optimizer import ParametrosOptimizacion
from core.weekly_assignment import ParametrosAsignacionSemanal
from services import optimizacion_service as service


class SyntheticGeocoder:
    def obtener_coordenadas(self, addresses):
        return ({address: (-3.7, 40.4) for address in addresses if address != "MISSING_DEMO"},
                [address for address in addresses if address == "MISSING_DEMO"])


class SyntheticRoutes:
    def __init__(self, **_kwargs):
        pass

    def calcular_matriz_tiempos(self, coordinates):
        return [[0 for _ in coordinates] for _ in coordinates]


def demo_manager():
    manager = GestorDatos()
    manager.cargar_trabajador("DEMO_WORKER", [("08:00", "09:00")])
    return manager


def add_user(manager, name, visits, address="DIRECCION_DEMO", fixed=None):
    manager.cargar_usuario_semanal(
        name, address, visits, trabajadores_fijos=fixed or ["DEMO_WORKER"], restriccion="hard",
    )


class PlanningPipelineTests(unittest.TestCase):
    def execute(self, manager, *, mode="coordinador", overtime=0, continuity=False):
        with patch.object(service, "Geocodificador", SyntheticGeocoder), patch.object(service, "MotorOSRM", SyntheticRoutes):
            return service._ejecutar_pipeline_optimizacion(
                manager, "SEDE_DEMO",
                ParametrosOptimizacion(enforzar_continuidad=continuity,
                                       tiempo_limite_pequeno_s=1, tiempo_limite_grande_s=1),
                ParametrosAsignacionSemanal(activar_balanceo=False, tiempo_limite_s=1),
                overtime, continuity, "walking", mode,
            )

    def test_all_ungeocoded_visits_remain_in_daily_summary(self):
        manager = demo_manager()
        add_user(manager, "DEMO_UNKNOWN", [{"dia": "lunes", "hora": "08:00", "duracion": 30}], "MISSING_DEMO")
        with patch.object(SyntheticRoutes, "calcular_matriz_tiempos", side_effect=AssertionError("No valid coordinates")):
            _, summary = self.execute(manager)
        monday = summary["resumen_dias"]["lunes"]
        self.assertEqual((monday["total"], monday["asignadas"]), (1, 0))
        self.assertEqual(monday["sin_coord"][0].nombre_usuario, "DEMO_UNKNOWN")
        self.assertEqual(summary["usuarios_sin_visita"], ["DEMO_UNKNOWN"])

    def test_weekly_overtime_is_shared_across_days_for_both_engines(self):
        for mode in ["coordinador", "optimizador"]:
            with self.subTest(mode=mode):
                manager = demo_manager()
                add_user(manager, "DEMO_LONG", [
                    {"dia": "lunes", "hora": "08:00", "duracion": 90, "flexibilidad": 0},
                    {"dia": "martes", "hora": "08:00", "duracion": 90, "flexibilidad": 0},
                ])
                _, summary = self.execute(manager, mode=mode, overtime=30)
                self.assertEqual(sum(summary["horas_extra"]["DEMO_WORKER"].values()), 30)
                self.assertEqual(sum(row["visitas"] for row in summary["stats_usuarios"].values()), 1)
                self.assertEqual(summary["resumen_dias"]["lunes"]["asignadas"], 1)
                self.assertEqual(summary["resumen_dias"]["martes"]["asignadas"], 0)
                self.assertEqual(len(summary["rescate_info"]), 1)

    def test_friday_does_not_assign_a_fixed_visit_to_another_worker(self):
        manager = demo_manager()
        add_user(manager, "DEMO_FIXED", [{"dia": "viernes", "hora": "08:00", "duracion": 30}], fixed=["ABSENT_WORKER"])
        _, summary = self.execute(manager)
        self.assertEqual(summary["resumen_dias"]["viernes"]["asignadas"], 0)
        self.assertEqual(summary["stats_usuarios"], {})
        self.assertEqual(len(summary["rescate_info"]), 1)

    def test_rescue_cannot_replace_a_better_normal_plan(self):
        manager = demo_manager()
        add_user(manager, "DEMO_A", [{"dia": "viernes", "hora": "08:00", "duracion": 30}])
        add_user(manager, "DEMO_B", [{"dia": "viernes", "hora": "08:00", "duracion": 90}])

        def fake_engine(**kwargs):
            task = kwargs["tareas_validas"][0]
            rescue = kwargs.get("modo_rescate", False)
            visits = [] if rescue else [{
                "usuario_id": task.usuario_id, "usuario": task.nombre_usuario, "trabajador": "DEMO_WORKER",
                "duracion": 30, "desviacion": 0, "flexibilidad": 0,
            }]
            return SimpleNamespace(
                resolver=lambda: {"DEMO_WORKER": "Día Libre" if rescue else "DEMO_A scheduled"},
                visitas_realizadas_dia=visits, horas_extra_dia={}, desplazamientos_dia=[],
                turnos_utilizados_dia={}, asignaciones_dia_detalle={},
                omitidas_dia=kwargs["tareas_validas"] if rescue else kwargs["tareas_validas"][1:],
            )

        with patch.object(service, "_crear_motor_planificacion", side_effect=fake_engine) as factory:
            calendar, summary = self.execute(manager)
        self.assertEqual(factory.call_count, 2)
        self.assertIn("DEMO_A scheduled", calendar["DEMO_WORKER"]["viernes"])
        self.assertEqual(summary["resumen_dias"]["viernes"]["asignadas"], 1)
        self.assertEqual(sum(row["visitas"] for row in summary["stats_usuarios"].values()), 1)


if __name__ == "__main__":
    unittest.main()

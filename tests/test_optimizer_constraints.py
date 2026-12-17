"""Restricciones del optimizador con agendas pequeñas, sintéticas y sin red."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from core.data_model import TareaDiaria, TrabajadorVirtual, Turno
from core.optimizer import OptimizadorRutas, ParametrosOptimizacion


WORKER = "DEMO_WORKER_A"
OTHER_WORKER = "DEMO_WORKER_B"


def shift(code, start, end, worker=WORKER):
    return TrabajadorVirtual(code, worker, Turno(start, end))


def visit(code, start, duration=30, *, user=None, fixed=(WORKER,), locked=None):
    return TareaDiaria(
        visita_id=code, usuario_id=user or code, nombre_usuario=code,
        direccion="DIRECCION_DEMO", duracion_minutos=duration,
        hora_deseada_minutos=start, flexibilidad_minutos=0,
        trabajadores_fijos=list(fixed) if fixed is not None else None,
        trabajadores_preferidos=None, trabajador_bloqueado=locked,
        tipo_restriccion="hard", dia_semana="lunes",
    )


def plan(visits, shifts, *, continuity=True, rescue=False, budgets=None,
         travel_minutes=None, ignore_fixed=False):
    matrix = [[0] * (len(visits) + 1) for _ in range(len(visits) + 1)]
    for (origin, destination), minutes in (travel_minutes or {}).items():
        matrix[origin][destination] = minutes * 60
    planner = OptimizadorRutas(
        matrix, visits, shifts, modo_rescate=rescue,
        max_overtime_por_vehiculo=budgets,
        ignorar_quien=ignore_fixed,
        parametros=ParametrosOptimizacion(
            enforzar_continuidad=continuity,
            tiempo_limite_pequeno_s=1, tiempo_limite_grande_s=1,
        ),
    )
    with redirect_stdout(StringIO()):
        planner.resolver()
    return planner


class OptimizerConstraintTests(unittest.TestCase):
    def test_continuidad_no_obliga_a_omitir_una_visita_factible(self):
        planner = plan(
            [visit("DEMO_FEASIBLE", 540, user="DEMO_USER"),
             visit("DEMO_IMPOSSIBLE", 1320, user="DEMO_USER")],
            [shift("DEMO_SHIFT", 480, 720)], budgets={WORKER: 0},
        )
        self.assertEqual([v["visit_id"] for v in planner.visitas_realizadas_dia], ["DEMO_FEASIBLE"])
        self.assertEqual([v.visita_id for v in planner.omitidas_dia], ["DEMO_IMPOSSIBLE"])

    def test_continuidad_sigue_impidiendo_cambiar_de_trabajador_real(self):
        visits = [visit("DEMO_AM", 480, user="DEMO_USER", fixed=None),
                  visit("DEMO_PM", 900, user="DEMO_USER", fixed=None)]
        shifts = [shift("DEMO_SHIFT_A", 480, 540),
                  shift("DEMO_SHIFT_B", 900, 960, OTHER_WORKER)]
        for continuity, expected in [(True, 1), (False, 2)]:
            with self.subTest(continuity=continuity):
                planner = plan(visits, shifts, continuity=continuity,
                               budgets={WORKER: 0, OTHER_WORKER: 0})
                self.assertEqual(len(planner.visitas_realizadas_dia), expected)
                if continuity:
                    self.assertEqual(len(planner.asignaciones_dia_detalle["DEMO_USER"]), 1)

    def test_presupuesto_extra_se_comparte_entre_turnos_tambien_en_rescate(self):
        for rescue in [False, True]:
            with self.subTest(rescue=rescue):
                planner = plan(
                    [visit("DEMO_AM", 510, duration=60), visit("DEMO_PM", 630, duration=60)],
                    [shift("DEMO_SHIFT_AM", 480, 540), shift("DEMO_SHIFT_PM", 600, 660)],
                    budgets={WORKER: 30}, rescue=rescue,
                )
                # Cada visita consume 30 extra: una cabe; ambas excederían el total.
                self.assertEqual(len(planner.visitas_realizadas_dia), 1)
                self.assertEqual(planner.horas_extra_dia, {WORKER: 30})

    def test_presupuesto_suficiente_permite_usar_ambos_turnos(self):
        planner = plan(
            [visit("DEMO_AM", 510, duration=60), visit("DEMO_PM", 630, duration=60)],
            [shift("DEMO_SHIFT_AM", 480, 540), shift("DEMO_SHIFT_PM", 600, 660)],
            budgets={WORKER: 60},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 2)
        self.assertEqual(planner.horas_extra_dia, {WORKER: 60})

    def test_rescate_sin_mapa_conserva_presupuesto_por_defecto(self):
        planner = plan([visit("DEMO_LONG", 480, duration=100)],
                       [shift("DEMO_SHIFT", 480, 540)], rescue=True)
        self.assertEqual(planner.visitas_realizadas_dia, [])
        self.assertEqual(len(planner.omitidas_dia), 1)
        self.assertEqual(planner.horas_extra_dia, {})

    def test_rescate_no_desplaza_una_ventana_hard_imposible(self):
        planner = plan(
            [visit("DEMO_FEASIBLE", 480), visit("DEMO_IMPOSSIBLE", 600)],
            [shift("DEMO_SHIFT", 480, 540)], rescue=True, budgets={WORKER: 0},
        )
        self.assertEqual([v["visit_id"] for v in planner.visitas_realizadas_dia], ["DEMO_FEASIBLE"])
        self.assertEqual(planner.visitas_realizadas_dia[0]["hora_real"], 480)
        self.assertEqual(len(planner.omitidas_dia), 1)

    def test_ignorar_quien_no_relaja_fijos_en_rescate(self):
        planner = plan(
            [visit("DEMO_FIXED_ABSENT", 480),
             visit("DEMO_FEASIBLE", 540, fixed=(OTHER_WORKER,))],
            [shift("DEMO_SHIFT", 480, 720, OTHER_WORKER)],
            continuity=False, rescue=True, ignore_fixed=True,
            budgets={OTHER_WORKER: 0},
        )
        self.assertEqual([v["visit_id"] for v in planner.visitas_realizadas_dia], ["DEMO_FEASIBLE"])
        self.assertEqual(planner.visitas_realizadas_dia[0]["trabajador"], OTHER_WORKER)

    def test_fijos_y_bloqueo_se_intersectan_solo_con_continuidad(self):
        visits = [visit("DEMO_CONFLICT", 540, locked=OTHER_WORKER)]
        shifts = [shift("DEMO_SHIFT_A", 480, 720),
                  shift("DEMO_SHIFT_B", 480, 720, OTHER_WORKER)]
        for continuity, expected in [(True, 0), (False, 1)]:
            with self.subTest(continuity=continuity):
                planner = plan(visits, shifts, continuity=continuity,
                               budgets={WORKER: 0, OTHER_WORKER: 0})
                self.assertEqual(len(planner.visitas_realizadas_dia), expected)
                if not continuity:
                    self.assertEqual(planner.visitas_realizadas_dia[0]["trabajador"], WORKER)

    def test_viaje_entre_turnos_justo_factible_se_asigna_y_registra(self):
        planner = plan(
            [visit("DEMO_AM", 510), visit("DEMO_PM", 600)],
            [shift("DEMO_SHIFT_AM", 480, 540), shift("DEMO_SHIFT_PM", 600, 660)],
            budgets={WORKER: 0}, travel_minutes={(1, 2): 60, (2, 1): 60},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 2)
        self.assertEqual(planner.omitidas_dia, [])
        self.assertEqual(len(planner.desplazamientos_dia), 1)
        leg = planner.desplazamientos_dia[0]
        self.assertEqual((leg["visita_origen_id"], leg["visita_destino_id"], leg["minutos"]),
                         ("DEMO_AM", "DEMO_PM", 60))
        self.assertTrue(leg["entre_turnos"])
        self.assertEqual(leg["trabajador_virtual"], "DEMO_SHIFT_PM")

    def test_viaje_entre_turnos_imposible_no_se_omite_del_calculo(self):
        planner = plan(
            [visit("DEMO_AM", 510), visit("DEMO_PM", 600)],
            [shift("DEMO_SHIFT_AM", 480, 540), shift("DEMO_SHIFT_PM", 600, 660)],
            budgets={WORKER: 0}, travel_minutes={(1, 2): 61, (2, 1): 61},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 1)
        self.assertEqual(len(planner.omitidas_dia), 1)

    def test_espera_artificial_del_fin_no_bloquea_viaje_factible(self):
        planner = plan(
            [visit("DEMO_AM", 540), visit("DEMO_PM", 725)],
            [shift("DEMO_SHIFT_AM", 480, 720), shift("DEMO_SHIFT_PM", 721, 900)],
            budgets={WORKER: 0}, travel_minutes={(1, 2): 120, (2, 1): 120},
        )
        # La atención AM termina a 09:30 y permite llegar antes de 12:05.
        # La espera ficticia del fin de ruta por balance no ocupa al trabajador.
        self.assertEqual(len(planner.visitas_realizadas_dia), 2)
        self.assertEqual(sum(leg["minutos"] for leg in planner.desplazamientos_dia), 120)

    def test_solo_se_exige_viaje_entre_turnos_usados_consecutivos(self):
        planner = plan(
            [visit("DEMO_A", 510), visit("DEMO_B", 630), visit("DEMO_C", 750)],
            [shift("DEMO_SHIFT_A", 480, 540), shift("DEMO_SHIFT_B", 600, 660),
             shift("DEMO_SHIFT_C", 720, 780)],
            budgets={WORKER: 0},
            # La matriz no es métrica: el viaje directo A-C no se realiza.
            travel_minutes={(1, 2): 60, (2, 3): 60, (1, 3): 300},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 3)
        self.assertEqual(sum(leg["minutos"] for leg in planner.desplazamientos_dia), 120)
        self.assertEqual(len(planner.desplazamientos_dia), 2)

    def test_turno_vacio_intermedio_no_elimina_viaje_entre_turnos_usados(self):
        planner = plan(
            [visit("DEMO_A", 510), visit("DEMO_C", 720)],
            [shift("DEMO_SHIFT_A", 480, 540), shift("DEMO_SHIFT_B", 600, 660),
             shift("DEMO_SHIFT_C", 720, 780)],
            budgets={WORKER: 0}, travel_minutes={(1, 2): 181, (2, 1): 181},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 1)
        self.assertEqual(len(planner.omitidas_dia), 1)


if __name__ == "__main__":
    unittest.main()

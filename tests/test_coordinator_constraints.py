"""Synthetic regression cases for the coordinator's hard scheduling constraints."""

import os
import sys
import unittest
from itertools import combinations


APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app"))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from core.coordinator_simulator import SimuladorCoordinador
from core.data_model import TareaDiaria, TrabajadorVirtual, Turno
from core.optimizer import ParametrosOptimizacion


def worker(real_id, virtual_id=None, start=480, end=720):
    return TrabajadorVirtual(virtual_id or real_id, real_id, Turno(start, end))


def visit(identifier, start, duration=30, *, fixed=None, blocked=None,
          preferred=None, user=None, kind="hard", flexibility=0):
    return TareaDiaria(
        visita_id=identifier,
        usuario_id=user or identifier,
        nombre_usuario=identifier,
        direccion="SYNTHETIC_" + identifier,
        duracion_minutos=duration,
        hora_deseada_minutos=start,
        flexibilidad_minutos=flexibility,
        trabajadores_fijos=fixed,
        trabajadores_preferidos=preferred,
        trabajador_bloqueado=blocked,
        tipo_restriccion=kind,
        dia_semana="lunes",
    )


def coordinator(tasks, workers, *, rescue=False, ignore=False, continuity=False,
                overtime=None, travel=None, max_wait=120, horizon=1440):
    size = len(tasks) + 1
    matrix = [[0 for _ in range(size)] for _ in range(size)]
    for (origin, destination), minutes in (travel or {}).items():
        matrix[origin][destination] = minutes * 60
    planner = SimuladorCoordinador(
        matrix, tasks, workers,
        modo_rescate=rescue,
        ignorar_quien=ignore,
        max_overtime_por_vehiculo=overtime,
        parametros=ParametrosOptimizacion(
            enforzar_continuidad=continuity,
            espera_maxima_minutos=max_wait,
            limite_jornada_minutos=horizon,
        ),
    )
    planner.resolver()
    return planner


class CoordinatorConstraintTests(unittest.TestCase):
    def assert_nonoverlapping(self, planner):
        for first, second in combinations(planner.visitas_realizadas_dia, 2):
            if first["trabajador"] != second["trabajador"]:
                continue
            self.assertTrue(
                first["hora_real"] + first["duracion"] <= second["hora_real"]
                or second["hora_real"] + second["duracion"] <= first["hora_real"],
                "A real worker cannot attend two visits at once",
            )

    def test_hard_window_never_relaxes_in_second_pass_or_rescue(self):
        for rescue in (False, True):
            with self.subTest(rescue=rescue):
                planner = coordinator(
                    [visit("A", 540, 60), visit("B", 570)],
                    [worker("W1")], rescue=rescue,
                )
                self.assertEqual(len(planner.visitas_realizadas_dia), 1)
                self.assertEqual([task.visita_id for task in planner.omitidas_dia], ["B"])
                self.assertEqual(planner.visitas_realizadas_dia[0]["hora_real"], 540)

    def test_hard_flexibility_boundary_is_allowed_but_later_is_not(self):
        tasks = [visit("A", 540, 60), visit("B", 570, flexibility=30), visit("C", 600)]
        planner = coordinator(tasks, [worker("W1")], rescue=True)
        visits = {item["visit_id"]: item for item in planner.visitas_realizadas_dia}
        self.assertEqual(visits["B"]["hora_real"], 600)
        self.assertNotIn("C", visits)
        self.assert_nonoverlapping(planner)

    def test_rescue_keeps_zero_overtime_budget(self):
        planner = coordinator(
            [visit("LONG", 480, 90)], [worker("W1", end=540)],
            rescue=True, overtime={"W1": 0},
        )
        self.assertEqual(planner.visitas_realizadas_dia, [])
        self.assertEqual(sum(planner.horas_extra_dia.values()), 0)
        self.assertEqual(len(planner.omitidas_dia), 1)

    def test_rescue_accepts_exactly_the_supplied_overtime(self):
        planner = coordinator(
            [visit("LONG", 480, 90)], [worker("W1", end=540)],
            rescue=True, overtime={"W1": 30},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 1)
        self.assertEqual(planner.horas_extra_dia, {"W1": 30})

    def test_missing_budget_does_not_grant_rescue_240_minutes(self):
        planner = coordinator(
            [visit("LONG", 480, 120)], [worker("W1", end=540)], rescue=True,
        )
        self.assertEqual(planner.visitas_realizadas_dia, [])
        self.assertEqual(len(planner.omitidas_dia), 1)

    def test_fixed_workers_remain_hard_when_ignore_flag_is_set(self):
        for rescue in (False, True):
            with self.subTest(rescue=rescue):
                planner = coordinator(
                    [visit("FIXED", 540, fixed=["W2"])],
                    [worker("W1"), worker("W2")], rescue=rescue, ignore=True,
                )
                self.assertEqual(planner.visitas_realizadas_dia[0]["trabajador"], "W2")

    def test_missing_fixed_worker_omits_instead_of_reassigning(self):
        planner = coordinator(
            [visit("FIXED", 540, fixed=["ABSENT"])], [worker("W1")],
            rescue=True, ignore=True,
        )
        self.assertEqual(planner.visitas_realizadas_dia, [])
        self.assertEqual(len(planner.omitidas_dia), 1)

    def test_fixed_and_blocked_worker_must_both_match_with_continuity(self):
        planner = coordinator(
            [visit("MATCH", 540, fixed=["W1", "W2"], blocked="W2")],
            [worker("W1"), worker("W2")], continuity=True,
        )
        self.assertEqual(planner.visitas_realizadas_dia[0]["trabajador"], "W2")

    def test_conflicting_fixed_and_blocked_constraints_omit(self):
        planner = coordinator(
            [visit("CONFLICT", 540, fixed=["W1"], blocked="W2")],
            [worker("W1"), worker("W2")], continuity=True, rescue=True, ignore=True,
        )
        self.assertEqual(planner.visitas_realizadas_dia, [])
        self.assertEqual(len(planner.omitidas_dia), 1)

    def test_blocked_worker_is_not_enforced_when_continuity_is_off(self):
        planner = coordinator(
            [visit("NO_CONTINUITY", 540, fixed=["W1"], blocked="W2")],
            [worker("W1"), worker("W2")], continuity=False,
        )
        self.assertEqual(planner.visitas_realizadas_dia[0]["trabajador"], "W1")

    def test_continuity_is_intersection_with_fixed_list_on_later_visit(self):
        planner = coordinator(
            [visit("FIRST", 540, fixed=["W1", "W2"], user="USER"),
             visit("SECOND", 600, fixed=["W1", "W2"], user="USER")],
            [worker("W1", end=570), worker("W2")],
            continuity=True, overtime={"W1": 0, "W2": 0}, rescue=True, ignore=True,
        )
        self.assertEqual([item["trabajador"] for item in planner.visitas_realizadas_dia], ["W1"])
        self.assertEqual([task.visita_id for task in planner.omitidas_dia], ["SECOND"])

    def test_continuity_can_use_two_shifts_of_same_real_worker(self):
        planner = coordinator(
            [visit("AM", 540, fixed=["W1"], user="USER"),
             visit("PM", 960, fixed=["W1"], user="USER")],
            [worker("W1", "AM_SHIFT", 480, 720), worker("W1", "PM_SHIFT", 900, 1140)],
            continuity=True, overtime={"W1": 0},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 2)
        self.assertEqual(planner.asignaciones_dia, {"USER": "W1"})
        self.assertEqual(planner.omitidas_dia, [])

    def test_extended_first_shift_cannot_overlap_second_shift_visit(self):
        planner = coordinator(
            [visit("AM", 690, 120, fixed=["W1"]), visit("PM", 780, fixed=["W1"])],
            [worker("W1", "AM_SHIFT", 480, 720), worker("W1", "PM_SHIFT", 780, 1020)],
            overtime={"W1": 90},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 1)
        self.assertEqual([task.visita_id for task in planner.omitidas_dia], ["PM"])
        self.assert_nonoverlapping(planner)

    def test_overtime_budget_is_shared_across_real_workers_shifts(self):
        for rescue in (False, True):
            with self.subTest(rescue=rescue):
                planner = coordinator(
                    [visit("AM_EXTRA", 510, 60, fixed=["W1"]),
                     visit("PM_EXTRA", 930, 60, fixed=["W1"])],
                    [worker("W1", "AM_SHIFT", 480, 540), worker("W1", "PM_SHIFT", 900, 960)],
                    overtime={"W1": 30}, rescue=rescue,
                )
                self.assertEqual(len(planner.visitas_realizadas_dia), 1)
                self.assertEqual(planner.horas_extra_dia, {"W1": 30})
                self.assertEqual([task.visita_id for task in planner.omitidas_dia], ["PM_EXTRA"])

    def test_shared_budget_accepts_sum_when_budget_is_sufficient(self):
        planner = coordinator(
            [visit("AM_EXTRA", 510, 60, fixed=["W1"]),
             visit("PM_EXTRA", 930, 60, fixed=["W1"])],
            [worker("W1", "AM_SHIFT", 480, 540), worker("W1", "PM_SHIFT", 900, 960)],
            overtime={"W1": 60},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 2)
        self.assertEqual(planner.horas_extra_dia, {"W1": 60})

    def test_second_shift_requires_travel_from_previous_visit(self):
        planner = coordinator(
            [visit("AM", 690, 30, fixed=["W1"]), visit("PM", 780, fixed=["W1"])],
            [worker("W1", "AM_SHIFT", 480, 720), worker("W1", "PM_SHIFT", 780, 1020)],
            overtime={"W1": 0}, travel={(1, 2): 90},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 1)
        self.assertEqual([task.visita_id for task in planner.omitidas_dia], ["PM"])

    def test_break_can_absorb_travel_but_travel_is_still_counted(self):
        planner = coordinator(
            [visit("AM", 690, 30, fixed=["W1"]), visit("PM", 780, fixed=["W1"])],
            [worker("W1", "AM_SHIFT", 480, 720), worker("W1", "PM_SHIFT", 780, 1020)],
            overtime={"W1": 0}, travel={(1, 2): 45},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 2)
        self.assertEqual(planner.visitas_realizadas_dia[1]["hora_real"], 780)
        self.assertEqual(sum(leg["minutos"] for leg in planner.desplazamientos_dia), 45)
        self.assertEqual(planner.desplazamientos_dia[0]["visita_origen_id"], "AM")
        self.assertEqual(planner.desplazamientos_dia[0]["visita_destino_id"], "PM")
        self.assertEqual(planner.desplazamientos_dia[0]["trabajador_virtual"], "PM_SHIFT")
        self.assertTrue(planner.desplazamientos_dia[0]["entre_turnos"])

    def test_repeated_resolver_does_not_keep_previous_day_state(self):
        planner = coordinator([visit("ONLY", 540, fixed=["W1"])], [worker("W1")])
        first = list(planner.visitas_realizadas_dia)
        planner.resolver()
        self.assertEqual(planner.visitas_realizadas_dia, first)
        self.assertEqual(planner.desplazamientos_dia, [])
        self.assertEqual(planner.omitidas_dia, [])

    def test_overtime_does_not_allow_a_visit_to_cross_the_day_horizon(self):
        planner = coordinator(
            [visit("EARLY", 1380, 20, fixed=["W1"]),
             visit("LATE", 1430, 30, fixed=["W1"], kind="none", flexibility=60)],
            [worker("W1", start=1380, end=1440)], overtime={"W1": 30}, rescue=True,
        )
        # A non-optimal heuristic may omit the later visit instead of moving it
        # earlier, but must never publish an appointment after midnight.
        self.assertEqual([item["visit_id"] for item in planner.visitas_realizadas_dia], ["EARLY"])
        self.assertEqual([task.visita_id for task in planner.omitidas_dia], ["LATE"])
        self.assertTrue(all(item["hora_real"] + item["duracion"] <= 1440
                            for item in planner.visitas_realizadas_dia))

    def test_horizon_uses_the_configured_limit_not_a_fixed_midnight_constant(self):
        planner = coordinator(
            [visit("OUTSIDE", 590, 30)], [worker("W1", end=720)], horizon=600,
        )
        self.assertEqual(planner.visitas_realizadas_dia, [])
        self.assertEqual(len(planner.omitidas_dia), 1)

    def test_zero_wait_omits_a_gap_between_visits_even_in_rescue(self):
        for rescue in (False, True):
            with self.subTest(rescue=rescue):
                planner = coordinator(
                    [visit("FIRST", 480, 30, fixed=["W1"]),
                     visit("SECOND", 600, fixed=["W1"])],
                    [worker("W1")], max_wait=0, rescue=rescue,
                )
                self.assertEqual([item["visit_id"] for item in planner.visitas_realizadas_dia], ["FIRST"])
                self.assertEqual([task.visita_id for task in planner.omitidas_dia], ["SECOND"])

    def test_zero_wait_allows_the_first_visit_to_start_later_than_the_shift(self):
        planner = coordinator([visit("FIRST", 600)], [worker("W1")], max_wait=0)
        self.assertEqual(len(planner.visitas_realizadas_dia), 1)
        self.assertEqual(planner.visitas_realizadas_dia[0]["hora_real"], 600)

    def test_wait_counts_only_idle_time_after_travel(self):
        tasks = [visit("FIRST", 480, 30, fixed=["W1"]), visit("SECOND", 600, fixed=["W1"])]
        for max_wait, expected_count in [(30, 2), (29, 1)]:
            with self.subTest(max_wait=max_wait):
                planner = coordinator(tasks, [worker("W1")], max_wait=max_wait, travel={(1, 2): 60})
                self.assertEqual(len(planner.visitas_realizadas_dia), expected_count)

    def test_wait_does_not_mean_maximum_delay_of_a_soft_visit(self):
        planner = coordinator(
            [visit("FIRST", 480, 120, fixed=["W1"]),
             visit("SOFT", 510, fixed=["W1"], kind="none")],
            [worker("W1")], max_wait=0,
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 2)
        self.assertEqual(planner.visitas_realizadas_dia[1]["desviacion"], 90)

    def test_zero_wait_does_not_limit_a_break_between_virtual_shifts(self):
        planner = coordinator(
            [visit("AM", 540, fixed=["W1"]), visit("PM", 960, fixed=["W1"])],
            [worker("W1", "AM_SHIFT", 480, 720), worker("W1", "PM_SHIFT", 900, 1140)],
            max_wait=0, travel={(1, 2): 30},
        )
        self.assertEqual(len(planner.visitas_realizadas_dia), 2)
        self.assertEqual(planner.visitas_realizadas_dia[1]["hora_real"], 960)
        self.assertEqual(sum(leg["minutos"] for leg in planner.desplazamientos_dia), 30)


if __name__ == "__main__":
    unittest.main()

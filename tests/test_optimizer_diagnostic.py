"""Diagnóstico del motor con datos sintéticos y sin servicios externos.

Regresiones de los cuatro defectos reproducidos durante el diagnóstico inicial:
continuidad, presupuesto extra, ventanas hard y agenda real sin solapes.
"""

import os
import sys
import unittest
from itertools import combinations


APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app"))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from core.coordinator_simulator import SimuladorCoordinador
from core.data_model import TareaDiaria, TrabajadorVirtual, Turno
from core.optimizer import OptimizadorRutas, ParametrosOptimizacion


WORKER_ID = "SYNTHETIC_WORKER"


def synthetic_worker(virtual_id=WORKER_ID, start=480, end=720):
    return TrabajadorVirtual(
        id_virtual=virtual_id,
        id_real=WORKER_ID,
        turno=Turno(start, end),
    )


def synthetic_visit(user_id, start, duration=30, visit_id=None):
    return TareaDiaria(
        visita_id=visit_id or user_id,
        usuario_id=user_id,
        nombre_usuario=user_id,
        direccion="Synthetic location " + user_id,
        duracion_minutos=duration,
        hora_deseada_minutos=start,
        flexibilidad_minutos=0,
        trabajadores_fijos=[WORKER_ID],
        trabajadores_preferidos=None,
        trabajador_bloqueado=WORKER_ID,
        tipo_restriccion="hard",
        dia_semana="lunes",
    )


def solve(tasks, workers, *, continuity=True, rescue=False, overtime=0,
          travel_seconds=None, engine=OptimizadorRutas):
    size = len(tasks) + 1
    matrix = [[0 for _ in range(size)] for _ in range(size)]
    for (origin, destination), seconds in (travel_seconds or {}).items():
        matrix[origin][destination] = seconds

    parameters = ParametrosOptimizacion(
        enforzar_continuidad=continuity,
        tiempo_limite_pequeno_s=1,
        tiempo_limite_grande_s=1,
    )
    planner = engine(
        matrix,
        tasks,
        workers,
        modo_rescate=rescue,
        max_overtime_por_vehiculo={WORKER_ID: overtime},
        parametros=parameters,
    )
    planner.resolver()
    return planner


class OptimizerDiagnosticTests(unittest.TestCase):
    def test_visita_factible_respeta_hora_y_trabajador(self):
        planner = solve(
            [synthetic_visit("SYNTHETIC_A", 540)],
            [synthetic_worker()],
        )

        self.assertEqual(len(planner.visitas_realizadas_dia), 1)
        self.assertEqual(planner.omitidas_dia, [])
        visit = planner.visitas_realizadas_dia[0]
        self.assertEqual(visit["hora_real"], 540)
        self.assertEqual(visit["trabajador"], WORKER_ID)
        self.assertEqual(visit["duracion"], 30)

    def test_dos_visitas_factibles_incluyen_desplazamiento(self):
        planner = solve(
            [synthetic_visit("SYNTHETIC_A", 540),
             synthetic_visit("SYNTHETIC_B", 600)],
            [synthetic_worker()],
            travel_seconds={(1, 2): 900, (2, 1): 900},
        )

        visits = sorted(planner.visitas_realizadas_dia, key=lambda visit: visit["hora_real"])
        self.assertEqual(len(visits), 2)
        self.assertEqual(planner.omitidas_dia, [])
        self.assertEqual([visit["hora_real"] for visit in visits], [540, 600])
        self.assertGreaterEqual(
            visits[1]["hora_real"],
            visits[0]["hora_real"] + visits[0]["duracion"] + 15,
        )
        self.assertEqual(sum(leg["minutos"] for leg in planner.desplazamientos_dia), 15)

    def test_continuidad_admite_dos_turnos_del_mismo_trabajador(self):
        """OPT-01: continuidad debe vincular trabajador real, no un único turno virtual."""
        planner = solve(
            [synthetic_visit("SYNTHETIC_USER", 540, visit_id="SYNTHETIC_AM"),
             synthetic_visit("SYNTHETIC_USER", 960, visit_id="SYNTHETIC_PM")],
            [synthetic_worker("SYNTHETIC_SHIFT_AM", 480, 720),
             synthetic_worker("SYNTHETIC_SHIFT_PM", 900, 1140)],
            continuity=True,
        )

        # Ambas visitas caben, cada una en un turno distinto del mismo trabajador.
        self.assertEqual(len(planner.visitas_realizadas_dia), 2)
        self.assertEqual(planner.omitidas_dia, [])
        self.assertEqual(
            {visit["trabajador"] for visit in planner.visitas_realizadas_dia},
            {WORKER_ID},
        )

    def test_rescate_respeta_presupuesto_cero_de_horas_extra(self):
        """OPT-02: rescate no debe exceder el presupuesto extra solicitado."""
        planner = solve(
            [synthetic_visit("SYNTHETIC_LONG_VISIT", 480, duration=90)],
            [synthetic_worker(end=540)],
            rescue=True,
            overtime=0,
        )

        # Omitir una visita imposible es válido; exceder un presupuesto cero no lo es.
        self.assertLessEqual(sum(planner.horas_extra_dia.values()), 0)
        for visit in planner.visitas_realizadas_dia:
            self.assertLessEqual(visit["hora_real"] + visit["duracion"], 540)

    def test_coordinador_respeta_ventanas_hard_sin_rescate(self):
        """OPT-03: el coordinador normal no debe retrasar una visita hard fuera de ventana."""
        planner = solve(
            [synthetic_visit("SYNTHETIC_A", 540, duration=60),
             synthetic_visit("SYNTHETIC_B", 570, duration=30)],
            [synthetic_worker()],
            engine=SimuladorCoordinador,
        )

        self.assertGreaterEqual(len(planner.visitas_realizadas_dia), 1)
        for visit in planner.visitas_realizadas_dia:
            self.assertLessEqual(abs(visit["desviacion"]), visit["flexibilidad"])

    def test_turnos_virtuales_no_solapan_al_trabajador_real(self):
        """OPT-04: un trabajador real no puede atender dos domicilios simultáneamente."""
        planner = solve(
            [synthetic_visit("SYNTHETIC_A", 690, duration=120),
             synthetic_visit("SYNTHETIC_B", 780, duration=30)],
            [synthetic_worker("SYNTHETIC_SHIFT_AM", 480, 720),
             synthetic_worker("SYNTHETIC_SHIFT_PM", 780, 1020)],
            overtime=90,
        )

        self.assertGreaterEqual(len(planner.visitas_realizadas_dia), 1)
        for first, second in combinations(planner.visitas_realizadas_dia, 2):
            if first["trabajador"] != second["trabajador"]:
                continue
            first_end = first["hora_real"] + first["duracion"]
            second_end = second["hora_real"] + second["duracion"]
            self.assertTrue(
                first_end <= second["hora_real"] or second_end <= first["hora_real"],
                "OPT-04: servicios solapados entre turnos del mismo trabajador real",
            )


if __name__ == "__main__":
    unittest.main()

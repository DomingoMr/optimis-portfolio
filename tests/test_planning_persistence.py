"""Regresiones de resultados parciales y transacciones, con SQLite sintético."""

import json
from pathlib import Path
import sys
import unittest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from core.data_model import TareaDiaria
from db.base import Base
from db.models import Planificacion, Proyecto
from schemas.optimizacion import ParametrosOptimizacionRequest
from services.optimizacion_service import _persistir_planificacion


def pending_visit():
    return TareaDiaria(
        visita_id="DEMO_VISIT", usuario_id="DEMO_USER", nombre_usuario="Usuario sintético",
        direccion="MISSING_DEMO", duracion_minutos=30, hora_deseada_minutos=540,
        flexibilidad_minutos=0, trabajadores_fijos=["DEMO_WORKER"],
        trabajadores_preferidos=None, trabajador_bloqueado=None,
        tipo_restriccion="hard", dia_semana="lunes", dia_original="lunes",
    )


class PlanningPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.db.add(Proyecto(id="DEMO_PROJECT", nombre="Proyecto sintético", sede_central="SEDE_DEMO"))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def save(self, project_id="DEMO_PROJECT", summary=None):
        return _persistir_planificacion(
            self.db, project_id, ParametrosOptimizacionRequest(),
            {"DEMO_WORKER": {"lunes": "Sin asignaciones"}}, summary or {},
        )

    def test_partial_summary_round_trips_pending_dataclasses_and_nested_sets(self):
        task = pending_visit()
        original = {"resumen_dias": {"lunes": {"asignadas": 0, "sin_coord": [task], "omitidas": [task]}},
                    "turnos": {("DEMO_SHIFT", 480, 720)}, "arrastres": [("DEMO_USER", "lunes")]}
        saved = self.save(summary=original)
        self.db.expire_all()
        persisted = self.db.get(Planificacion, saved.id).resumen
        self.assertEqual(persisted["resumen_dias"]["lunes"]["sin_coord"][0]["visita_id"], "DEMO_VISIT")
        self.assertEqual(persisted["resumen_dias"]["lunes"]["omitidas"][0]["dia_original"], "lunes")
        self.assertEqual(persisted["turnos"], [["DEMO_SHIFT", 480, 720]])
        self.assertEqual(persisted["arrastres"], [["DEMO_USER", "lunes"]])
        json.dumps(persisted)
        self.assertIs(original["resumen_dias"]["lunes"]["sin_coord"][0], task)
        self.assertIsInstance(original["turnos"], set)

    def test_database_failure_rolls_back_and_session_can_save_next_plan(self):
        # A real NOT NULL failure exercises SQLAlchemy's failed transaction state.
        with self.assertRaisesRegex(RuntimeError, "No se pudo guardar"):
            self.save(project_id=None)
        self.assertTrue(self.db.is_active)
        self.assertEqual(list(self.db.scalars(select(Planificacion))), [])
        good = self.save()
        self.assertIsNotNone(self.db.get(Planificacion, good.id))


if __name__ == "__main__":
    unittest.main()

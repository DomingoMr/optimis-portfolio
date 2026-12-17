"""Contratos de entrada y actualizaciones parciales con una BD efímera sintética."""

import sys
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from db.base import Base
from db.models import Proyecto, VisitaUsuario
from schemas.trabajador import TrabajadorCreate, TrabajadorUpdate
from schemas.usuario import UsuarioCreate, UsuarioUpdate, VisitaCreate
from services import trabajador_service, usuario_service


def visit(**changes):
    return {"dia_semana": "lunes", "hora": "09:00", "duracion_minutos": 30,
            "flexibilidad_minutos": 0, **changes}


def worker(**changes):
    return {"nombre": "TRABAJADOR_DEMO", "turno_1_inicio": "08:00",
            "turno_1_fin": "12:00", **changes}


def beneficiary(**changes):
    return {"nombre": "USUARIO_DEMO", "direccion": "DIRECCION_SINTETICA",
            "visitas": [visit()], **changes}


class InputSchemaTests(unittest.TestCase):
    def test_horas_imposibles_se_rechazan_en_creacion_y_actualizacion(self):
        for value in ("99:99", "12:60", "24:01", "24:00", "-1:00"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    TrabajadorCreate(**worker(turno_1_inicio=value))
                with self.assertRaises(ValidationError):
                    TrabajadorUpdate(turno_1_inicio=value)
                with self.assertRaises(ValidationError):
                    VisitaCreate(**visit(hora=value))

    def test_turnos_invertidos_incompletos_y_solapados_se_rechazan(self):
        for changes in (
            {"turno_1_fin": "07:00"},
            {"turno_1_fin": "08:00"},
            {"turno_1_inicio": "23:00", "turno_1_fin": "01:00"},
            {"turno_2_inicio": "13:00"},
            {"turno_2_fin": "17:00"},
            {"turno_2_inicio": "13:00", "turno_2_fin": "12:00"},
            {"turno_2_inicio": "11:30", "turno_2_fin": "17:00"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                TrabajadorCreate(**worker(**changes))

    def test_turnos_adyacentes_y_final_a_medianoche_son_validos(self):
        data = TrabajadorCreate(**worker(turno_2_inicio="12:00", turno_2_fin="24:00"))
        self.assertEqual(data.turno_2_fin, "24:00")

    def test_visita_debe_caber_en_un_dia(self):
        for changes in (
            {"duracion_minutos": 1441},
            {"duracion_minutos": 0},
            {"hora": "23:30", "duracion_minutos": 60},
            {"flexibilidad_minutos": 1441},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                VisitaCreate(**visit(**changes))
        # Con flexibilidad puede empezar antes de la hora ideal y terminar a las 24.
        self.assertEqual(VisitaCreate(**visit(hora="23:30", duracion_minutos=60,
                                             flexibilidad_minutos=30)).duracion_minutos, 60)

    def test_enums_se_normalizan_y_hard_exige_fijos(self):
        data = UsuarioCreate(**beneficiary(restriccion=" HARD ", trabajadores_fijos=["DEMO"],
                                           visitas=[visit(dia_semana=" LUNES ")]))
        self.assertEqual(data.restriccion, "hard")
        self.assertEqual(data.visitas[0].dia_semana, "lunes")
        self.assertEqual(UsuarioUpdate(restriccion=" MEDIUM ").restriccion, "medium")
        for changes in ({"restriccion": "hard"}, {"restriccion": "INVALID"}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                UsuarioCreate(**beneficiary(**changes))


class PartialUpdateContractTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.project_id = "PROYECTO_SINTETICO"
        self.db.add(Proyecto(id=self.project_id, nombre="DEMO", sede_central="SEDE_DEMO"))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_actualizacion_parcial_valida_contra_turno_previo_sin_modificarlo_si_falla(self):
        entity = trabajador_service.crear_trabajador(self.db, self.project_id, TrabajadorCreate(**worker()))
        with self.assertRaises(ValidationError):
            trabajador_service.actualizar_trabajador(self.db, self.project_id, entity.id,
                                                     TrabajadorUpdate(turno_1_fin="07:00"))
        self.db.refresh(entity)
        self.assertEqual(entity.turno_1_fin, "12:00")

    def test_modificar_un_extremo_del_segundo_turno_usa_el_otro_guardado(self):
        entity = trabajador_service.crear_trabajador(self.db, self.project_id,
            TrabajadorCreate(**worker(turno_2_inicio="15:00", turno_2_fin="18:00")))
        trabajador_service.actualizar_trabajador(self.db, self.project_id, entity.id,
                                                TrabajadorUpdate(turno_2_inicio="14:00"))
        self.db.refresh(entity)
        self.assertEqual((entity.turno_2_inicio, entity.turno_2_fin), ("14:00", "18:00"))
        with self.assertRaises(ValidationError):
            trabajador_service.actualizar_trabajador(self.db, self.project_id, entity.id,
                                                     TrabajadorUpdate(turno_1_fin="16:00"))
        self.db.refresh(entity)
        self.assertEqual(entity.turno_1_fin, "12:00")

    def test_no_crea_medio_segundo_turno_por_update(self):
        entity = trabajador_service.crear_trabajador(self.db, self.project_id, TrabajadorCreate(**worker()))
        with self.assertRaises(ValidationError):
            trabajador_service.actualizar_trabajador(self.db, self.project_id, entity.id,
                                                     TrabajadorUpdate(turno_2_inicio="15:00"))
        self.db.refresh(entity)
        self.assertIsNone(entity.turno_2_inicio)
        self.assertIsNone(entity.turno_2_fin)

    def test_hard_sin_fijos_no_se_puede_introducir_por_update(self):
        entity = usuario_service.crear_usuario(self.db, self.project_id, UsuarioCreate(**beneficiary()))
        with self.assertRaises(ValidationError):
            usuario_service.actualizar_usuario(self.db, self.project_id, entity.id,
                                               UsuarioUpdate(restriccion="HARD"))
        self.db.refresh(entity)
        self.assertEqual(entity.restriccion, "none")
        usuario_service.actualizar_usuario(self.db, self.project_id, entity.id,
                                           UsuarioUpdate(restriccion="HARD", trabajadores_fijos=["DEMO"]))
        with self.assertRaises(ValidationError):
            usuario_service.actualizar_usuario(self.db, self.project_id, entity.id,
                                               UsuarioUpdate(trabajadores_fijos=[]))
        self.db.refresh(entity)
        self.assertEqual(entity.trabajadores_fijos, ["DEMO"])

    def test_reemplazo_de_visitas_persiste_modelos_y_no_dicts(self):
        entity = usuario_service.crear_usuario(self.db, self.project_id, UsuarioCreate(**beneficiary()))
        old_ids = {item.id for item in entity.visitas}
        usuario_service.actualizar_usuario(self.db, self.project_id, entity.id,
            UsuarioUpdate(visitas=[VisitaCreate(**visit(dia_semana="MARTES", hora="10:00")),
                                   VisitaCreate(**visit(dia_semana="VIERNES", hora="11:00"))]))
        self.db.expire_all()
        saved = self.db.scalars(select(VisitaUsuario).where(VisitaUsuario.usuario_id == entity.id)).all()
        self.assertEqual({item.dia_semana for item in saved}, {"martes", "viernes"})
        self.assertEqual(len(saved), 2)
        self.assertTrue(old_ids.isdisjoint({item.id for item in saved}))

    def test_nulos_y_campos_omitidos_conservan_estado_actual(self):
        entity = trabajador_service.crear_trabajador(self.db, self.project_id,
            TrabajadorCreate(**worker(turno_2_inicio="15:00", turno_2_fin="18:00")))
        trabajador_service.actualizar_trabajador(self.db, self.project_id, entity.id,
                                                TrabajadorUpdate(turno_1_fin=None, turno_2_inicio=None))
        self.db.refresh(entity)
        self.assertEqual((entity.turno_1_fin, entity.turno_2_inicio), ("12:00", "15:00"))
        user = usuario_service.crear_usuario(self.db, self.project_id,
            UsuarioCreate(**beneficiary(restriccion="hard", trabajadores_fijos=["DEMO"])))
        usuario_service.actualizar_usuario(self.db, self.project_id, user.id,
                                           UsuarioUpdate(visitas=None, trabajadores_fijos=None))
        self.db.refresh(user)
        self.assertEqual(user.trabajadores_fijos, ["DEMO"])
        self.assertEqual(len(user.visitas), 1)


if __name__ == "__main__":
    unittest.main()

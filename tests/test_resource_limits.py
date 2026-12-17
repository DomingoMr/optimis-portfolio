"""Cotas con Pydantic y SQLite efímero; sin red, .env ni datos originales."""

from pathlib import Path
import sys
import unittest

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from db.base import Base
from db.models import Proyecto, Trabajador, Usuario, VisitaUsuario
from schemas.optimizacion import ParametrosOptimizacionRequest
from schemas.proyecto import ProyectoCreate
from schemas.trabajador import TrabajadorCreate, TrabajadoresBulk
from schemas.usuario import UsuarioCreate, UsuarioUpdate, UsuariosBulk
from security.limits import ResourceLimitError
from services import proyecto_service, trabajador_service, usuario_service


def visit():
    return {"dia_semana": "lunes", "hora": "09:00", "duracion_minutos": 30}


def worker(name="TRABAJADOR_DEMO"):
    return TrabajadorCreate(nombre=name, turno_1_inicio="08:00", turno_1_fin="14:00")


def beneficiary(name="USUARIO_DEMO", visits=1, **changes):
    return UsuarioCreate(nombre=name, direccion="DIRECCION_SINTETICA",
                         visitas=[visit() for _ in range(visits)], **changes)


class ResourceSchemaTests(unittest.TestCase):
    def test_visit_lists_have_same_limits_in_create_and_update(self):
        self.assertEqual(len(beneficiary(visits=50).visitas), 50)
        self.assertEqual(len(UsuarioUpdate(visitas=[visit()] * 50).visitas), 50)
        for size in (0, 51):
            with self.subTest(size=size), self.assertRaises(ValidationError):
                beneficiary(visits=size)
            with self.subTest(update_size=size), self.assertRaises(ValidationError):
                UsuarioUpdate(visitas=[visit()] * size)

    def test_worker_references_are_bounded_in_count_and_item_length(self):
        for field in ("trabajadores_fijos", "trabajadores_preferidos"):
            self.assertEqual(len(getattr(beneficiary(**{field: ["DEMO"] * 50}), field)), 50)
            for value in (["DEMO"] * 51, ["x" * 256], [""]):
                with self.subTest(field=field, size=len(value)), self.assertRaises(ValidationError):
                    beneficiary(**{field: value})
                with self.subTest(update=field, size=len(value)), self.assertRaises(ValidationError):
                    UsuarioUpdate(**{field: value})

    def test_bulk_json_arrays_allow_100_and_reject_101(self):
        for annotation, item in ((TrabajadoresBulk, worker()), (UsuariosBulk, beneficiary())):
            adapter = TypeAdapter(annotation)
            self.assertEqual(len(adapter.validate_python([item] * 100)), 100)
            with self.assertRaises(ValidationError):
                adapter.validate_python([item] * 101)

    def test_wait_and_extra_cannot_exceed_one_day(self):
        for field in ("tiempo_espera_max_minutos", "tiempo_extra_semanal_max_minutos"):
            self.assertEqual(getattr(ParametrosOptimizacionRequest(**{field: 1440}), field), 1440)
            for value in (-1, 1441):
                with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                    ParametrosOptimizacionRequest(**{field: value})

    def test_project_and_existing_text_bounds_remain_enforced(self):
        ProyectoCreate(nombre="x" * 255, sede_central="x" * 500)
        for data in ({"nombre": "x" * 256, "sede_central": "DEMO"},
                     {"nombre": "DEMO", "sede_central": "x" * 501}):
            with self.assertRaises(ValidationError):
                ProyectoCreate(**data)


class ResourceDatabaseTests(unittest.TestCase):
    def test_planner_rejects_an_oversized_database_before_loading_the_model(self):
        from services.optimizacion_service import _construir_gestor_desde_bd
        # Bypass the write service to represent an old DB or concurrent quota race.
        self.db.add_all([Trabajador(id=f"DEMO_{index}", proyecto_id=self.project_id,
            nombre=f"SYNTHETIC_{index}", turno_1_inicio="08:00", turno_1_fin="14:00") for index in range(51)])
        self.db.commit()
        project = self.db.get(Proyecto, self.project_id)
        with self.assertRaises(ResourceLimitError):
            _construir_gestor_desde_bd(self.db, project)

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

    def seed_users(self, sizes):
        entities = [usuario_service._construir_usuario(self.project_id, beneficiary(f"DEMO_{i:03d}", size))
                    for i, size in enumerate(sizes)]
        self.db.add_all(entities)
        self.db.commit()
        return entities

    def counts(self):
        return (self.db.scalar(select(func.count()).select_from(Usuario)),
                self.db.scalar(select(func.count()).select_from(VisitaUsuario)))

    def test_worker_50_is_allowed_but_next_create_or_append_is_rejected(self):
        trabajador_service.bulk_crear_trabajadores(self.db, self.project_id,
                                                   [worker(f"DEMO_{i}") for i in range(49)])
        trabajador_service.crear_trabajador(self.db, self.project_id, worker("DEMO_50"))
        for operation in (lambda: trabajador_service.crear_trabajador(self.db, self.project_id, worker()),
                          lambda: trabajador_service.bulk_crear_trabajadores(self.db, self.project_id, [worker()])):
            with self.assertRaisesRegex(ResourceLimitError, "trabajadores.*50"):
                operation()
        self.assertEqual(self.db.query(Trabajador).count(), 50)

    def test_rejected_worker_replacement_keeps_original_ids(self):
        original = trabajador_service.crear_trabajador(self.db, self.project_id, worker())
        for size in (51, 101):
            with self.assertRaises(ResourceLimitError):
                trabajador_service.bulk_crear_trabajadores(self.db, self.project_id, [worker()] * size,
                                                           reemplazar=True)
            self.assertEqual([item.id for item in self.db.query(Trabajador)], [original.id])
        replacement = trabajador_service.bulk_crear_trabajadores(self.db, self.project_id,
                                                                 [worker("NUEVO")], reemplazar=True)
        self.assertEqual(self.db.query(Trabajador).count(), 1)
        self.assertNotEqual(replacement[0].id, original.id)

    def test_user_500_is_allowed_but_next_create_or_bulk_append_is_rejected(self):
        self.seed_users([1] * 499)
        usuario_service.crear_usuario(self.db, self.project_id, beneficiary("DEMO_500"))
        for operation in (lambda: usuario_service.crear_usuario(self.db, self.project_id, beneficiary()),
                          lambda: usuario_service.bulk_crear_usuarios(self.db, self.project_id, [beneficiary()])):
            with self.assertRaisesRegex(ResourceLimitError, "usuarios.*500"):
                operation()
        self.assertEqual(self.counts(), (500, 500))

    def test_visit_2000_is_allowed_and_next_create_or_bulk_is_rejected(self):
        self.seed_users([50] * 39 + [49])
        usuario_service.crear_usuario(self.db, self.project_id, beneficiary("VISITA_2000"))
        for operation in (lambda: usuario_service.crear_usuario(self.db, self.project_id, beneficiary()),
                          lambda: usuario_service.bulk_crear_usuarios(self.db, self.project_id, [beneficiary()])):
            with self.assertRaisesRegex(ResourceLimitError, "visitas.*2000"):
                operation()
        self.assertEqual(self.counts(), (41, 2000))

    def test_rejected_visit_replacement_changes_neither_fields_nor_old_visits(self):
        entities = self.seed_users([50] * 39 + [49, 1])
        target = entities[-2]
        old_ids = {item.id for item in target.visitas}
        old_name = target.nombre
        with self.assertRaisesRegex(ResourceLimitError, "visitas.*2000"):
            usuario_service.actualizar_usuario(self.db, self.project_id, target.id,
                UsuarioUpdate(nombre="NO_DEBE_CAMBIAR", visitas=[visit()] * 50))
        self.assertEqual(target.nombre, old_name)
        self.db.expire_all()
        self.assertEqual({item.id for item in target.visitas}, old_ids)
        self.assertEqual(self.counts(), (41, 2000))

    def test_replacement_at_visit_limit_counts_final_state_and_can_free_capacity(self):
        entities = self.seed_users([50] * 40)
        target = entities[0]
        usuario_service.actualizar_usuario(self.db, self.project_id, target.id,
                                           UsuarioUpdate(visitas=[visit()] * 50))
        self.assertEqual(self.counts(), (40, 2000))
        usuario_service.actualizar_usuario(self.db, self.project_id, target.id,
                                           UsuarioUpdate(visitas=[visit()] * 49))
        usuario_service.crear_usuario(self.db, self.project_id, beneficiary("NUEVO"))
        self.assertEqual(self.counts(), (41, 2000))

    def test_bulk_checks_full_visit_total_before_deleting_users(self):
        original = self.seed_users([2])[0]
        old_visits = {item.id for item in original.visitas}
        with self.assertRaisesRegex(ResourceLimitError, "visitas.*2000"):
            usuario_service.bulk_crear_usuarios(self.db, self.project_id, [beneficiary(visits=50)] * 41,
                                               reemplazar=True)
        self.assertEqual(self.counts(), (1, 2))
        self.assertEqual({item.id for item in original.visitas}, old_visits)
        replacement = usuario_service.bulk_crear_usuarios(self.db, self.project_id,
            [beneficiary(f"NUEVO_{i}", visits=50) for i in range(40)], reemplazar=True)
        self.assertEqual(self.counts(), (40, 2000))
        self.assertNotIn(original.id, {item.id for item in replacement})
        self.assertEqual(self.db.query(VisitaUsuario).filter(VisitaUsuario.usuario_id == original.id).count(), 0)

    def test_direct_service_bulk_also_rejects_more_than_100_before_writing(self):
        with self.assertRaisesRegex(ResourceLimitError, "operación masiva.*100"):
            usuario_service.bulk_crear_usuarios(self.db, self.project_id, [beneficiary()] * 101,
                                               reemplazar=True)
        self.assertEqual(self.counts(), (0, 0))

    def test_counts_are_per_project_instead_of_global(self):
        self.seed_users([50] * 40)
        self.db.add(Proyecto(id="OTRO_PROYECTO", nombre="OTRO", sede_central="OTRA_SEDE"))
        self.db.commit()
        usuario_service.crear_usuario(self.db, "OTRO_PROYECTO", beneficiary())
        self.assertEqual(self.counts(), (41, 2001))

    def test_project_pages_have_bounded_size_stable_order_and_no_overlap(self):
        self.db.add_all([Proyecto(id=f"DEMO_{i:03d}", nombre="DEMO", sede_central="SEDE") for i in range(109)])
        self.db.commit()
        first = proyecto_service.listar_proyectos(self.db)
        second = proyecto_service.listar_proyectos(self.db, limit=50, offset=50)
        last = proyecto_service.listar_proyectos(self.db, limit=100, offset=100)
        self.assertEqual((len(first), len(second), len(last)), (50, 50, 10))
        self.assertEqual(len({item.id for item in first + second + last}), 110)
        self.assertEqual([item.id for item in first],
                         [item.id for item in proyecto_service.listar_proyectos(self.db)])

    def test_user_pages_keep_complete_nested_visit_lists(self):
        self.seed_users([2] * 101)
        first = usuario_service.listar_usuarios(self.db, self.project_id)
        second = usuario_service.listar_usuarios(self.db, self.project_id, limit=100, offset=50)
        self.assertEqual((len(first), len(second)), (50, 51))
        self.assertEqual(len({item.id for item in first + second}), 101)
        self.assertTrue(all(len(item.visitas) == 2 for item in first + second))

    def test_worker_pages_and_invalid_pagination(self):
        trabajador_service.bulk_crear_trabajadores(self.db, self.project_id,
                                                   [worker(f"DEMO_{i:02d}") for i in range(50)])
        first = trabajador_service.listar_trabajadores(self.db, self.project_id, limit=30)
        second = trabajador_service.listar_trabajadores(self.db, self.project_id, limit=30, offset=30)
        self.assertEqual((len(first), len(second)), (30, 20))
        self.assertFalse({item.id for item in first} & {item.id for item in second})
        for kwargs in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
            for operation in (lambda: proyecto_service.listar_proyectos(self.db, **kwargs),
                              lambda: trabajador_service.listar_trabajadores(self.db, self.project_id, **kwargs),
                              lambda: usuario_service.listar_usuarios(self.db, self.project_id, **kwargs)):
                with self.assertRaises(ResourceLimitError):
                    operation()

    def test_limit_errors_map_to_422_and_missing_project_remains_404(self):
        from fastapi import HTTPException
        from api.routers import trabajadores, usuarios

        trabajador_service.bulk_crear_trabajadores(self.db, self.project_id, [worker()] * 50)
        with self.assertRaises(HTTPException) as limited:
            trabajadores.crear_trabajador(self.project_id, worker(), db=self.db)
        self.assertEqual(limited.exception.status_code, 422)
        with self.assertRaises(HTTPException) as missing:
            trabajadores.crear_trabajador("PROYECTO_INEXISTENTE", worker(), db=self.db)
        self.assertEqual(missing.exception.status_code, 404)

        self.seed_users([50] * 39 + [49, 1])
        target = self.db.query(Usuario).filter(Usuario.nombre == "DEMO_039").one()
        with self.assertRaises(HTTPException) as updated:
            usuarios.actualizar_usuario(self.project_id, target.id,
                                         UsuarioUpdate(visitas=[visit()] * 50), db=self.db)
        self.assertEqual(updated.exception.status_code, 422)
        with self.assertRaises(HTTPException) as absent:
            usuarios.actualizar_usuario(self.project_id, "USUARIO_INEXISTENTE",
                                         UsuarioUpdate(nombre="DEMO"), db=self.db)
        self.assertEqual(absent.exception.status_code, 404)

    def test_openapi_exposes_bulk_and_pagination_bounds(self):
        from fastapi import FastAPI
        from api.routers import proyectos, trabajadores, usuarios

        app = FastAPI()
        for module in (proyectos, trabajadores, usuarios):
            app.include_router(module.router)
        paths = app.openapi()["paths"]
        for resource in ("trabajadores", "usuarios"):
            body = paths[f"/proyectos/{{proyecto_id}}/{resource}/bulk"]["post"]["requestBody"]
            schema = body["content"]["application/json"]["schema"]
            self.assertEqual((schema["type"], schema["maxItems"]), ("array", 100))
        for path in ("/proyectos/", "/proyectos/{proyecto_id}/trabajadores/", "/proyectos/{proyecto_id}/usuarios/"):
            parameters = {item["name"]: item["schema"] for item in paths[path]["get"]["parameters"]}
            self.assertEqual((parameters["limit"]["default"], parameters["limit"]["maximum"]), (50, 100))
            self.assertEqual(parameters["offset"]["minimum"], 0)


if __name__ == "__main__":
    unittest.main()

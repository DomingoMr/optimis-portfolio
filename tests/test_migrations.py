"""Primera migración contra SQLite efímero, sin Base.metadata.create_all."""

import io
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, select, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from db.base import Base
from db.models import Proyecto, Trabajador, Usuario, VisitaUsuario, Planificacion


def migration_config(connection=None, url=None):
    cfg = Config(str(ROOT / "app/alembic.ini"), stdout=io.StringIO())
    cfg.attributes["configure_logging"] = False
    if connection is not None:
        cfg.attributes["connection"] = connection
    if url is not None:
        cfg.attributes["database_url"] = url
    return cfg


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")
        self.connection = self.engine.connect()
        self.connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        self.connection.commit()
        self.cfg = migration_config(self.connection)

    def tearDown(self):
        self.connection.close()
        self.engine.dispose()

    def upgrade(self):
        command.upgrade(self.cfg, "head")

    def assert_schema_matches_models(self):
        context = MigrationContext.configure(self.connection, opts={"compare_type": True, "compare_server_default": True})
        self.assertEqual(compare_metadata(context, Base.metadata), [])
        self.assertEqual(context.get_current_revision(), ScriptDirectory.from_config(self.cfg).get_current_head())

    def test_single_initial_revision_without_implicit_stamp(self):
        scripts = ScriptDirectory.from_config(self.cfg)
        revisions = list(scripts.walk_revisions())
        self.assertEqual(len(revisions), 1)
        self.assertIsNone(revisions[0].down_revision)
        self.assertEqual(inspect(self.connection).get_table_names(), [])

    def test_empty_upgrade_creates_exact_current_schema_and_passes_alembic_check(self):
        self.upgrade()
        self.assertEqual(set(inspect(self.connection).get_table_names()), set(Base.metadata.tables) | {"alembic_version"})
        self.assert_schema_matches_models()
        command.check(self.cfg)

    def test_indexes_and_cascading_foreign_keys_are_present(self):
        self.upgrade()
        inspector = inspect(self.connection)
        for table, reference in (("trabajadores", "proyectos"), ("usuarios", "proyectos"),
                                  ("planificaciones", "proyectos"), ("visitas_usuario", "usuarios")):
            with self.subTest(table=table):
                foreign_keys = inspector.get_foreign_keys(table)
                self.assertEqual(len(foreign_keys), 1)
                self.assertEqual(foreign_keys[0]["referred_table"], reference)
                self.assertEqual(foreign_keys[0]["options"]["ondelete"], "CASCADE")
                self.assertEqual(len(inspector.get_indexes(table)), 1)

    def test_schema_defaults_json_and_cascade_work_without_create_all(self):
        self.upgrade()
        self.connection.execute(Proyecto.__table__.insert().values(id="DEMO_P", nombre="DEMO", sede_central="SEDE"))
        self.connection.execute(Trabajador.__table__.insert().values(
            id="DEMO_T", proyecto_id="DEMO_P", nombre="DEMO", turno_1_inicio="08:00", turno_1_fin="12:00"))
        self.connection.execute(Usuario.__table__.insert().values(
            id="DEMO_U", proyecto_id="DEMO_P", nombre="DEMO", direccion="DIRECCION", restriccion="none"))
        self.connection.execute(VisitaUsuario.__table__.insert().values(
            id="DEMO_V", usuario_id="DEMO_U", dia_semana="lunes", hora="09:00", duracion_minutos=30))
        self.connection.execute(Planificacion.__table__.insert().values(
            id="DEMO_PLAN", proyecto_id="DEMO_P", parametros={"sintetico": True}, calendario={}, resumen={"visitas": [1, 2]}))
        self.connection.commit()
        row = self.connection.execute(select(Proyecto.__table__)).mappings().one()
        self.assertIsNotNone(row["creado_en"])
        self.assertIsNotNone(row["actualizado_en"])
        summary = self.connection.scalar(select(Planificacion.resumen))
        self.assertEqual(summary, {"visitas": [1, 2]})
        self.connection.execute(Proyecto.__table__.delete().where(Proyecto.id == "DEMO_P"))
        self.connection.commit()
        for model in (Trabajador, Usuario, VisitaUsuario, Planificacion):
            self.assertEqual(self.connection.execute(select(model.__table__)).all(), [])

    def test_upgrade_head_is_idempotent_and_keeps_existing_rows(self):
        self.upgrade()
        self.connection.execute(Proyecto.__table__.insert().values(id="DEMO_P", nombre="DEMO", sede_central="SEDE"))
        self.connection.commit()
        self.upgrade()
        self.assertEqual(self.connection.scalar(select(Proyecto.nombre)), "DEMO")
        self.assert_schema_matches_models()

    def test_downgrade_and_upgrade_preserve_unrelated_table(self):
        self.upgrade()
        self.connection.execute(text("CREATE TABLE migration_sentinel (value INTEGER NOT NULL)"))
        self.connection.execute(text("INSERT INTO migration_sentinel VALUES (42)"))
        self.connection.commit()
        command.downgrade(self.cfg, "base")
        self.assertEqual(set(inspect(self.connection).get_table_names()), {"alembic_version", "migration_sentinel"})
        self.assertIsNone(MigrationContext.configure(self.connection).get_current_revision())
        self.assertEqual(self.connection.scalar(text("SELECT value FROM migration_sentinel")), 42)
        self.connection.commit()
        self.upgrade()
        self.assertEqual(self.connection.scalar(text("SELECT value FROM migration_sentinel")), 42)
        self.connection.execute(text("DROP TABLE migration_sentinel"))
        self.connection.commit()
        self.assert_schema_matches_models()
        command.check(self.cfg)

    def test_url_with_percent_and_config_work_from_other_directory_without_env(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"DATABASE_URL": "", "PYTHON_DOTENV_DISABLED": "1"}):
            path = Path(directory) / "migracion_100%_sintetica.sqlite"
            cfg = migration_config(url=f"sqlite+pysqlite:///{path}")
            previous = Path.cwd()
            try:
                os.chdir(directory)
                command.upgrade(cfg, "head")
                command.check(cfg)
            finally:
                os.chdir(previous)
            self.assertTrue(path.is_file())

    def test_offline_postgresql_sql_needs_no_connection_or_environment(self):
        cfg = migration_config(url="postgresql+psycopg2://")
        cfg.output_buffer = io.StringIO()
        with patch.dict(os.environ, {"DATABASE_URL": "", "PYTHON_DOTENV_DISABLED": "1"}):
            command.upgrade(cfg, "head", sql=True)
        sql = cfg.output_buffer.getvalue()
        self.assertIn("CREATE TABLE proyectos", sql)
        self.assertIn("TIMESTAMP WITH TIME ZONE", sql)
        self.assertIn("ON DELETE CASCADE", sql)
        self.assertIn("0001_initial", sql)
        self.assertNotIn("DROP TABLE", sql)


if __name__ == "__main__":
    unittest.main()

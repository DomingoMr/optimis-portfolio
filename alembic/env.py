"""Entorno de migraciones sin conexiones ni credenciales predeterminadas.

CLI: DATABASE_URL se obtiene de la configuración explícita del proyecto.
Pruebas/CI: config.attributes['connection'] permite reutilizar una conexión propia;
config.attributes['database_url'] admite una URL sin interpolar sus caracteres %.
"""

from logging.config import fileConfig
from pathlib import Path
import sys

from alembic import context
from sqlalchemy import create_engine, pool

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from config import database_url
from db.base import Base
from db.models import Proyecto, Trabajador, Usuario, VisitaUsuario, Planificacion  # noqa: F401

config = context.config
if config.config_file_name and config.attributes.get("configure_logging", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def migration_url():
    # No pasar secretos por ConfigParser: las URLs pueden contener porcentajes
    # legítimos (p. ej. contraseñas codificadas) y no deben interpolarse.
    supplied = config.attributes.get("database_url")
    return supplied if supplied is not None else database_url()


def run_migrations_offline() -> None:
    context.configure(
        url=migration_url(), target_metadata=target_metadata,
        literal_binds=True, dialect_opts={"paramstyle": "named"},
        compare_type=True, compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def migrate_connection(connection) -> None:
    context.configure(
        connection=connection, target_metadata=target_metadata,
        compare_type=True, compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    supplied = config.attributes.get("connection")
    if supplied is not None:
        migrate_connection(supplied)
        return
    engine = create_engine(migration_url(), poolclass=pool.NullPool, hide_parameters=True, echo=False)
    try:
        with engine.connect() as connection:
            migrate_connection(connection)
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

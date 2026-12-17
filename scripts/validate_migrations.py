#!/usr/bin/env python3
"""Validate Alembic on a fresh, owned loopback PostgreSQL database, then remove it.

Set PGHOST, PGPORT, PGUSER and PGPASSWORD explicitly. The role needs CREATE DATABASE.
No existing target database, .env, CSV or personal data is read or accepted.
CI: python scripts/validate_migrations.py --log-dir .local-validation/migrations
"""

import argparse
import io
import json
import os
from pathlib import Path
import signal
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def validate_schema(connection, check):
    """Run real migrations and schema comparisons using an owned connection."""
    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy import inspect, text

    sys.path.insert(0, str(ROOT / "app"))
    from db.base import Base
    from db.models import Proyecto, Trabajador, Usuario, VisitaUsuario, Planificacion  # noqa: F401

    config = Config(str(ROOT / "app/alembic.ini"), stdout=io.StringIO())
    config.attributes.update(connection=connection, configure_logging=False)
    head = ScriptDirectory.from_config(config).get_current_head()

    check("New PostgreSQL database has no application tables", inspect(connection).get_table_names() == [])
    connection.commit()
    command.upgrade(config, "head")
    check("Alembic upgrade head creates all five application tables and version table",
          set(inspect(connection).get_table_names()) == set(Base.metadata.tables) | {"alembic_version"})
    context = MigrationContext.configure(connection, opts={"compare_type": True, "compare_server_default": True})
    check("Installed revision is the Alembic head", context.get_current_revision() == head)
    check("Columns, nullability, types, indexes, foreign keys and defaults match ORM models",
          compare_metadata(context, Base.metadata) == [])
    command.check(config)
    check("Alembic check reports no pending upgrade operations")
    connection.commit()

    # A synthetic unrelated table proves downgrade is limited to its own schema.
    connection.execute(text("CREATE TABLE migration_sentinel (value INTEGER NOT NULL)"))
    connection.execute(text("INSERT INTO migration_sentinel VALUES (42)"))
    connection.commit()
    command.downgrade(config, "base")
    check("Downgrade base removes only the five application tables",
          set(inspect(connection).get_table_names()) == {"alembic_version", "migration_sentinel"})
    check("Downgrade leaves the Alembic version table empty",
          MigrationContext.configure(connection).get_current_revision() is None)
    check("Downgrade preserves unrelated synthetic data",
          connection.scalar(text("SELECT value FROM migration_sentinel")) == 42)
    connection.commit()

    command.upgrade(config, "head")
    check("Second upgrade restores head without touching unrelated synthetic data",
          MigrationContext.configure(connection).get_current_revision() == head
          and connection.scalar(text("SELECT value FROM migration_sentinel")) == 42)
    connection.execute(text("DROP TABLE migration_sentinel"))
    connection.commit()
    command.check(config)
    check("Alembic check still passes after downgrade and second upgrade")
    connection.commit()
    return head


def validate(log_dir):
    import psycopg2
    from psycopg2 import sql
    from sqlalchemy import create_engine, pool
    from sqlalchemy.engine import URL

    host = os.environ.get("PGHOST", "127.0.0.1")
    require(host in {"127.0.0.1", "localhost"}, "PostgreSQL must be loopback")
    require(os.environ.get("PGUSER") and os.environ.get("PGPASSWORD"), "Set PGUSER and PGPASSWORD")
    port = os.environ.get("PGPORT", "5432")
    require(port.isdigit() and 1 <= int(port) <= 65535, "PGPORT must be a valid port")
    log_dir = (ROOT / log_dir).resolve()
    require(not log_dir.exists() or not any(log_dir.iterdir()), "Use a new or empty --log-dir")
    log_dir.mkdir(parents=True, exist_ok=True)
    database = "optimis_migraciones_" + uuid4().hex
    started = time.monotonic()
    summary = {"status": "failed", "checks": [], "cleanup": False,
               "network": "loopback PostgreSQL only", "database": database}
    admin, engine, created = None, None, False

    def check(label, condition=True):
        require(condition, label)
        summary["checks"].append(label)
        print("PASS", label, flush=True)

    try:
        user, password = os.environ["PGUSER"], os.environ["PGPASSWORD"]
        admin = psycopg2.connect(host="127.0.0.1", port=int(port), user=user, password=password,
                                 dbname="postgres", connect_timeout=5)
        admin.autocommit = True
        with admin.cursor() as cursor:
            cursor.execute("SHOW server_version")
            summary["postgresVersion"] = cursor.fetchone()[0]
            cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            created = True
        engine = create_engine(
            URL.create("postgresql+psycopg2", username=user, password=password,
                       host="127.0.0.1", port=int(port), database=database),
            poolclass=pool.NullPool, hide_parameters=True, echo=False,
            connect_args={"connect_timeout": 5, "options": "-c lock_timeout=5000 -c statement_timeout=30000"},
        )
        with engine.connect() as connection:
            summary["head"] = validate_schema(connection, check)
        summary["status"] = "passed"
    except Exception as error:
        # Driver errors may contain connection details. Keep only their type.
        summary["errorType"] = type(error).__name__
        summary["error"] = "Migration validation failed; inspect the last successful check."
    finally:
        if engine is not None:
            engine.dispose()
        try:
            if created:
                with admin.cursor() as cursor:
                    cursor.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))
                    cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
                    require(cursor.fetchone() is None, "The owned diagnostic database was not removed")
            summary["cleanup"] = True
        except Exception:
            summary["status"] = "failed"
            summary["cleanupError"] = "Could not remove the owned diagnostic database."
        finally:
            if admin is not None:
                admin.close()
        summary["durationSeconds"] = round(time.monotonic() - started, 2)
        (log_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2), flush=True)
    return 0 if summary["status"] == "passed" and summary["cleanup"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log-dir", default=".local-validation/migrations")
    args = parser.parse_args()

    def interrupted(signum, _frame):
        raise RuntimeError(f"Migration validation interrupted by signal {signum}")

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    sys.exit(validate(args.log_dir))

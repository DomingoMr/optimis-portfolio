#!/usr/bin/env python3
"""Crea una configuración privada de desarrollo; nunca reemplaza una existente."""

import os
from pathlib import Path
import secrets
import sys

ROOT = Path(__file__).resolve().parents[1]


def prepare_local_env(destination: Path) -> Path:
    db_password = secrets.token_urlsafe(32)
    api_token = secrets.token_urlsafe(32)
    content = f"""# Configuración privada local; no versionar ni compartir.
DATABASE_URL=postgresql+psycopg2://optimis:{db_password}@127.0.0.1:15432/optimis
OPTIMIS_API_TOKEN={api_token}
OPTIMIS_ALLOWED_HOSTS=localhost,127.0.0.1
OPTIMIS_CORS_ORIGINS=
OPTIMIS_DOCS_ENABLED=false
OPTIMIS_AUTO_CREATE_SCHEMA=false
OPTIMIS_MAX_BODY_BYTES=1048576
GOOGLE_MAPS_API_KEY=
OSRM_BASE_URL=http://127.0.0.1:5001
POSTGRES_DB=optimis
POSTGRES_USER=optimis
POSTGRES_PASSWORD={db_password}
COMPOSE_DB_PORT=15432
COMPOSE_API_PORT=8000
COMPOSE_OSRM_BASE_URL=http://host.docker.internal:5001
"""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(destination, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(content)
    return destination


def main() -> int:
    try:
        prepare_local_env(ROOT / ".env")
    except FileExistsError:
        print("Ya existe .env: se conserva sin cambios. Revisa su configuración antes de continuar.", file=sys.stderr)
        return 1
    except OSError:
        print("No se pudo crear la configuración privada local.", file=sys.stderr)
        return 1
    print("Creado .env privado para desarrollo. Las credenciales no se muestran; conserva el archivo entre arranques.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

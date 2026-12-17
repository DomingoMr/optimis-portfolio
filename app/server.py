"""
Punto de entrada del servidor Uvicorn.

Desde la raíz, con DATABASE_URL y OPTIMIS_API_TOKEN configurados:
    python -m uvicorn app.server:app --host 127.0.0.1 --port 8000 --no-access-log

La configuración procede del entorno o del .env local de la raíz.
"""

import sys
import os

# Asegurar que el directorio `app/` está en el path para que los imports
# relativos funcionen correctamente (core, utils, db, api, schemas, services).
sys.path.insert(0, os.path.dirname(__file__))

from api.app import app  # noqa: F401  — re-exportado para uvicorn

__all__ = ["app"]

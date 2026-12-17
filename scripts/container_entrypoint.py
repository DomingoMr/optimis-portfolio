"""Construye la URL de BD sin interpolar secretos en comandos ni imprimirlos."""

import os
import sys
from typing import Mapping

from sqlalchemy.engine import URL


def container_environment(source: Mapping[str, str]) -> dict[str, str]:
    environment = dict(source)
    environment["PYTHON_DOTENV_DISABLED"] = "1"
    # Una URL explícita permite reutilizar la imagen con una BD externa.
    # Compose entrega componentes separados para codificar también :/@%# y espacios.
    if not environment.get("DATABASE_URL", "").strip():
        password = environment.get("POSTGRES_PASSWORD", "")
        if not password:
            raise ValueError("Configura POSTGRES_PASSWORD o DATABASE_URL antes de arrancar.")
        try:
            port = int(environment.get("POSTGRES_PORT", "5432"))
        except ValueError:
            raise ValueError("POSTGRES_PORT debe ser un puerto válido.") from None
        if not 1 <= port <= 65535:
            raise ValueError("POSTGRES_PORT debe ser un puerto válido.")
        environment["DATABASE_URL"] = URL.create(
            "postgresql+psycopg2",
            username=environment.get("POSTGRES_USER", "optimis"),
            password=password,
            host=environment.get("POSTGRES_HOST", "db"),
            port=port,
            database=environment.get("POSTGRES_DB", "optimis"),
        ).render_as_string(hide_password=False)
    return environment


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("Falta el comando de inicio del contenedor.")
    try:
        environment = container_environment(os.environ)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    os.execvpe(sys.argv[1], sys.argv[1:], environment)


if __name__ == "__main__":
    main()

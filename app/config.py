"""Configuración explícita de la API; ningún secreto se representa en logs."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from dotenv import load_dotenv


def load_environment() -> None:
    # Una sola ubicación conocida; python-dotenv respeta PYTHON_DOTENV_DISABLED.
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def database_url() -> str:
    load_environment()
    value = os.environ.get("DATABASE_URL", "").strip()
    if not value:
        raise RuntimeError("DATABASE_URL es obligatoria; no hay credenciales de base de datos predeterminadas.")
    return value


def _boolean(name: str, default: bool = False) -> bool:
    value = os.environ.get(name, str(default)).strip().lower()
    if value not in {"true", "false", "1", "0"}:
        raise RuntimeError(f"{name} debe ser true o false.")
    return value in {"true", "1"}


@dataclass(frozen=True)
class Settings:
    api_token: str = field(repr=False)
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1")
    cors_origins: tuple[str, ...] = ()
    docs_enabled: bool = False
    auto_create_schema: bool = False
    max_body_bytes: int = 1_048_576
    body_timeout_seconds: float = 15.0

    def __post_init__(self):
        if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", self.api_token):
            raise RuntimeError("OPTIMIS_API_TOKEN debe ser una credencial aleatoria de 43 a 128 caracteres URL-safe.")
        if len(set(self.api_token)) < 8:
            raise RuntimeError("OPTIMIS_API_TOKEN debe generarse aleatoriamente, sin valores repetidos de ejemplo.")
        if not self.allowed_hosts or any(not re.fullmatch(r"[A-Za-z0-9.-]+", host) for host in self.allowed_hosts):
            raise RuntimeError("OPTIMIS_ALLOWED_HOSTS requiere nombres de host explícitos, sin comodines ni puertos.")
        for origin in self.cors_origins:
            try:
                parsed = urlsplit(origin)
                valid_port = parsed.port is None or 1 <= parsed.port <= 65535
                valid = (origin.isascii() and parsed.scheme in {"http", "https"} and bool(parsed.hostname)
                         and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
                         and not parsed.path and "*" not in origin and valid_port)
            except ValueError:
                valid = False
            if not valid:
                raise RuntimeError("OPTIMIS_CORS_ORIGINS requiere orígenes HTTP(S) explícitos, sin rutas ni comodines.")
        if not 1 <= self.max_body_bytes <= 16_777_216:
            raise RuntimeError("OPTIMIS_MAX_BODY_BYTES debe estar entre 1 y 16777216.")
        if not 0 < self.body_timeout_seconds <= 60:
            raise RuntimeError("El plazo de lectura del cuerpo debe estar entre 0 y 60 segundos.")

    @classmethod
    def from_env(cls):
        load_environment()
        try:
            body_bytes = int(os.environ.get("OPTIMIS_MAX_BODY_BYTES", "1048576"))
        except ValueError as error:
            raise RuntimeError("OPTIMIS_MAX_BODY_BYTES debe ser un entero.") from error
        return cls(
            api_token=os.environ.get("OPTIMIS_API_TOKEN", ""),
            allowed_hosts=tuple(host.strip().lower() for host in os.environ.get(
                "OPTIMIS_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if host.strip()),
            cors_origins=tuple(origin.strip().rstrip("/") for origin in os.environ.get(
                "OPTIMIS_CORS_ORIGINS", "").split(",") if origin.strip()),
            docs_enabled=_boolean("OPTIMIS_DOCS_ENABLED"),
            auto_create_schema=_boolean("OPTIMIS_AUTO_CREATE_SCHEMA"),
            max_body_bytes=body_bytes,
        )

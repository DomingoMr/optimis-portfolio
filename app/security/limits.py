"""Cotas del servicio para limitar payloads, tamaño del modelo y respuestas.

Las comprobaciones de crecimiento consultan el estado actual de la sesión antes
de escribir. No sustituyen una cuota transaccional entre procesos concurrentes.
"""

MAX_WORKERS_PER_PROJECT = 50
MAX_USERS_PER_PROJECT = 500
MAX_VISITS_PER_PROJECT = 2000
MAX_VISITS_PER_USER = 50
MAX_BULK_ITEMS = 100
MAX_WORKER_REFERENCES = 50
MAX_TIME_MINUTES = 1440
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100


class ResourceLimitError(ValueError):
    """La operación excede una cota explícita; no es un recurso inexistente."""


def validar_limite(total: int, maximo: int, recurso: str) -> None:
    if total > maximo:
        raise ResourceLimitError(f"Límite de {recurso} excedido: máximo {maximo}.")


def validar_bulk(cantidad: int) -> None:
    validar_limite(cantidad, MAX_BULK_ITEMS, "elementos por operación masiva")


def validar_paginacion(limit: int, offset: int) -> None:
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_PAGE_SIZE:
        raise ResourceLimitError(f"'limit' debe estar entre 1 y {MAX_PAGE_SIZE}.")
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise ResourceLimitError("'offset' debe ser un entero mayor o igual que 0.")

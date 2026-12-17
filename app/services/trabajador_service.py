"""
Servicio — Trabajador.

Encapsula todas las operaciones de base de datos relacionadas con el modelo Trabajador.
"""

import uuid
from typing import List

from sqlalchemy.orm import Session

from db.models.trabajador import Trabajador
from schemas.trabajador import TrabajadorCreate, TrabajadorUpdate
from security.limits import (
    DEFAULT_PAGE_SIZE, MAX_WORKERS_PER_PROJECT, validar_bulk, validar_limite, validar_paginacion,
)


def bulk_crear_trabajadores(
    db: Session,
    proyecto_id: str,
    lista: List[TrabajadorCreate],
    reemplazar: bool = False,
) -> List[Trabajador]:
    """
    Carga una lista de trabajadores asociados a un proyecto.

    Args:
        db: Sesión activa de SQLAlchemy.
        proyecto_id: UUID del proyecto al que se asocian.
        lista: Lista de schemas TrabajadorCreate.
        reemplazar: Si True, elimina los trabajadores existentes del proyecto antes de insertar.

    Returns:
        Lista de instancias Trabajador creadas.
    """
    validar_bulk(len(lista))
    existentes = 0 if reemplazar else db.query(Trabajador).filter(Trabajador.proyecto_id == proyecto_id).count()
    validar_limite(existentes + len(lista), MAX_WORKERS_PER_PROJECT, "trabajadores por proyecto")
    if reemplazar:
        db.query(Trabajador).filter(Trabajador.proyecto_id == proyecto_id).delete()

    nuevos = []
    for datos in lista:
        trabajador = _construir_trabajador(proyecto_id, datos)
        db.add(trabajador)
        nuevos.append(trabajador)

    db.commit()
    for t in nuevos:
        db.refresh(t)
    return nuevos


def crear_trabajador(db: Session, proyecto_id: str, datos: TrabajadorCreate) -> Trabajador:
    """
    Añade un único trabajador a un proyecto.

    Args:
        db: Sesión activa de SQLAlchemy.
        proyecto_id: UUID del proyecto.
        datos: Schema con los datos del trabajador.

    Returns:
        La instancia Trabajador creada.
    """
    existentes = db.query(Trabajador).filter(Trabajador.proyecto_id == proyecto_id).count()
    validar_limite(existentes + 1, MAX_WORKERS_PER_PROJECT, "trabajadores por proyecto")
    trabajador = _construir_trabajador(proyecto_id, datos)
    db.add(trabajador)
    db.commit()
    db.refresh(trabajador)
    return trabajador


def listar_trabajadores(
    db: Session, proyecto_id: str, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0,
) -> List[Trabajador]:
    """Retorna una página de trabajadores, ordenada por nombre e ID."""
    validar_paginacion(limit, offset)
    return (
        db.query(Trabajador)
        .filter(Trabajador.proyecto_id == proyecto_id)
        .order_by(Trabajador.nombre, Trabajador.id)
        .offset(offset)
        .limit(limit)
        .all()
    )


def obtener_trabajador_o_404(db: Session, proyecto_id: str, trabajador_id: str) -> Trabajador:
    """
    Obtiene un trabajador por ID dentro de un proyecto o lanza ValueError.

    Raises:
        ValueError: Si el trabajador no existe o no pertenece al proyecto.
    """
    trabajador = (
        db.query(Trabajador)
        .filter(Trabajador.id == trabajador_id, Trabajador.proyecto_id == proyecto_id)
        .first()
    )
    if not trabajador:
        raise ValueError(f"Trabajador '{trabajador_id}' no encontrado en el proyecto '{proyecto_id}'.")
    return trabajador


def actualizar_trabajador(
    db: Session,
    proyecto_id: str,
    trabajador_id: str,
    datos: TrabajadorUpdate,
) -> Trabajador:
    """
    Actualiza los campos informados de un trabajador (PATCH semántico).

    Args:
        db: Sesión activa de SQLAlchemy.
        proyecto_id: UUID del proyecto.
        trabajador_id: UUID del trabajador.
        datos: Schema con los campos a actualizar (None = no cambiar).

    Returns:
        La instancia Trabajador actualizada.
    """
    trabajador = obtener_trabajador_o_404(db, proyecto_id, trabajador_id)
    campos = datos.model_dump(exclude_none=True)
    # Un PATCH aislado no puede saber si sus horas se solapan con el turno guardado.
    # Validar el estado final antes de mutar la entidad o abrir una escritura.
    estado = {campo: getattr(trabajador, campo) for campo in TrabajadorCreate.model_fields}
    TrabajadorCreate.model_validate({**estado, **campos})
    for campo, valor in campos.items():
        setattr(trabajador, campo, valor)
    db.commit()
    db.refresh(trabajador)
    return trabajador


def eliminar_trabajador(db: Session, proyecto_id: str, trabajador_id: str) -> None:
    """
    Elimina un trabajador de un proyecto.

    Raises:
        ValueError: Si el trabajador no existe.
    """
    trabajador = obtener_trabajador_o_404(db, proyecto_id, trabajador_id)
    db.delete(trabajador)
    db.commit()


# ---------------------------------------------------------------------------
# Helpers privados
# ---------------------------------------------------------------------------

def _construir_trabajador(proyecto_id: str, datos: TrabajadorCreate) -> Trabajador:
    """Instancia un Trabajador a partir del schema de creación."""
    return Trabajador(
        id=str(uuid.uuid4()),
        proyecto_id=proyecto_id,
        nombre=datos.nombre,
        turno_1_inicio=datos.turno_1_inicio,
        turno_1_fin=datos.turno_1_fin,
        turno_2_inicio=datos.turno_2_inicio,
        turno_2_fin=datos.turno_2_fin,
    )

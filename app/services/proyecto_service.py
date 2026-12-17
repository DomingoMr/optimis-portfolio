"""
Servicio — Proyecto.

Encapsula todas las operaciones de base de datos relacionadas con el modelo Proyecto.
"""

import uuid
from typing import List

from sqlalchemy.orm import Session

from db.models.proyecto import Proyecto
from schemas.proyecto import ProyectoCreate
from security.limits import DEFAULT_PAGE_SIZE, validar_paginacion


class ProyectoNoEncontrado(ValueError):
    """Recurso inexistente; permite distinguir 404 de datos inválidos en un job."""


def crear_proyecto(db: Session, datos: ProyectoCreate) -> Proyecto:
    """
    Crea un nuevo proyecto en la base de datos.

    Args:
        db: Sesión activa de SQLAlchemy.
        datos: Schema con los datos del nuevo proyecto.

    Returns:
        La instancia del Proyecto recién creada.
    """
    proyecto = Proyecto(
        id=str(uuid.uuid4()),
        nombre=datos.nombre,
        sede_central=datos.sede_central,
    )
    db.add(proyecto)
    db.commit()
    db.refresh(proyecto)
    return proyecto


def listar_proyectos(db: Session, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0) -> List[Proyecto]:
    """
    Retorna una página de proyectos por fecha e ID, sin truncados implícitos.

    Args:
        db: Sesión activa de SQLAlchemy.

    Returns:
        Lista de instancias Proyecto.
    """
    validar_paginacion(limit, offset)
    return (db.query(Proyecto).order_by(Proyecto.creado_en.desc(), Proyecto.id)
            .offset(offset).limit(limit).all())


def obtener_proyecto_o_404(db: Session, proyecto_id: str) -> Proyecto:
    """
    Obtiene un proyecto por su ID o lanza ValueError si no existe.

    Nota: El router convierte el ValueError en HTTP 404.

    Args:
        db: Sesión activa de SQLAlchemy.
        proyecto_id: UUID del proyecto.

    Returns:
        La instancia Proyecto.

    Raises:
        ValueError: Si el proyecto no existe.
    """
    proyecto = db.query(Proyecto).filter(Proyecto.id == proyecto_id).first()
    if not proyecto:
        raise ProyectoNoEncontrado("Proyecto no encontrado.")
    return proyecto

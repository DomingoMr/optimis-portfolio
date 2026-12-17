"""
Router — Trabajadores.

Expone los endpoints REST para gestionar los trabajadores de un proyecto:
- Carga masiva (bulk)
- Listado
- Añadir individual
- Modificar individual
- Eliminar individual
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from db.session import get_db
from schemas.trabajador import TrabajadorCreate, TrabajadorRead, TrabajadorUpdate, TrabajadoresBulk
from security.limits import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, ResourceLimitError
from services import proyecto_service, trabajador_service

router = APIRouter(
    prefix="/proyectos/{proyecto_id}/trabajadores",
    tags=["Trabajadores"],
)


def _verificar_proyecto(proyecto_id: str, db: Session) -> None:
    """Verifica que el proyecto existe; lanza 404 si no."""
    try:
        proyecto_service.obtener_proyecto_o_404(db, proyecto_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/bulk",
    response_model=List[TrabajadorRead],
    status_code=status.HTTP_201_CREATED,
    summary="Cargar lista de trabajadores en un proyecto",
)
def bulk_crear_trabajadores(
    proyecto_id: str,
    lista: TrabajadoresBulk,
    reemplazar: bool = False,
    db: Session = Depends(get_db),
):
    """
    Carga una lista de trabajadores en el proyecto.

    Si `reemplazar=true`, elimina todos los trabajadores existentes antes de insertar.
    Si `reemplazar=false` (por defecto), añade los nuevos sin borrar los existentes.
    """
    _verificar_proyecto(proyecto_id, db)
    try:
        return trabajador_service.bulk_crear_trabajadores(db, proyecto_id, lista, reemplazar)
    except ResourceLimitError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error


@router.get(
    "/",
    response_model=List[TrabajadorRead],
    summary="Listar trabajadores de un proyecto",
)
def listar_trabajadores(
    proyecto_id: str,
    db: Session = Depends(get_db),
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
):
    """Página de trabajadores del proyecto ordenada por nombre e ID."""
    _verificar_proyecto(proyecto_id, db)
    return trabajador_service.listar_trabajadores(db, proyecto_id, limit=limit, offset=offset)


@router.post(
    "/",
    response_model=TrabajadorRead,
    status_code=status.HTTP_201_CREATED,
    summary="Añadir un trabajador al proyecto",
)
def crear_trabajador(
    proyecto_id: str,
    datos: TrabajadorCreate,
    db: Session = Depends(get_db),
):
    """Añade un único trabajador al proyecto."""
    _verificar_proyecto(proyecto_id, db)
    try:
        return trabajador_service.crear_trabajador(db, proyecto_id, datos)
    except ResourceLimitError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error


@router.put(
    "/{trabajador_id}",
    response_model=TrabajadorRead,
    summary="Modificar un trabajador",
)
def actualizar_trabajador(
    proyecto_id: str,
    trabajador_id: str,
    datos: TrabajadorUpdate,
    db: Session = Depends(get_db),
):
    """
    Modifica los datos de un trabajador existente.

    Solo se actualizan los campos que se envíen en el body (semántica PATCH).
    """
    _verificar_proyecto(proyecto_id, db)
    try:
        return trabajador_service.actualizar_trabajador(db, proyecto_id, trabajador_id, datos)
    except ValidationError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="La actualización no cumple las restricciones del trabajador.") from None
    except ResourceLimitError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.delete(
    "/{trabajador_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar un trabajador",
)
def eliminar_trabajador(
    proyecto_id: str,
    trabajador_id: str,
    db: Session = Depends(get_db),
):
    """Elimina un trabajador del proyecto."""
    _verificar_proyecto(proyecto_id, db)
    try:
        trabajador_service.eliminar_trabajador(db, proyecto_id, trabajador_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

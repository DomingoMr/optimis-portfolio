"""
Router — Usuarios.

Expone los endpoints REST para gestionar los usuarios (beneficiarios) de un proyecto:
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
from schemas.usuario import UsuarioCreate, UsuarioRead, UsuarioUpdate, UsuariosBulk
from security.limits import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, ResourceLimitError
from services import proyecto_service, usuario_service

router = APIRouter(
    prefix="/proyectos/{proyecto_id}/usuarios",
    tags=["Usuarios"],
)


def _verificar_proyecto(proyecto_id: str, db: Session) -> None:
    """Verifica que el proyecto existe; lanza 404 si no."""
    try:
        proyecto_service.obtener_proyecto_o_404(db, proyecto_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/bulk",
    response_model=List[UsuarioRead],
    status_code=status.HTTP_201_CREATED,
    summary="Cargar lista de usuarios en un proyecto",
)
def bulk_crear_usuarios(
    proyecto_id: str,
    lista: UsuariosBulk,
    reemplazar: bool = False,
    db: Session = Depends(get_db),
):
    """
    Carga una lista de usuarios (con su plan semanal de visitas) en el proyecto.

    Si `reemplazar=true`, elimina todos los usuarios existentes antes de insertar.
    Si `reemplazar=false` (por defecto), añade los nuevos sin borrar los existentes.
    """
    _verificar_proyecto(proyecto_id, db)
    try:
        return usuario_service.bulk_crear_usuarios(db, proyecto_id, lista, reemplazar)
    except ResourceLimitError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error


@router.get(
    "/",
    response_model=List[UsuarioRead],
    summary="Listar usuarios de un proyecto",
)
def listar_usuarios(
    proyecto_id: str,
    db: Session = Depends(get_db),
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
):
    """Página de usuarios del proyecto con su plan semanal de visitas."""
    _verificar_proyecto(proyecto_id, db)
    return usuario_service.listar_usuarios(db, proyecto_id, limit=limit, offset=offset)


@router.post(
    "/",
    response_model=UsuarioRead,
    status_code=status.HTTP_201_CREATED,
    summary="Añadir un usuario al proyecto",
)
def crear_usuario(
    proyecto_id: str,
    datos: UsuarioCreate,
    db: Session = Depends(get_db),
):
    """Añade un único usuario (con su plan semanal) al proyecto."""
    _verificar_proyecto(proyecto_id, db)
    try:
        return usuario_service.crear_usuario(db, proyecto_id, datos)
    except ResourceLimitError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error


@router.put(
    "/{usuario_id}",
    response_model=UsuarioRead,
    summary="Modificar un usuario",
)
def actualizar_usuario(
    proyecto_id: str,
    usuario_id: str,
    datos: UsuarioUpdate,
    db: Session = Depends(get_db),
):
    """
    Modifica los datos de un usuario existente.

    Solo se actualizan los campos que se envíen en el body (semántica PATCH).
    Si se envía el campo `visitas`, se reemplaza el plan semanal completo.
    """
    _verificar_proyecto(proyecto_id, db)
    try:
        return usuario_service.actualizar_usuario(db, proyecto_id, usuario_id, datos)
    except ValidationError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="La actualización no cumple las restricciones del usuario.") from None
    except ResourceLimitError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.delete(
    "/{usuario_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar un usuario",
)
def eliminar_usuario(
    proyecto_id: str,
    usuario_id: str,
    db: Session = Depends(get_db),
):
    """Elimina un usuario (y sus visitas en cascada) del proyecto."""
    _verificar_proyecto(proyecto_id, db)
    try:
        usuario_service.eliminar_usuario(db, proyecto_id, usuario_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

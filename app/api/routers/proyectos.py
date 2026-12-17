"""
Router — Proyectos.

Expone los endpoints REST para crear y listar proyectos.
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from db.session import get_db
from schemas.proyecto import ProyectoCreate, ProyectoRead
from services import proyecto_service
from security.limits import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE

router = APIRouter(prefix="/proyectos", tags=["Proyectos"])


@router.post(
    "/",
    response_model=ProyectoRead,
    status_code=status.HTTP_201_CREATED,
    summary="Crear un nuevo proyecto",
)
def crear_proyecto(datos: ProyectoCreate, db: Session = Depends(get_db)):
    """
    Crea un nuevo proyecto de planificación de asistencia domiciliaria.

    Un proyecto actúa como contenedor de trabajadores, usuarios y planificaciones.
    La `sede_central` se usará como punto de partida del optimizador.
    """
    return proyecto_service.crear_proyecto(db, datos)


@router.get(
    "/",
    response_model=List[ProyectoRead],
    summary="Listar proyectos (paginado)",
)
def listar_proyectos(
    db: Session = Depends(get_db),
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
):
    """Página de proyectos por fecha e ID; usar offset para consultar la siguiente."""
    return proyecto_service.listar_proyectos(db, limit=limit, offset=offset)


@router.get(
    "/{proyecto_id}",
    response_model=ProyectoRead,
    summary="Obtener detalle de un proyecto",
)
def obtener_proyecto(proyecto_id: str, db: Session = Depends(get_db)):
    """Retorna los datos de un proyecto específico."""
    try:
        return proyecto_service.obtener_proyecto_o_404(db, proyecto_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

"""
Router — Optimización.

Expone el endpoint para lanzar el optimizador de rutas sobre un proyecto
y recuperar el historial de planificaciones.

El endpoint de optimización es una operación CPU-intensiva (puede tardar
varios minutos). Se ejecuta en un ThreadPoolExecutor para no bloquear el
event loop de FastAPI durante la ejecución.
"""

import logging
import re
import unicodedata
from typing import List
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from db.session import get_db
from schemas.optimizacion import ParametrosOptimizacionRequest, PlanificacionRead
from services import optimizacion_service, proyecto_service
from security.limits import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/proyectos/{proyecto_id}",
    tags=["Optimización"],
)


def _content_disposition_pdf(nombre_fichero: str) -> str:
    """Cabecera ASCII compatible con clientes antiguos y nombres UTF-8 (RFC 6266).

    El nombre procede del proyecto: se eliminan controles, separadores de ruta y
    caracteres reservados. El límite en bytes evita nombres excesivos incluso
    con caracteres multibyte, manteniendo siempre la extensión PDF.
    """
    nombre = unicodedata.normalize("NFC", nombre_fichero)
    nombre = "".join(
        caracter for caracter in nombre
        if unicodedata.category(caracter) not in {"Cc", "Cf", "Cs"}
    )
    nombre = re.sub(r'[<>:"/\\|?*]', "_", nombre).strip(" ._")
    base = nombre[:-4] if nombre.lower().endswith(".pdf") else nombre
    base = base.strip(" ._") or "planificacion"
    # 180 bytes deja margen frente a límites habituales de 255 bytes por archivo.
    base = base.encode("utf-8")[:176].decode("utf-8", errors="ignore").rstrip(" ._")
    nombre_unicode = f"{base or 'planificacion'}.pdf"

    ascii_base = unicodedata.normalize("NFKD", base).encode("ascii", errors="ignore").decode("ascii")
    ascii_base = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_base).strip(" ._")
    ascii_base = ascii_base[:176].rstrip(" ._")
    nombre_ascii = f"{ascii_base or 'planificacion'}.pdf"
    return f'attachment; filename="{nombre_ascii}"; filename*=UTF-8\'\'{quote(nombre_unicode, safe="")}'


@router.post(
    "/optimizar",
    response_class=Response,
    summary="Lanzar optimización y obtener PDF",
    responses={
        200: {
            "content": {"application/pdf": {}},
            "description": "PDF con los horarios semanales optimizados",
        },
        404: {"description": "Proyecto no encontrado"},
        422: {"description": "Parámetros de optimización inválidos"},
        500: {"description": "Error durante la optimización"},
    },
)
async def lanzar_optimizacion(
    proyecto_id: str,
    parametros: ParametrosOptimizacionRequest,
    request: Request,
):
    """
    Lanza la planificación de rutas para el proyecto indicado.

    **Proceso:**
    1. Lee los trabajadores y usuarios del proyecto desde la base de datos.
    2. Ejecuta el motor seleccionado con los parámetros proporcionados.
    3. Genera un PDF con los horarios semanales de cada trabajador.
    4. Almacena el resultado en la base de datos (tabla `planificaciones`).
    5. Devuelve el PDF al cliente.

    **Tiempo de ejecución:** Esta operación puede tardar entre 30 segundos y varios minutos
    dependiendo del número de usuarios y trabajadores.

    **Parámetros:**
    - `balancear_carga_semanal`: Balanceo de asignación semanal en modo optimizador con continuidad activa.
    - `tiempo_espera_max_minutos`: Espera máxima entre visitas del mismo turno, sin contar el viaje.
    - `tiempo_extra_semanal_max_minutos`: Horas extra semanales máximas por trabajador.
    - `continuidad_activa`: Cada usuario es atendido por el mismo trabajador toda la semana.
    - `modo_ruta`: `walking` (peatonal) o `driving` (vehicular).
    - `modo_planificacion`: `coordinador` (simulación manual no óptima) u `optimizador` (OR-Tools).
    """
    # Admisión acotada; el trabajo crea y cierra su propia sesión dentro del hilo.
    try:
        pdf_bytes, nombre_fichero = await request.app.state.planning_jobs.run_planning_job(proyecto_id, parametros)
    except proyecto_service.ProyectoNoEncontrado:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proyecto no encontrado.") from None
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    except RuntimeError as error:
        # El error puede incluir URLs de proveedores, datos personales o SQL con
        # parámetros. Registrar solo su tipo, sin mensaje ni cadena de trazas.
        logger.error("Fallo interno al generar la planificación (tipo=%s).", type(error).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No se pudo completar la planificación. Inténtalo de nuevo más tarde.",
        ) from None

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": _content_disposition_pdf(nombre_fichero)},
    )


@router.get(
    "/planificaciones",
    response_model=List[PlanificacionRead],
    summary="Historial de planificaciones de un proyecto",
)
def listar_planificaciones(
    proyecto_id: str,
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """
    Retorna el historial de planificaciones ejecutadas para el proyecto,
    ordenadas por fecha de creación descendente.
    """
    try:
        return optimizacion_service.listar_planificaciones(db, proyecto_id, limit=limit, offset=offset)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

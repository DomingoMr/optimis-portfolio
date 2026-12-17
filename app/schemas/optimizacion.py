"""
Schemas Pydantic — Optimización.

Define los contratos de entrada/salida de la API para el endpoint de optimización.
"""

from datetime import datetime
from pydantic import BaseModel, Field
from typing import Any, Dict

from security.limits import MAX_TIME_MINUTES


class ParametrosOptimizacionRequest(BaseModel):
    """
    Parámetros configurables que el cliente envía al lanzar una optimización.

    Equivalen a las constantes del main.py original que se pueden personalizar
    por ejecución.
    """

    balancear_carga_semanal: bool = Field(
        True,
        description="Balanceo de la asignación semanal: se aplica en modo optimizador con continuidad activa",
    )
    tiempo_espera_max_minutos: int = Field(
        120,
        ge=0,
        le=MAX_TIME_MINUTES,
        description="Espera máxima entre visitas del mismo turno, descontando el viaje; no limita el inicio ni la pausa entre turnos (minutos)",
    )
    tiempo_extra_semanal_max_minutos: int = Field(
        30,
        ge=0,
        le=MAX_TIME_MINUTES,
        description="Presupuesto máximo de horas extra semanales por trabajador (minutos)",
    )
    continuidad_activa: bool = Field(
        False,
        description="Si True, cada usuario es atendido por el mismo trabajador toda la semana",
    )
    modo_ruta: str = Field(
        "walking",
        pattern=r"^(walking|driving)$",
        description="Modo de cálculo de rutas: 'walking' (peatonal) o 'driving' (vehicular)",
    )
    modo_planificacion: str = Field(
        "coordinador",
        pattern=r"^(coordinador|optimizador)$",
        description="Motor de planificación: 'coordinador' simula planificación manual no óptima; 'optimizador' usa OR-Tools",
    )


class PlanificacionRead(BaseModel):
    """Representación de una planificación almacenada en la base de datos."""

    id: str
    proyecto_id: str
    creada_en: datetime
    parametros: Dict[str, Any]
    calendario: Dict[str, Any]
    resumen: Dict[str, Any]

    model_config = {"from_attributes": True}

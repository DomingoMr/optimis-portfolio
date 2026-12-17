"""
Schemas Pydantic — Proyecto.

Define los contratos de entrada/salida de la API para el recurso Proyecto.
"""

from datetime import datetime
from pydantic import BaseModel, Field


class ProyectoCreate(BaseModel):
    """Datos necesarios para crear un nuevo proyecto."""

    nombre: str = Field(..., min_length=1, max_length=255, description="Nombre identificativo del proyecto")
    sede_central: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Dirección completa de la sede central (se usará como punto de partida del optimizador)",
    )


class ProyectoRead(BaseModel):
    """Representación completa de un proyecto tal como se devuelve desde la API."""

    id: str
    nombre: str
    sede_central: str
    creado_en: datetime
    actualizado_en: datetime

    model_config = {"from_attributes": True}

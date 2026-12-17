"""
Schemas Pydantic — Trabajador.

Define los contratos de entrada/salida de la API para el recurso Trabajador.
"""

from pydantic import BaseModel, Field, model_validator
from typing import Annotated, List, Optional

from security.limits import MAX_BULK_ITEMS

HORA_INICIO = r"^(?:[01]\d|2[0-3]):[0-5]\d$"
HORA_FIN = r"^(?:(?:[01]\d|2[0-3]):[0-5]\d|24:00)$"


def _minutos(hora: str) -> int:
    horas, minutos = map(int, hora.split(":"))
    return horas * 60 + minutos


class TrabajadorCreate(BaseModel):
    """Datos necesarios para crear o actualizar un trabajador."""

    nombre: str = Field(..., min_length=1, max_length=255)
    turno_1_inicio: str = Field(..., pattern=HORA_INICIO, description="HH:MM")
    turno_1_fin: str = Field(..., pattern=HORA_FIN, description="HH:MM; 24:00 solo al finalizar")
    turno_2_inicio: Optional[str] = Field(None, pattern=HORA_INICIO, description="HH:MM (jornada partida)")
    turno_2_fin: Optional[str] = Field(None, pattern=HORA_FIN, description="HH:MM (jornada partida)")

    @model_validator(mode="after")
    def validar_turnos(self) -> "TrabajadorCreate":
        """Turnos dentro del día, con duración positiva y sin solaparse."""
        if _minutos(self.turno_1_inicio) >= _minutos(self.turno_1_fin):
            raise ValueError("El primer turno debe finalizar después de su inicio, dentro del mismo día.")
        tiene_inicio = self.turno_2_inicio is not None
        tiene_fin = self.turno_2_fin is not None
        if tiene_inicio != tiene_fin:
            raise ValueError(
                "Si se define un segundo turno, deben informarse tanto 'turno_2_inicio' como 'turno_2_fin'."
            )
        if tiene_inicio:
            if _minutos(self.turno_2_inicio) >= _minutos(self.turno_2_fin):
                raise ValueError("El segundo turno debe finalizar después de su inicio, dentro del mismo día.")
            if _minutos(self.turno_2_inicio) < _minutos(self.turno_1_fin):
                raise ValueError("El segundo turno no puede empezar antes de finalizar el primero.")
        return self


class TrabajadorUpdate(BaseModel):
    """Datos actualizables de un trabajador. Todos los campos son opcionales."""

    nombre: Optional[str] = Field(None, min_length=1, max_length=255)
    turno_1_inicio: Optional[str] = Field(None, pattern=HORA_INICIO)
    turno_1_fin: Optional[str] = Field(None, pattern=HORA_FIN)
    turno_2_inicio: Optional[str] = Field(None, pattern=HORA_INICIO)
    turno_2_fin: Optional[str] = Field(None, pattern=HORA_FIN)


class TrabajadorRead(BaseModel):
    """Representación completa de un trabajador."""

    id: str
    proyecto_id: str
    nombre: str
    turno_1_inicio: str
    turno_1_fin: str
    turno_2_inicio: Optional[str]
    turno_2_fin: Optional[str]

    model_config = {"from_attributes": True}


# Conserva el contrato HTTP de una lista JSON, con cota antes del servicio.
TrabajadoresBulk = Annotated[List[TrabajadorCreate], Field(max_length=MAX_BULK_ITEMS)]

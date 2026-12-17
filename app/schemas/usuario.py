"""
Schemas Pydantic — Usuario y VisitaUsuario.

Define los contratos de entrada/salida de la API para los recursos Usuario y VisitaUsuario.
"""

from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Annotated, List, Optional

from security.limits import MAX_BULK_ITEMS, MAX_VISITS_PER_USER, MAX_WORKER_REFERENCES

TIPOS_RESTRICCION_VALIDOS = {"hard", "medium", "none"}
DIAS_VALIDOS = {"lunes", "martes", "miercoles", "jueves", "viernes"}
ReferenciaTrabajador = Annotated[str, Field(min_length=1, max_length=255)]


class VisitaCreate(BaseModel):
    """Datos de una visita dentro del plan semanal de un usuario."""

    dia_semana: str = Field(..., max_length=15, description="lunes | martes | miercoles | jueves | viernes")
    hora: str = Field(..., pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$", description="Hora deseada en formato HH:MM")
    duracion_minutos: int = Field(..., gt=0, le=1440)
    flexibilidad_minutos: int = Field(30, ge=0, le=1440)

    @field_validator("dia_semana")
    @classmethod
    def normalizar_dia(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in DIAS_VALIDOS:
            raise ValueError(f"'dia_semana' debe ser uno de: {sorted(DIAS_VALIDOS)}")
        return value

    @model_validator(mode="after")
    def validar_duracion_en_dia(self) -> "VisitaCreate":
        horas, minutos = map(int, self.hora.split(":"))
        primer_inicio = max(0, horas * 60 + minutos - self.flexibilidad_minutos)
        if primer_inicio + self.duracion_minutos > 1440:
            raise ValueError("La visita debe poder finalizar dentro del día, considerando su flexibilidad.")
        return self


class VisitaRead(BaseModel):
    """Representación completa de una visita."""

    id: str
    usuario_id: str
    dia_semana: str
    hora: str
    duracion_minutos: int
    flexibilidad_minutos: int

    model_config = {"from_attributes": True}


class UsuarioCreate(BaseModel):
    """Datos necesarios para crear un usuario con su plan semanal."""

    nombre: str = Field(..., min_length=1, max_length=255)
    direccion: str = Field(..., min_length=1, max_length=500)
    restriccion: str = Field("none", max_length=10, description="hard | medium | none")
    trabajadores_fijos: Optional[List[ReferenciaTrabajador]] = Field(
        None,
        max_length=MAX_WORKER_REFERENCES,
        description="Lista de nombres de trabajadores con restricción hard",
    )
    trabajadores_preferidos: Optional[List[ReferenciaTrabajador]] = Field(
        None,
        max_length=MAX_WORKER_REFERENCES,
        description="Lista de nombres de trabajadores preferidos (restricción medium)",
    )
    visitas: List[VisitaCreate] = Field(..., min_length=1, max_length=MAX_VISITS_PER_USER,
                                       description="Plan semanal del usuario (máximo 50 visitas)")

    @field_validator("restriccion")
    @classmethod
    def normalizar_restriccion(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in TIPOS_RESTRICCION_VALIDOS:
            raise ValueError(f"'restriccion' debe ser uno de: {sorted(TIPOS_RESTRICCION_VALIDOS)}")
        return value

    @model_validator(mode="after")
    def validar_restriccion(self) -> "UsuarioCreate":
        if self.restriccion == "hard" and not self.trabajadores_fijos:
            raise ValueError("Si 'restriccion' es 'hard', debe informarse 'trabajadores_fijos'.")
        return self


class UsuarioUpdate(BaseModel):
    """Datos actualizables de un usuario. Todos los campos son opcionales."""

    nombre: Optional[str] = Field(None, min_length=1, max_length=255)
    direccion: Optional[str] = Field(None, min_length=1, max_length=500)
    restriccion: Optional[str] = Field(None, max_length=10)
    trabajadores_fijos: Optional[List[ReferenciaTrabajador]] = Field(None, max_length=MAX_WORKER_REFERENCES)
    trabajadores_preferidos: Optional[List[ReferenciaTrabajador]] = Field(None, max_length=MAX_WORKER_REFERENCES)
    visitas: Optional[List[VisitaCreate]] = Field(None, min_length=1, max_length=MAX_VISITS_PER_USER)

    @field_validator("restriccion")
    @classmethod
    def normalizar_restriccion(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return UsuarioCreate.normalizar_restriccion(value)


class UsuarioRead(BaseModel):
    """Representación completa de un usuario con su plan semanal."""

    id: str
    proyecto_id: str
    nombre: str
    direccion: str
    restriccion: str
    trabajadores_fijos: Optional[List[str]]
    trabajadores_preferidos: Optional[List[str]]
    visitas: List[VisitaRead]

    model_config = {"from_attributes": True}


UsuariosBulk = Annotated[List[UsuarioCreate], Field(max_length=MAX_BULK_ITEMS)]

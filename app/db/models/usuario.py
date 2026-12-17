"""
Modelos ORM — Usuario y VisitaUsuario.

`Usuario` almacena los datos del beneficiario de asistencia domiciliaria
y sus preferencias/restricciones de trabajador.

`VisitaUsuario` almacena cada franja de atención del plan semanal.
Cada visita pertenece a un usuario (relación 1:N).
"""

import uuid

from sqlalchemy import String, Integer, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.base import Base


class Usuario(Base):
    """Beneficiario de asistencia domiciliaria perteneciente a un proyecto."""

    __tablename__ = "usuarios"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    proyecto_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("proyectos.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    nombre: Mapped[str] = mapped_column(String(255), nullable=False)
    direccion: Mapped[str] = mapped_column(String(500), nullable=False)

    # Restricción de trabajador: "hard" | "medium" | "none"
    restriccion: Mapped[str] = mapped_column(String(10), nullable=False, default="none")

    # Listas de trabajadores almacenadas como JSON arrays.
    # Ejemplo: ["NOMBRE TRABAJADOR 1", "NOMBRE TRABAJADOR 2"]
    trabajadores_fijos: Mapped[list | None] = mapped_column(JSON, nullable=True)
    trabajadores_preferidos: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # --- Relaciones ---
    proyecto: Mapped["Proyecto"] = relationship(  # noqa: F821
        "Proyecto",
        back_populates="usuarios",
    )
    visitas: Mapped[list["VisitaUsuario"]] = relationship(
        "VisitaUsuario",
        back_populates="usuario",
        cascade="all, delete-orphan",
    )


class VisitaUsuario(Base):
    """Franja de atención del plan semanal de un usuario."""

    __tablename__ = "visitas_usuario"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    usuario_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("usuarios.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Día de la semana: lunes | martes | miercoles | jueves | viernes
    dia_semana: Mapped[str] = mapped_column(String(15), nullable=False)

    # Hora de inicio deseada en formato HH:MM
    hora: Mapped[str] = mapped_column(String(5), nullable=False)

    # Duración de la atención en minutos
    duracion_minutos: Mapped[int] = mapped_column(Integer, nullable=False)

    # Ventana de flexibilidad horaria en minutos (default 30)
    flexibilidad_minutos: Mapped[int] = mapped_column(Integer, nullable=False, default=30)

    # --- Relaciones ---
    usuario: Mapped["Usuario"] = relationship(
        "Usuario",
        back_populates="visitas",
    )

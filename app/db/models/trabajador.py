"""
Modelo ORM — Trabajador.

Almacena los datos de un trabajador real asociado a un proyecto.
Un trabajador puede tener uno o dos turnos diarios (jornada partida).
"""

import uuid

from sqlalchemy import String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.base import Base


class Trabajador(Base):
    """Trabajador de asistencia domiciliaria perteneciente a un proyecto."""

    __tablename__ = "trabajadores"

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

    # Turno 1 (obligatorio)
    turno_1_inicio: Mapped[str] = mapped_column(String(5), nullable=False)  # HH:MM
    turno_1_fin: Mapped[str] = mapped_column(String(5), nullable=False)    # HH:MM

    # Turno 2 (opcional — jornada partida)
    turno_2_inicio: Mapped[str | None] = mapped_column(String(5), nullable=True)
    turno_2_fin: Mapped[str | None] = mapped_column(String(5), nullable=True)

    # --- Relaciones ---
    proyecto: Mapped["Proyecto"] = relationship(  # noqa: F821
        "Proyecto",
        back_populates="trabajadores",
    )

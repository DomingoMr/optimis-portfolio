"""
Modelo ORM — Proyecto.

Un Proyecto agrupa los trabajadores y usuarios sobre los que se ejecutan
las optimizaciones. Actúa como contenedor/tenant a nivel de datos.
"""

import uuid
from datetime import datetime

from sqlalchemy import String, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.base import Base


class Proyecto(Base):
    """Representa un proyecto de planificación de asistencia domiciliaria."""

    __tablename__ = "proyectos"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    nombre: Mapped[str] = mapped_column(String(255), nullable=False)
    sede_central: Mapped[str] = mapped_column(String(500), nullable=False)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # --- Relaciones ---
    trabajadores: Mapped[list["Trabajador"]] = relationship(  # noqa: F821
        "Trabajador",
        back_populates="proyecto",
        cascade="all, delete-orphan",
    )
    usuarios: Mapped[list["Usuario"]] = relationship(  # noqa: F821
        "Usuario",
        back_populates="proyecto",
        cascade="all, delete-orphan",
    )
    planificaciones: Mapped[list["Planificacion"]] = relationship(  # noqa: F821
        "Planificacion",
        back_populates="proyecto",
        cascade="all, delete-orphan",
    )

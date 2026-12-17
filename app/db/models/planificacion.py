"""
Modelo ORM — Planificacion.

Almacena el resultado de cada ejecución del optimizador para un proyecto.
El calendario completo y el resumen ejecutivo se guardan como JSON para
máxima flexibilidad ante cambios futuros en la estructura del resultado.
"""

import uuid
from datetime import datetime

from sqlalchemy import String, ForeignKey, JSON, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.base import Base


class Planificacion(Base):
    """
    Resultado de una ejecución del optimizador para un proyecto.

    Campos:
        parametros  : Dict con los parámetros de ejecución (BALANCEAR_CARGA_SEMANAL, etc.)
        calendario  : Dict {trabajador: {dia: texto_ruta}} con los horarios generados.
        resumen     : Dict con las métricas ejecutivas (visitas asignadas, arrastres, etc.)
    """

    __tablename__ = "planificaciones"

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
    creada_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Parámetros de optimización utilizados en esta ejecución
    parametros: Mapped[dict] = mapped_column(JSON, nullable=False)

    # Resultado completo: {trabajador: {dia: "texto con la ruta"}}
    calendario: Mapped[dict] = mapped_column(JSON, nullable=False)

    # Métricas y resumen ejecutivo de la planificación
    resumen: Mapped[dict] = mapped_column(JSON, nullable=False)

    # --- Relaciones ---
    proyecto: Mapped["Proyecto"] = relationship(  # noqa: F821
        "Proyecto",
        back_populates="planificaciones",
    )

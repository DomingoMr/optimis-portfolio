"""
Configuración central de la base de datos.

Define la Base declarativa de SQLAlchemy de la que heredan todos los modelos ORM.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Clase base de la que heredan todos los modelos ORM de Optimis."""
    pass

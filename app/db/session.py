"""
Gestión del engine y las sesiones de base de datos.

Expone:
- `engine`       : Motor SQLAlchemy conectado a la BD configurada en .env.
- `SessionLocal` : Fábrica de sesiones sincrónicas.
- `get_db`       : Dependencia de FastAPI que proporciona (y cierra) una sesión por request.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from typing import Generator

from config import database_url

DATABASE_URL: str = database_url()

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    hide_parameters=True,
    echo=False,  # Cambiar a True para debug SQL
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


def get_db() -> Generator[Session, None, None]:
    """
    Dependencia de FastAPI.

    Yields una sesión de base de datos activa y la cierra al finalizar el request,
    tanto en caso de éxito como de excepción.
    """
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()

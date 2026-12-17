"""
Servicio — Usuario.

Encapsula todas las operaciones de base de datos relacionadas con los modelos
Usuario y VisitaUsuario.
"""

import uuid
from typing import List

from sqlalchemy.orm import Session, joinedload

from db.models.usuario import Usuario, VisitaUsuario
from schemas.usuario import UsuarioCreate, UsuarioUpdate, VisitaCreate
from security.limits import (
    DEFAULT_PAGE_SIZE, MAX_USERS_PER_PROJECT, MAX_VISITS_PER_PROJECT,
    validar_bulk, validar_limite, validar_paginacion,
)


def bulk_crear_usuarios(
    db: Session,
    proyecto_id: str,
    lista: List[UsuarioCreate],
    reemplazar: bool = False,
) -> List[Usuario]:
    """
    Carga una lista de usuarios (con sus visitas) asociados a un proyecto.

    Args:
        db: Sesión activa de SQLAlchemy.
        proyecto_id: UUID del proyecto.
        lista: Lista de schemas UsuarioCreate.
        reemplazar: Si True, elimina los usuarios existentes del proyecto antes de insertar.

    Returns:
        Lista de instancias Usuario creadas (con visitas cargadas).
    """
    validar_bulk(len(lista))
    usuarios_existentes = 0 if reemplazar else db.query(Usuario).filter(Usuario.proyecto_id == proyecto_id).count()
    visitas_existentes = 0 if reemplazar else _contar_visitas_proyecto(db, proyecto_id)
    validar_limite(usuarios_existentes + len(lista), MAX_USERS_PER_PROJECT, "usuarios por proyecto")
    validar_limite(visitas_existentes + sum(len(datos.visitas) for datos in lista),
                   MAX_VISITS_PER_PROJECT, "visitas por proyecto")
    if reemplazar:
        # Borrado explícito además de la FK: funciona también con SQLite sintético
        # y ocurre solo después de comprobar el estado final completo.
        ids_usuarios = db.query(Usuario.id).filter(Usuario.proyecto_id == proyecto_id)
        db.query(VisitaUsuario).filter(VisitaUsuario.usuario_id.in_(ids_usuarios)).delete(synchronize_session=False)
        db.query(Usuario).filter(Usuario.proyecto_id == proyecto_id).delete()

    nuevos = []
    for datos in lista:
        usuario = _construir_usuario(proyecto_id, datos)
        db.add(usuario)
        nuevos.append(usuario)

    db.commit()
    for u in nuevos:
        db.refresh(u)
    return nuevos


def crear_usuario(db: Session, proyecto_id: str, datos: UsuarioCreate) -> Usuario:
    """
    Añade un único usuario (con su plan semanal) a un proyecto.

    Args:
        db: Sesión activa de SQLAlchemy.
        proyecto_id: UUID del proyecto.
        datos: Schema con los datos del usuario y sus visitas.

    Returns:
        La instancia Usuario creada.
    """
    existentes = db.query(Usuario).filter(Usuario.proyecto_id == proyecto_id).count()
    validar_limite(existentes + 1, MAX_USERS_PER_PROJECT, "usuarios por proyecto")
    validar_limite(_contar_visitas_proyecto(db, proyecto_id) + len(datos.visitas),
                   MAX_VISITS_PER_PROJECT, "visitas por proyecto")
    usuario = _construir_usuario(proyecto_id, datos)
    db.add(usuario)
    db.commit()
    db.refresh(usuario)
    return usuario


def listar_usuarios(
    db: Session, proyecto_id: str, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0,
) -> List[Usuario]:
    """
    Retorna una página de usuarios de un proyecto con sus visitas cargadas.

    Usa eager loading para evitar N+1 queries.
    """
    validar_paginacion(limit, offset)
    return (
        db.query(Usuario)
        .options(joinedload(Usuario.visitas))
        .filter(Usuario.proyecto_id == proyecto_id)
        .order_by(Usuario.nombre, Usuario.id)
        .offset(offset)
        .limit(limit)
        .all()
    )


def obtener_usuario_o_404(db: Session, proyecto_id: str, usuario_id: str) -> Usuario:
    """
    Obtiene un usuario por ID dentro de un proyecto o lanza ValueError.

    Raises:
        ValueError: Si el usuario no existe o no pertenece al proyecto.
    """
    usuario = (
        db.query(Usuario)
        .options(joinedload(Usuario.visitas))
        .filter(Usuario.id == usuario_id, Usuario.proyecto_id == proyecto_id)
        .first()
    )
    if not usuario:
        raise ValueError(f"Usuario '{usuario_id}' no encontrado en el proyecto '{proyecto_id}'.")
    return usuario


def actualizar_usuario(
    db: Session,
    proyecto_id: str,
    usuario_id: str,
    datos: UsuarioUpdate,
) -> Usuario:
    """
    Actualiza los campos informados de un usuario (PATCH semántico).

    Si se incluye 'visitas', reemplaza el plan semanal completo del usuario.

    Args:
        db: Sesión activa de SQLAlchemy.
        proyecto_id: UUID del proyecto.
        usuario_id: UUID del usuario.
        datos: Schema con los campos a actualizar.

    Returns:
        La instancia Usuario actualizada.
    """
    usuario = obtener_usuario_o_404(db, proyecto_id, usuario_id)

    campos = datos.model_dump(exclude_none=True)

    estado = {
        "nombre": usuario.nombre,
        "direccion": usuario.direccion,
        "restriccion": usuario.restriccion,
        "trabajadores_fijos": usuario.trabajadores_fijos,
        "trabajadores_preferidos": usuario.trabajadores_preferidos,
        "visitas": [VisitaCreate.model_validate(visita, from_attributes=True) for visita in usuario.visitas],
    }
    # Valida restricciones que dependen de varios campos sin modificar antes la BD.
    UsuarioCreate.model_validate({**estado, **campos})

    if datos.visitas is not None:
        visitas_finales = _contar_visitas_proyecto(db, proyecto_id) - len(usuario.visitas) + len(datos.visitas)
        validar_limite(visitas_finales, MAX_VISITS_PER_PROJECT, "visitas por proyecto")

    # Si se envían nuevas visitas, reemplazar el plan semanal completo
    campos.pop("visitas", None)
    nuevas_visitas = datos.visitas
    for campo, valor in campos.items():
        setattr(usuario, campo, valor)

    if nuevas_visitas is not None:
        # Eliminar visitas existentes y crear las nuevas
        db.query(VisitaUsuario).filter(VisitaUsuario.usuario_id == usuario_id).delete()
        for visita_datos in nuevas_visitas:
            visita = _construir_visita(usuario_id, visita_datos)
            db.add(visita)

    db.commit()
    db.refresh(usuario)
    return usuario


def eliminar_usuario(db: Session, proyecto_id: str, usuario_id: str) -> None:
    """
    Elimina un usuario (y en cascada sus visitas) de un proyecto.

    Raises:
        ValueError: Si el usuario no existe.
    """
    usuario = obtener_usuario_o_404(db, proyecto_id, usuario_id)
    db.delete(usuario)
    db.commit()


# ---------------------------------------------------------------------------
# Helpers privados
# ---------------------------------------------------------------------------

def _contar_visitas_proyecto(db: Session, proyecto_id: str) -> int:
    return (db.query(VisitaUsuario).join(Usuario, VisitaUsuario.usuario_id == Usuario.id)
            .filter(Usuario.proyecto_id == proyecto_id).count())

def _construir_usuario(proyecto_id: str, datos: UsuarioCreate) -> Usuario:
    """Instancia un Usuario y sus VisitaUsuario a partir del schema de creación."""
    usuario_id = str(uuid.uuid4())
    usuario = Usuario(
        id=usuario_id,
        proyecto_id=proyecto_id,
        nombre=datos.nombre,
        direccion=datos.direccion,
        restriccion=datos.restriccion,
        trabajadores_fijos=datos.trabajadores_fijos,
        trabajadores_preferidos=datos.trabajadores_preferidos,
    )
    for visita_datos in datos.visitas:
        visita = _construir_visita(usuario_id, visita_datos)
        usuario.visitas.append(visita)
    return usuario


def _construir_visita(usuario_id: str, datos) -> VisitaUsuario:
    """Instancia una VisitaUsuario a partir del schema de creación."""
    return VisitaUsuario(
        id=str(uuid.uuid4()),
        usuario_id=usuario_id,
        dia_semana=datos.dia_semana.lower(),
        hora=datos.hora,
        duracion_minutos=datos.duracion_minutos,
        flexibilidad_minutos=datos.flexibilidad_minutos,
    )

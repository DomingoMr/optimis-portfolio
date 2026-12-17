"""
Servicio — Optimización.

Orquesta la ejecución del optimizador de rutas a partir de los datos
almacenados en la base de datos para un proyecto dado.

El pipeline común adapta los datos de BD o CSV, coordina la asignación semanal y
los motores diarios y preserva las restricciones duras en cada fase. La entrada
HTTP persiste un resultado serializable, incluso si hay visitas pendientes.
"""

import os
import sys
import tempfile
import uuid
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from typing import Any, Dict, Tuple

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core.data_model import GestorDatos
from core.coordinator_simulator import SimuladorCoordinador
from core.optimizer import OptimizadorRutas, ParametrosOptimizacion
from core.osrm_api import MotorOSRM
from core.weekly_assignment import ParametrosAsignacionSemanal, PlanificadorAsignacionSemanal
from db.models.planificacion import Planificacion
from db.models.proyecto import Proyecto
from schemas.optimizacion import ParametrosOptimizacionRequest
from services.proyecto_service import obtener_proyecto_o_404
from utils.data_loader import cargar_trabajadores_desde_csv, cargar_usuarios_desde_csv
from utils.geocoder import Geocodificador
from utils.pdf_generator import crear_pdf_horarios
from security.limits import (
    DEFAULT_PAGE_SIZE, MAX_USERS_PER_PROJECT, MAX_VISITS_PER_PROJECT,
    MAX_WORKERS_PER_PROJECT, validar_limite, validar_paginacion,
)

DIAS_SEMANA = ["lunes", "martes", "miercoles", "jueves", "viernes"]
APP_DIR = os.path.dirname(os.path.dirname(__file__))
RUTA_CSV_TRABAJADORES_DEFECTO = os.path.join(APP_DIR, "data", "trabajadores.csv")
RUTA_CSV_USUARIOS_DEFECTO = os.path.join(APP_DIR, "data", "usuarios.csv")
SEDE_CENTRAL_DEFECTO = ""
DESCRIPCIONES_MODO_PLANIFICACION = {
    "coordinador": "Simulación coordinador - no optimizada",
    "optimizador": "Optimizador OR-Tools",
}


# ---------------------------------------------------------------------------
# Punto de entrada público
# ---------------------------------------------------------------------------

def ejecutar_optimizacion(
    db: Session,
    proyecto_id: str,
    parametros: ParametrosOptimizacionRequest,
) -> Tuple[bytes, str]:
    """
    Ejecuta el optimizador para un proyecto y devuelve el PDF generado.

    Además de devolver el PDF, persiste el resultado en la tabla `planificaciones`.

    Args:
        db: Sesión activa de SQLAlchemy.
        proyecto_id: UUID del proyecto a optimizar.
        parametros: Parámetros de configuración de la optimización.

    Returns:
        Tupla (contenido_pdf_bytes, nombre_fichero_pdf).

    Raises:
        ValueError: Si el proyecto no existe o no tiene datos suficientes.
        RuntimeError: Si el optimizador detecta un error irrecuperable.
    """
    proyecto = obtener_proyecto_o_404(db, proyecto_id)

    # 1. Cargar datos desde BD al GestorDatos del core
    gestor = _construir_gestor_desde_bd(db, proyecto)

    if not gestor.trabajadores_reales:
        raise ValueError("El proyecto no tiene trabajadores. Añade trabajadores antes de optimizar.")
    if not gestor.usuarios:
        raise ValueError("El proyecto no tiene usuarios. Añade usuarios antes de optimizar.")

    # 2. Construir parámetros del optimizador
    params_opt = ParametrosOptimizacion(
        espera_maxima_minutos=parametros.tiempo_espera_max_minutos,
        enforzar_continuidad=parametros.continuidad_activa,
    )
    params_semanal = ParametrosAsignacionSemanal(
        activar_balanceo=parametros.balancear_carga_semanal,
        modo_ruta=parametros.modo_ruta,
    )

    # 3. Ejecutar el pipeline compartido por la API y la entrada CSV.
    calendario_final, datos_resumen = _ejecutar_pipeline_optimizacion(
        gestor=gestor,
        sede_central=proyecto.sede_central,
        parametros_opt=params_opt,
        parametros_semanal=params_semanal,
        tiempo_extra_max=parametros.tiempo_extra_semanal_max_minutos,
        continuidad_activa=parametros.continuidad_activa,
        modo_ruta=parametros.modo_ruta,
        modo_planificacion=parametros.modo_planificacion,
    )

    # 4. Generar PDF en fichero temporal
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        ruta_tmp = tmp.name

    try:
        crear_pdf_horarios(calendario_final, ruta_salida=ruta_tmp, datos_resumen=datos_resumen)
        with open(ruta_tmp, "rb") as f:
            pdf_bytes = f.read()
    finally:
        if os.path.exists(ruta_tmp):
            os.remove(ruta_tmp)

    # 5. Persistir resultado en BD
    _persistir_planificacion(
        db=db,
        proyecto_id=proyecto_id,
        parametros=parametros,
        calendario=calendario_final,
        resumen=datos_resumen,
    )

    modo = parametros.modo_planificacion
    nombre_fichero = f"planificacion_{modo}_{proyecto.nombre.replace(' ', '_')}_{date.today().isoformat()}.pdf"
    return pdf_bytes, nombre_fichero


def ejecutar_optimizacion_desde_csv(
    ruta_trabajadores: str = RUTA_CSV_TRABAJADORES_DEFECTO,
    ruta_usuarios: str = RUTA_CSV_USUARIOS_DEFECTO,
    ruta_salida: str | None = None,
    sede_central: str = SEDE_CENTRAL_DEFECTO,
    parametros: ParametrosOptimizacionRequest | None = None,
) -> Tuple[str, Dict[str, Any]]:
    """
    Ejecuta el optimizador usando los CSV locales, sin pasar por el front ni por la BD.

    Pensado para pruebas rápidas durante desarrollo. Reutiliza el mismo pipeline que
    el endpoint de optimización, pero no persiste planificaciones.
    """
    parametros = parametros or ParametrosOptimizacionRequest()
    if not sede_central:
        raise ValueError("La ejecución CSV requiere indicar expresamente una sede de prueba.")
    ruta_salida = ruta_salida or os.path.join(
        APP_DIR,
        f"planificacion_{parametros.modo_planificacion}_{date.today().isoformat()}.pdf",
    )

    gestor = GestorDatos()
    cargar_trabajadores_desde_csv(gestor, ruta_trabajadores)
    cargar_usuarios_desde_csv(gestor, ruta_usuarios)

    if not gestor.trabajadores_reales:
        raise ValueError("El CSV de trabajadores no contiene trabajadores válidos.")
    if not gestor.usuarios:
        raise ValueError("El CSV de usuarios no contiene usuarios válidos.")

    params_opt = ParametrosOptimizacion(
        espera_maxima_minutos=parametros.tiempo_espera_max_minutos,
        enforzar_continuidad=parametros.continuidad_activa,
    )
    params_semanal = ParametrosAsignacionSemanal(
        activar_balanceo=parametros.balancear_carga_semanal,
        modo_ruta=parametros.modo_ruta,
    )

    calendario_final, datos_resumen = _ejecutar_pipeline_optimizacion(
        gestor=gestor,
        sede_central=sede_central,
        parametros_opt=params_opt,
        parametros_semanal=params_semanal,
        tiempo_extra_max=parametros.tiempo_extra_semanal_max_minutos,
        continuidad_activa=parametros.continuidad_activa,
        modo_ruta=parametros.modo_ruta,
        modo_planificacion=parametros.modo_planificacion,
    )

    directorio_salida = os.path.dirname(os.path.abspath(ruta_salida))
    if directorio_salida:
        os.makedirs(directorio_salida, exist_ok=True)
    crear_pdf_horarios(calendario_final, ruta_salida=ruta_salida, datos_resumen=datos_resumen)

    return os.path.abspath(ruta_salida), datos_resumen


def listar_planificaciones(db: Session, proyecto_id: str, *, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0):
    """Retorna el historial de planificaciones de un proyecto."""
    obtener_proyecto_o_404(db, proyecto_id)
    validar_paginacion(limit, offset)
    return (
        db.query(Planificacion)
        .filter(Planificacion.proyecto_id == proyecto_id)
        .order_by(Planificacion.creada_en.desc(), Planificacion.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


# ---------------------------------------------------------------------------
# Construcción del GestorDatos desde la base de datos
# ---------------------------------------------------------------------------

def _construir_gestor_desde_bd(db: Session, proyecto: Proyecto) -> GestorDatos:
    """
    Traduce los modelos ORM del proyecto al GestorDatos que usa el core.

    Este es el único punto de adaptación entre la BD y la lógica de optimización.
    No modifica ningún algoritmo; solo convierte tipos de datos.
    """
    from db.models.trabajador import Trabajador as TrabajadorORM
    from db.models.usuario import Usuario as UsuarioORM
    from db.models.usuario import VisitaUsuario
    from sqlalchemy import func
    from sqlalchemy.orm import joinedload

    # Las cuotas de escritura no son un bloqueo entre procesos. Antes de construir
    # el modelo, verificar otra vez el tamaño real sin cargar los datos personales.
    validar_limite(db.query(func.count(TrabajadorORM.id)).filter(
        TrabajadorORM.proyecto_id == proyecto.id).scalar(), MAX_WORKERS_PER_PROJECT, "trabajadores por proyecto")
    validar_limite(db.query(func.count(UsuarioORM.id)).filter(
        UsuarioORM.proyecto_id == proyecto.id).scalar(), MAX_USERS_PER_PROJECT, "usuarios por proyecto")
    validar_limite(db.query(func.count(VisitaUsuario.id)).join(UsuarioORM).filter(
        UsuarioORM.proyecto_id == proyecto.id).scalar(), MAX_VISITS_PER_PROJECT, "visitas por proyecto")

    gestor = GestorDatos()

    # --- Cargar trabajadores ---
    trabajadores_orm = (
        db.query(TrabajadorORM)
        .filter(TrabajadorORM.proyecto_id == proyecto.id)
        .order_by(TrabajadorORM.nombre)
        .all()
    )
    for t in trabajadores_orm:
        turnos = [(t.turno_1_inicio, t.turno_1_fin)]
        if t.turno_2_inicio and t.turno_2_fin:
            turnos.append((t.turno_2_inicio, t.turno_2_fin))
        gestor.cargar_trabajador(t.nombre, turnos)

    # --- Cargar usuarios ---
    usuarios_orm = (
        db.query(UsuarioORM)
        .options(joinedload(UsuarioORM.visitas))
        .filter(UsuarioORM.proyecto_id == proyecto.id)
        .order_by(UsuarioORM.nombre)
        .all()
    )
    for u in usuarios_orm:
        plan_visitas = [
            {
                "dia": v.dia_semana,
                "hora": v.hora,
                "duracion": v.duracion_minutos,
                "flexibilidad": v.flexibilidad_minutos,
            }
            for v in u.visitas
        ]
        if not plan_visitas:
            continue  # Usuarios sin visitas se omiten en la optimización

        gestor.cargar_usuario_semanal(
            nombre=u.nombre,
            direccion=u.direccion,
            plan_visitas=plan_visitas,
            trabajadores_fijos=u.trabajadores_fijos or None,
            trabajadores_preferidos=u.trabajadores_preferidos or None,
            restriccion=u.restriccion,
        )

    return gestor


# ---------------------------------------------------------------------------
# Pipeline de planificación compartido por API y CSV
# ---------------------------------------------------------------------------

def _ejecutar_pipeline_optimizacion(
    gestor: GestorDatos,
    sede_central: str,
    parametros_opt: ParametrosOptimizacion,
    parametros_semanal: ParametrosAsignacionSemanal,
    tiempo_extra_max: int,
    continuidad_activa: bool,
    modo_ruta: str,
    modo_planificacion: str = "coordinador",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Coordina asignación semanal, planificación diaria y resumen de resultados.
    El rescate conserva los límites duros y solo sustituye una solución si mejora
    el número de visitas o, a igualdad, reduce extra, desviaciones o desplazamientos.

    Returns:
        Tupla (calendario_final_pdf, datos_resumen_pdf)
    """
    geo = Geocodificador()
    osrm = MotorOSRM(modo_ruta=modo_ruta)
    if modo_planificacion not in DESCRIPCIONES_MODO_PLANIFICACION:
        raise ValueError(
            f"Modo de planificación no válido: '{modo_planificacion}'. "
            "Usa 'coordinador' u 'optimizador'."
        )

    # --- Fase global: geocodificación ---
    direcciones_semana = [sede_central] + sorted({u.direccion for u in gestor.usuarios})
    dict_coord_global, geo_fallos_global = geo.obtener_coordenadas(direcciones_semana)
    if sede_central not in dict_coord_global:
        raise RuntimeError("No se pudo geocodificar la sede central.")

    # --- Fase global: asignación semanal (continuidad) ---
    asignaciones_globales: Dict[str, str] = {}
    resumen_asignacion: Dict[str, Any] = {
        "usuarios_asignados": 0,
        "trabajadores_activos": 0,
        "overtime_aproximado_total": 0,
        "advertencias": [],
        "balanceo_activado": parametros_semanal.activar_balanceo,
    }

    if continuidad_activa and modo_planificacion == "optimizador":
        asignador = PlanificadorAsignacionSemanal(
            usuarios=gestor.usuarios,
            trabajadores_reales=gestor.trabajadores_reales,
            coordenadas_por_direccion=dict_coord_global,
            parametros=parametros_semanal,
        )
        asignaciones_globales, resumen_asignacion = asignador.resolver()
        _aplicar_asignacion_semanal_global(gestor, asignaciones_globales)

    # --- Bucle diario ---
    calendario_unificado = {
        t.nombre: {dia: [] for dia in DIAS_SEMANA}
        for t in gestor.trabajadores_reales
    }

    resumen_dias: Dict[str, Any] = {}
    tareas_arrastradas = []
    horas_extra_semana: Dict[str, Dict[str, int]] = {}
    overtime_semana: Dict[str, int] = {}
    arrastres_semana = []
    stats_usuarios: Dict[str, Any] = {}
    stats_trabajadores: Dict[str, Any] = {}
    usuarios_por_id = {u.usuario_id: u for u in gestor.usuarios}

    for dia in DIAS_SEMANA:
        tareas_dia = gestor.obtener_tareas_del_dia(dia)

        # Inyección de arrastradas (misma lógica que el main original)
        if tareas_arrastradas:
            usuarios_con_visita_natural = {t.usuario_id for t in tareas_dia}
            nuevas_arrastradas = []
            postergadas = []
            for tarea in tareas_arrastradas:
                if tarea.usuario_id in usuarios_con_visita_natural:
                    postergadas.append(tarea)
                else:
                    nuevas_arrastradas.append(tarea)
            tareas_dia.extend(nuevas_arrastradas)
            tareas_arrastradas = postergadas

        if not tareas_dia:
            continue

        if continuidad_activa and modo_planificacion == "coordinador":
            for tarea in tareas_dia:
                trabajador_asignado = asignaciones_globales.get(tarea.usuario_id)
                if trabajador_asignado:
                    tarea.trabajador_bloqueado = trabajador_asignado

        tareas_validas = []
        coordenadas_validas = [dict_coord_global[sede_central]]
        tareas_sin_coord = []

        for tarea in tareas_dia:
            if tarea.direccion in dict_coord_global:
                tareas_validas.append(tarea)
                coordenadas_validas.append(dict_coord_global[tarea.direccion])
            else:
                tareas_sin_coord.append(tarea)

        if not tareas_validas:
            resumen_dias[dia] = {
                "total": len(tareas_dia),
                "asignadas": 0,
                "sin_coord": tareas_sin_coord,
                "omitidas": [],
                "geo_fallos": geo_fallos_global,
                "rescatadas": 0,
            }
            continue

        matriz_tiempos = osrm.calcular_matriz_tiempos(coordenadas_validas)

        presupuesto_overtime = {
            t.id_real: max(0, tiempo_extra_max - overtime_semana.get(t.id_real, 0))
            for t in gestor.trabajadores_virtuales
        }

        # Fase 1: resolución normal
        optimizador = _crear_motor_planificacion(
            modo_planificacion=modo_planificacion,
            matriz_tiempos=matriz_tiempos,
            tareas_validas=tareas_validas,
            trabajadores_virtuales=gestor.trabajadores_virtuales,
            presupuesto_overtime=presupuesto_overtime,
            parametros_opt=parametros_opt,
        )
        rutas_del_dia = optimizador.resolver()

        omitidas_tras_fase_1 = list(getattr(optimizador, "omitidas_dia", []))
        rescatadas_dia = 0

        # Fase 2: otros costes blandos, conservando todas las restricciones duras.
        # Un segundo solve no garantiza mejorar al primero: conservar el mejor.
        if omitidas_tras_fase_1:
            candidato = _crear_motor_planificacion(
                modo_planificacion=modo_planificacion,
                matriz_tiempos=matriz_tiempos,
                tareas_validas=tareas_validas,
                trabajadores_virtuales=gestor.trabajadores_virtuales,
                presupuesto_overtime=presupuesto_overtime,
                modo_rescate=True,
                parametros_opt=parametros_opt,
            )
            rutas_candidatas = candidato.resolver()
            if _puntuacion_plan_diario(candidato) > _puntuacion_plan_diario(optimizador):
                optimizador, rutas_del_dia = candidato, rutas_candidatas
            rescatadas_dia = max(0, len(omitidas_tras_fase_1) - len(optimizador.omitidas_dia))

        for trabajador_real, minutos in optimizador.horas_extra_dia.items():
            if minutos < 0 or minutos > presupuesto_overtime.get(trabajador_real, 0):
                raise RuntimeError("La planificación excede el presupuesto semanal de horas extra.")

        # Validación de continuidad
        detalle_asignaciones = getattr(optimizador, "asignaciones_dia_detalle", {})
        if continuidad_activa:
            for usuario_id, trabajadores_dia in detalle_asignaciones.items():
                if len(trabajadores_dia) > 1:
                    raise RuntimeError("Se detectó una asignación diaria incompatible con la continuidad.")
                trabajador_global = asignaciones_globales.get(usuario_id)
                if trabajador_global and trabajador_global not in trabajadores_dia:
                    raise RuntimeError("Una asignación diaria no respeta la continuidad semanal.")
                if modo_planificacion == "coordinador" and usuario_id not in asignaciones_globales and trabajadores_dia:
                    asignaciones_globales[usuario_id] = next(iter(trabajadores_dia))

        # Acumular rutas al calendario unificado
        for id_virtual, ruta in rutas_del_dia.items():
            id_real = next(t.id_real for t in gestor.trabajadores_virtuales if t.id_virtual == id_virtual)
            if "Día Libre" not in ruta:
                calendario_unificado[id_real][dia].append(ruta)

        # Acumular estadísticas
        for visita in getattr(optimizador, "visitas_realizadas_dia", []):
            _acumular_stats_usuario(stats_usuarios, visita, usuarios_por_id)
            _acumular_stats_trabajador(stats_trabajadores, visita, dia)

        for trabajador_id, turnos in getattr(optimizador, "turnos_utilizados_dia", {}).items():
            _acumular_stats_jornada(stats_trabajadores, trabajador_id, turnos, dia)

        for desplazamiento in getattr(optimizador, "desplazamientos_dia", []):
            _acumular_desplazamiento_trabajador(stats_trabajadores, desplazamiento)

        for trab_id, minutos in getattr(optimizador, "horas_extra_dia", {}).items():
            horas_extra_semana.setdefault(trab_id, {})[dia] = minutos
            overtime_semana[trab_id] = overtime_semana.get(trab_id, 0) + minutos

        omitidas_optimizer = getattr(optimizador, "omitidas_dia", [])
        for tarea in omitidas_optimizer:
            if not tarea.dia_original:
                tarea.dia_original = dia
            if not hasattr(tarea, "_registrado_en_arrastres"):
                tarea._registrado_en_arrastres = True
                arrastres_semana.append((
                    tarea.nombre_usuario,
                    tarea.dia_original,
                    _descripcion_restriccion_trabajador(tarea),
                ))
        tareas_arrastradas.extend(omitidas_optimizer)

        resumen_dias[dia] = {
            "total": len(tareas_dia),
            "asignadas": len(tareas_dia) - len(tareas_sin_coord) - len(omitidas_optimizer),
            "sin_coord": tareas_sin_coord,
            "omitidas": omitidas_optimizer,
            "geo_fallos": geo_fallos_global,
            "rescatadas": rescatadas_dia,
        }

    # --- Construir estructuras para el PDF ---
    rescate_info = [
        (t.nombre_usuario, t.dia_original or "?", _descripcion_restriccion_trabajador(t))
        for t in tareas_arrastradas
    ]

    calendario_final_pdf: Dict[str, Any] = {}
    for trabajador, dias in calendario_unificado.items():
        calendario_final_pdf[trabajador] = {}
        for dia in DIAS_SEMANA:
            if not dias[dia]:
                calendario_final_pdf[trabajador][dia] = "Día Libre / Sin asignaciones"
            else:
                calendario_final_pdf[trabajador][dia] = "\n\n".join(dias[dia])

    usuarios_sin_visita = [
        usuario.nombre
        for usuario in gestor.usuarios
        if usuario.usuario_id not in stats_usuarios
    ]

    visitas_planificadas_por_usuario = {}
    minutos_planificados_usuario = {}
    restricciones_usuarios = {}
    for usuario in gestor.usuarios:
        visitas_planificadas_por_usuario[usuario.usuario_id] = len(usuario.plan_semanal)
        minutos_planificados_usuario[usuario.usuario_id] = sum(v.duracion_minutos for v in usuario.plan_semanal)
        restricciones_usuarios[usuario.usuario_id] = {
            "display_name": usuario.nombre,
            "trabajadores_fijos": list(usuario.trabajadores_fijos or []),
            "trabajadores_preferidos": list(usuario.trabajadores_preferidos or []),
            "trabajador_bloqueado": usuario.trabajador_bloqueado,
            "tipo_restriccion": usuario.tipo_restriccion,
        }

    sin_coord_usuario = [
        (u.nombre, u.direccion)
        for u in gestor.usuarios
        if u.direccion in set(geo_fallos_global)
    ]
    metricas_comerciales = _calcular_metricas_comerciales(stats_trabajadores)

    datos_resumen_pdf = {
        "fecha": date.today().strftime("%d/%m/%Y"),
        "modo_planificacion": modo_planificacion,
        "descripcion_modo": DESCRIPCIONES_MODO_PLANIFICACION[modo_planificacion],
        "total_usuarios": len(gestor.usuarios),
        "total_trabajadores": len(gestor.trabajadores_reales),
        "resumen_dias": resumen_dias,
        "arrastres": arrastres_semana,
        "rescate_info": rescate_info,
        "horas_extra": horas_extra_semana,
        "sin_coord": sin_coord_usuario,
        "stats_usuarios": {
            uid: {**su, "trabajadores": list(su["trabajadores"])}
            for uid, su in stats_usuarios.items()
        },
        "stats_trabajadores": {
            tid: {**st, "dias_trabajados": list(st["dias_trabajados"])}
            for tid, st in stats_trabajadores.items()
        },
        "usuarios_sin_visita": usuarios_sin_visita,
        "visitas_planificadas_usuario": visitas_planificadas_por_usuario,
        "minutos_planificados_usuario": minutos_planificados_usuario,
        "restricciones_usuarios": restricciones_usuarios,
        "metricas_comerciales": metricas_comerciales,
    }

    return calendario_final_pdf, datos_resumen_pdf


# ---------------------------------------------------------------------------
# Helpers privados del pipeline
# ---------------------------------------------------------------------------

def _puntuacion_plan_diario(motor) -> tuple:
    """Orden estable entre fases factibles; mayor es mejor, sin mezclar sus costes."""
    return (
        len(motor.visitas_realizadas_dia),
        -sum(motor.horas_extra_dia.values()),
        -sum(abs(visita["desviacion"]) for visita in motor.visitas_realizadas_dia),
        -sum(tramo["minutos"] for tramo in motor.desplazamientos_dia),
    )

def _crear_motor_planificacion(
    modo_planificacion: str,
    matriz_tiempos,
    tareas_validas,
    trabajadores_virtuales,
    presupuesto_overtime,
    parametros_opt: ParametrosOptimizacion,
    modo_rescate: bool = False,
    ignorar_quien: bool = False,
):
    """Construye el motor de planificación seleccionado para una fase diaria."""
    motor_cls = SimuladorCoordinador if modo_planificacion == "coordinador" else OptimizadorRutas
    return motor_cls(
        matriz_tiempos,
        tareas_validas,
        trabajadores_virtuales,
        max_overtime_por_vehiculo=presupuesto_overtime,
        modo_rescate=modo_rescate,
        ignorar_quien=ignorar_quien,
        parametros=parametros_opt,
    )


def _aplicar_asignacion_semanal_global(gestor: GestorDatos, asignaciones_globales: Dict[str, str]) -> None:
    """Aplica las asignaciones globales del planificador semanal al gestor."""
    for usuario in gestor.usuarios:
        trabajador = asignaciones_globales.get(usuario.usuario_id)
        if trabajador:
            usuario.trabajador_bloqueado = trabajador


def _descripcion_restriccion_trabajador(tarea) -> str:
    """Genera un texto descriptivo de la restricción de un trabajador para una tarea."""
    if tarea.trabajador_bloqueado:
        return f"bloqueado: {tarea.trabajador_bloqueado}"
    if tarea.trabajadores_fijos:
        return " | ".join(tarea.trabajadores_fijos)
    if tarea.trabajadores_preferidos:
        return f"preferidos: {' | '.join(tarea.trabajadores_preferidos)}"
    return "cualquiera"


def _acumular_stats_usuario(
    stats_usuarios: Dict[str, Any],
    visita: Dict[str, Any],
    usuarios_por_id: Dict[str, Any],
) -> None:
    """Acumula las estadísticas de visita por usuario."""
    usuario_id = visita["usuario_id"]
    trabajador_id = visita["trabajador"]

    if usuario_id not in stats_usuarios:
        usuario_ref = usuarios_por_id[usuario_id]
        stats_usuarios[usuario_id] = {
            "display_name": visita["usuario"],
            "minutos_total": 0,
            "visitas": 0,
            "trabajadores": set(),
            "desviacion_total": 0,
            "n_desviac": 0,
            "fuera_ventana": 0,
            "preferencia_incumplida": 0,
            "trabajadores_fijos": list(usuario_ref.trabajadores_fijos or []),
            "trabajadores_preferidos": list(usuario_ref.trabajadores_preferidos or []),
            "trabajador_bloqueado": usuario_ref.trabajador_bloqueado,
            "tipo_restriccion": usuario_ref.tipo_restriccion,
        }

    su = stats_usuarios[usuario_id]
    su["minutos_total"] += visita["duracion"]
    su["visitas"] += 1
    su["trabajadores"].add(trabajador_id)
    su["desviacion_total"] += abs(visita["desviacion"])
    su["n_desviac"] += 1
    if abs(visita["desviacion"]) > visita["flexibilidad"]:
        su["fuera_ventana"] += 1
    if visita.get("preferencia_incumplida"):
        su["preferencia_incumplida"] += 1


def _acumular_stats_trabajador(
    stats_trabajadores: Dict[str, Any],
    visita: Dict[str, Any],
    dia: str,
) -> None:
    """Acumula las estadísticas de visita por trabajador."""
    trabajador_id = visita["trabajador"]
    if trabajador_id not in stats_trabajadores:
        stats_trabajadores[trabajador_id] = {
            "nombre": trabajador_id,
            "minutos_visitas": 0,
            "minutos_desplazamiento": 0,
            "minutos_jornada": 0,
            "n_visitas": 0,
            "dias_trabajados": set(),
            "turnos_utilizados": set(),
        }
    st = stats_trabajadores[trabajador_id]
    st["minutos_visitas"] += visita["duracion"]
    st["n_visitas"] += 1
    st["dias_trabajados"].add(dia)


def _acumular_stats_jornada(
    stats_trabajadores: Dict[str, Any],
    trabajador_id: str,
    turnos: Any,
    dia: str,
) -> None:
    """Acumula los minutos de jornada utilizados por cada trabajador."""
    if trabajador_id not in stats_trabajadores:
        stats_trabajadores[trabajador_id] = {
            "nombre": trabajador_id,
            "minutos_visitas": 0,
            "minutos_desplazamiento": 0,
            "minutos_jornada": 0,
            "n_visitas": 0,
            "dias_trabajados": set(),
            "turnos_utilizados": set(),
        }
    st = stats_trabajadores[trabajador_id]
    for turno_virtual, inicio, fin in turnos:
        clave_turno_dia = (dia, turno_virtual)
        if clave_turno_dia not in st["turnos_utilizados"]:
            st["turnos_utilizados"].add(clave_turno_dia)
            st["minutos_jornada"] += fin - inicio


def _acumular_desplazamiento_trabajador(
    stats_trabajadores: Dict[str, Any],
    desplazamiento: Dict[str, Any],
) -> None:
    """Acumula los minutos de desplazamiento entre domicilios por trabajador."""
    trabajador_id = desplazamiento["trabajador"]
    if trabajador_id not in stats_trabajadores:
        stats_trabajadores[trabajador_id] = {
            "nombre": trabajador_id,
            "minutos_visitas": 0,
            "minutos_desplazamiento": 0,
            "minutos_jornada": 0,
            "n_visitas": 0,
            "dias_trabajados": set(),
            "turnos_utilizados": set(),
        }
    stats_trabajadores[trabajador_id]["minutos_desplazamiento"] += desplazamiento.get("minutos", 0)


def _calcular_metricas_comerciales(stats_trabajadores: Dict[str, Any]) -> Dict[str, Any]:
    """Calcula KPIs comerciales de eficiencia sobre trabajadores activos."""
    def porcentaje(parte: int | float, total: int | float) -> float:
        return round((parte / total) * 100, 1) if total else 0.0

    trabajadores_activos = [
        (trabajador_id, stats)
        for trabajador_id, stats in stats_trabajadores.items()
        if stats.get("minutos_jornada", 0) > 0
    ]

    detalle = []
    for trabajador_id, stats in sorted(
        trabajadores_activos,
        key=lambda item: str(item[1].get("nombre", item[0])),
    ):
        minutos_jornada = stats.get("minutos_jornada", 0)
        minutos_asistencia = stats.get("minutos_visitas", 0)
        minutos_desplazamiento = stats.get("minutos_desplazamiento", 0)
        minutos_ocupados = minutos_asistencia + minutos_desplazamiento
        minutos_no_ocupados = minutos_jornada - minutos_ocupados

        detalle.append({
            "trabajador": str(stats.get("nombre", trabajador_id)),
            "minutos_jornada": minutos_jornada,
            "minutos_asistencia": minutos_asistencia,
            "minutos_desplazamiento": minutos_desplazamiento,
            "minutos_no_ocupados": minutos_no_ocupados,
            "minutos_ocupados": minutos_ocupados,
            "porcentaje_asistencia": porcentaje(minutos_asistencia, minutos_jornada),
            "porcentaje_desplazamiento": porcentaje(minutos_desplazamiento, minutos_jornada),
            "porcentaje_no_ocupado": porcentaje(minutos_no_ocupados, minutos_jornada),
            "porcentaje_ocupacion": porcentaje(minutos_ocupados, minutos_jornada),
        })

    total_jornada = sum(item["minutos_jornada"] for item in detalle)
    total_asistencia = sum(item["minutos_asistencia"] for item in detalle)
    total_desplazamiento = sum(item["minutos_desplazamiento"] for item in detalle)
    total_ocupados = total_asistencia + total_desplazamiento
    total_no_ocupados = total_jornada - total_ocupados
    total_trabajadores = len(detalle)

    def media(campo: str) -> float:
        if not detalle:
            return 0.0
        return round(sum(item[campo] for item in detalle) / len(detalle), 1)

    return {
        "totales": {
            "trabajadores_activos": total_trabajadores,
            "minutos_jornada": total_jornada,
            "minutos_asistencia": total_asistencia,
            "minutos_desplazamiento": total_desplazamiento,
            "minutos_no_ocupados": total_no_ocupados,
            "minutos_ocupados": total_ocupados,
            "porcentaje_asistencia": porcentaje(total_asistencia, total_jornada),
            "porcentaje_desplazamiento": porcentaje(total_desplazamiento, total_jornada),
            "porcentaje_no_ocupado": porcentaje(total_no_ocupados, total_jornada),
            "porcentaje_ocupacion": porcentaje(total_ocupados, total_jornada),
        },
        "medias": {
            "minutos_desplazamiento_por_trabajador": (
                round(total_desplazamiento / total_trabajadores, 1)
                if total_trabajadores
                else 0.0
            ),
            "porcentaje_asistencia": media("porcentaje_asistencia"),
            "porcentaje_desplazamiento": media("porcentaje_desplazamiento"),
            "porcentaje_no_ocupado": media("porcentaje_no_ocupado"),
            "porcentaje_ocupacion": media("porcentaje_ocupacion"),
        },
        "detalle_trabajadores": detalle,
        "nota": "Desplazamientos calculados solo entre domicilios consecutivos; no incluye sede.",
    }


# ---------------------------------------------------------------------------
# Persistencia del resultado
# ---------------------------------------------------------------------------

def _persistir_planificacion(
    db: Session,
    proyecto_id: str,
    parametros: ParametrosOptimizacionRequest,
    calendario: Dict[str, Any],
    resumen: Dict[str, Any],
) -> Planificacion:
    """
    Guarda el resultado de la optimización en la tabla `planificaciones`.

    Normaliza también las dataclasses de visitas omitidas o sin coordenadas.
    Ante un fallo de persistencia revierte la transacción para dejar la sesión útil.
    """
    def limpiar_para_json(obj: Any) -> Any:
        if is_dataclass(obj) and not isinstance(obj, type):
            return {field.name: limpiar_para_json(getattr(obj, field.name)) for field in fields(obj)}
        if isinstance(obj, (set, frozenset)):
            return [limpiar_para_json(item) for item in sorted(obj, key=repr)]
        if isinstance(obj, dict):
            return {k: limpiar_para_json(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [limpiar_para_json(i) for i in obj]
        if isinstance(obj, (date, datetime)):
            return obj.isoformat()
        return obj

    planificacion = Planificacion(
        id=str(uuid.uuid4()),
        proyecto_id=proyecto_id,
        parametros=parametros.model_dump(),
        calendario=limpiar_para_json(calendario),
        resumen=limpiar_para_json(resumen),
    )
    try:
        db.add(planificacion)
        db.commit()
        db.refresh(planificacion)
    except SQLAlchemyError as error:
        db.rollback()
        raise RuntimeError("No se pudo guardar la planificación.") from error
    return planificacion

import json
import os
import sys
from datetime import date, datetime

from config import load_environment
from core.data_model import GestorDatos
from core.optimizer import OptimizadorRutas, ParametrosOptimizacion
from core.osrm_api import MotorOSRM
from core.weekly_assignment import (
    ParametrosAsignacionSemanal,
    PlanificadorAsignacionSemanal,
)
from utils.data_loader import cargar_trabajadores_desde_csv, cargar_usuarios_desde_csv
from utils.geocoder import Geocodificador
from utils.pdf_generator import crear_pdf_horarios


# --- CONFIGURACIÓN ---
SEDE_CENTRAL = "SEDE_DEMO"  # Entrada legada: sustituir por una sede de prueba autorizada.
RUTA_TRABAJADORES = os.path.join(os.path.dirname(__file__), "data", "trabajadores.csv")
RUTA_USUARIOS = os.path.join(os.path.dirname(__file__), "data", "usuarios.csv")
RUTA_ASIGNACIONES = os.path.join(os.path.dirname(__file__), "data", "asignaciones.json")
RUTA_PDF_SALIDA = "planificacion_semanal.pdf"
DIAS_SEMANA = ["lunes", "martes", "miercoles", "jueves", "viernes"]

# Parámetros personalizables desde fuera.
BALANCEAR_CARGA_SEMANAL = True
TIEMPO_ESPERA_MAX_MINUTOS = 120
TIEMPO_EXTRA_SEMANAL_MAX_MINUTOS = 30
CONTINUIDAD_ACTIVA = False
MODO_RUTA = "walking"  # Valores válidos: "walking" | "driving"

PARAMETROS_OPTIMIZACION = ParametrosOptimizacion(
    espera_maxima_minutos=TIEMPO_ESPERA_MAX_MINUTOS,
    enforzar_continuidad=CONTINUIDAD_ACTIVA,
)
PARAMETROS_ASIGNACION_SEMANAL = ParametrosAsignacionSemanal(
    activar_balanceo=BALANCEAR_CARGA_SEMANAL,
    modo_ruta=MODO_RUTA,
)


def cargar_preferencias_persistidas(ruta_json: str) -> dict[str, str]:
    if not os.path.exists(ruta_json):
        return {}

    with open(ruta_json, encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, dict) and "preferencias" in data:
        preferencias = data.get("preferencias", {})
        return {str(k): str(v) for k, v in preferencias.items()}

    if isinstance(data, dict):
        return {str(k): str(v) for k, v in data.items()}

    return {}


def guardar_preferencias_persistidas(ruta_json: str, preferencias: dict[str, str]) -> None:
    payload = {
        "version": 4,
        "preferencias": dict(sorted(preferencias.items())),
    }
    with open(ruta_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def _merge_unique(primary: list[str] | None, secondary: list[str] | None) -> list[str] | None:
    merged = []
    for item in (primary or []) + (secondary or []):
        item = str(item).strip()
        if item and item not in merged:
            merged.append(item)
    return merged or None


def descripcion_restriccion_trabajador(tarea) -> str:
    if tarea.trabajador_bloqueado:
        return f"bloqueado: {tarea.trabajador_bloqueado}"
    if tarea.trabajadores_fijos:
        return " | ".join(tarea.trabajadores_fijos)
    if tarea.trabajadores_preferidos:
        return f"preferidos: {' | '.join(tarea.trabajadores_preferidos)}"
    return "cualquiera"


def consolidar_preferencias_para_persistir(
    preferencias_previas: dict[str, str],
    gestor: GestorDatos,
    stats_usuarios: dict,
    visitas_planificadas_por_usuario: dict[str, int],
) -> tuple[dict[str, str], int]:
    preferencias_resultado = dict(preferencias_previas)
    cambios = 0

    for usuario in gestor.usuarios:
        usuario_id = usuario.usuario_id

        if usuario.trabajadores_fijos:
            preferencias_resultado.pop(usuario_id, None)
            continue

        stats = stats_usuarios.get(usuario_id)
        if not stats:
            continue

        visitas_planificadas = visitas_planificadas_por_usuario.get(usuario_id, 0)
        if stats.get("visitas", 0) < visitas_planificadas:
            continue

        trabajadores = sorted(str(t) for t in stats.get("trabajadores", []))
        if len(trabajadores) != 1:
            continue

        trabajador_estable = trabajadores[0]
        if preferencias_resultado.get(usuario_id) != trabajador_estable:
            cambios += 1
        preferencias_resultado[usuario_id] = trabajador_estable

    return preferencias_resultado, cambios


def _preparar_preferencias_iniciales(gestor: GestorDatos, preferencias_persistidas: dict[str, str]) -> int:
    preferencias_cargadas = 0

    for usuario in gestor.usuarios:
        if usuario.trabajadores_fijos:
            usuario.trabajador_bloqueado = usuario.trabajador_bloqueado or (
                usuario.trabajadores_fijos[0] if len(usuario.trabajadores_fijos) == 1 else None
            )
            continue

        preferencia_persistida = preferencias_persistidas.get(usuario.usuario_id)
        if preferencia_persistida is None:
            preferencia_persistida = preferencias_persistidas.get(usuario.nombre)

        if usuario.trabajadores_preferidos:
            if preferencia_persistida and preferencia_persistida in usuario.trabajadores_preferidos:
                preferencias_cargadas += 1
            continue

        if preferencia_persistida:
            usuario.trabajadores_preferidos = _merge_unique(
                [preferencia_persistida],
                usuario.trabajadores_preferidos,
            )
            preferencias_cargadas += 1

    return preferencias_cargadas


def _aplicar_asignacion_semanal_global(gestor: GestorDatos, asignaciones_globales: dict[str, str]) -> None:
    for usuario in gestor.usuarios:
        trabajador = asignaciones_globales.get(usuario.usuario_id)
        if trabajador:
            usuario.trabajador_bloqueado = trabajador


def main():
    load_environment()
    t0 = datetime.now()
    W = 70

    print("\n" + "=" * W)
    print("  OPTIMIS — Planificador Semanal de Asistencia Domiciliaria")
    print("=" * W)

    sys.stdout.write("  Cargando datos CSV...")
    sys.stdout.flush()
    gestor = GestorDatos()
    cargar_trabajadores_desde_csv(gestor, RUTA_TRABAJADORES)
    cargar_usuarios_desde_csv(gestor, RUTA_USUARIOS)
    sys.stdout.write(
        f" {len(gestor.trabajadores_reales)} trabajadores, {len(gestor.usuarios)} usuarios\n"
    )

    print("  [CONFIG] Balanceo semanal:", "Sí" if BALANCEAR_CARGA_SEMANAL else "No")
    print("  [CONFIG] Tiempo máximo de espera:", f"{TIEMPO_ESPERA_MAX_MINUTOS} min")
    print("  [CONFIG] Tiempo extra semanal máximo:", f"{TIEMPO_EXTRA_SEMANAL_MAX_MINUTOS} min")
    print("  [CONFIG] Continuidad activa:", "Sí" if CONTINUIDAD_ACTIVA else "No")
    print("  [CONFIG] Modo de ruta:", "A pie" if MODO_RUTA == "walking" else "En coche")

    preferencias_persistidas = cargar_preferencias_persistidas(RUTA_ASIGNACIONES)
    preferencias_cargadas = _preparar_preferencias_iniciales(gestor, preferencias_persistidas)
    if preferencias_cargadas:
        print(f"  Preferencias históricas cargadas: {preferencias_cargadas} usuarios")

    geo = Geocodificador()
    osrm = MotorOSRM(modo_ruta=MODO_RUTA)

    direcciones_semana = [SEDE_CENTRAL] + sorted({u.direccion for u in gestor.usuarios})
    print("\n  [FASE GLOBAL] Geocodificando direcciones semanales...")
    dict_coord_global, geo_fallos_global = geo.obtener_coordenadas(direcciones_semana)
    if SEDE_CENTRAL not in dict_coord_global:
        raise RuntimeError("No se pudo geocodificar la sede central.")

    asignaciones_globales = {}
    resumen_asignacion = {
        "usuarios_asignados": 0,
        "trabajadores_activos": 0,
        "overtime_aproximado_total": 0,
        "advertencias": [],
        "balanceo_activado": BALANCEAR_CARGA_SEMANAL,
    }

    if CONTINUIDAD_ACTIVA:
        modo_balanceo = "ACTIVADO" if PARAMETROS_ASIGNACION_SEMANAL.activar_balanceo else "DESACTIVADO"
        print(f"  [FASE GLOBAL] Modo de balanceo: {modo_balanceo}")
        print("  [FASE GLOBAL] Resolviendo asignación semanal usuario -> trabajador...")
        asignador = PlanificadorAsignacionSemanal(
            usuarios=gestor.usuarios,
            trabajadores_reales=gestor.trabajadores_reales,
            coordenadas_por_direccion=dict_coord_global,
            parametros=PARAMETROS_ASIGNACION_SEMANAL,
        )
        asignaciones_globales, resumen_asignacion = asignador.resolver()
        _aplicar_asignacion_semanal_global(gestor, asignaciones_globales)

        print(
            f"  [FASE GLOBAL] Usuarios asignados: {resumen_asignacion['usuarios_asignados']} | "
            f"Trabajadores activos previstos: {resumen_asignacion['trabajadores_activos']}"
        )
        print(
            f"  [FASE GLOBAL] Balanceo aplicado al objetivo: "
            f"{'Sí' if resumen_asignacion.get('balanceo_activado') else 'No'}"
        )
        overtime_global_aprox = resumen_asignacion.get("overtime_aproximado_total", 0)
        print(f"  [FASE GLOBAL] Overtime aproximado de asignación: {overtime_global_aprox} min")
        if resumen_asignacion.get("advertencias"):
            print(f"  [FASE GLOBAL] Advertencias: {len(resumen_asignacion['advertencias'])}")
    else:
        print("  [FASE GLOBAL] Continuidad desactivada: se omite la asignación semanal global usuario -> trabajador.")

    calendario_unificado = {
        t.nombre: {dia: [] for dia in DIAS_SEMANA}
        for t in gestor.trabajadores_reales
    }

    resumen = {}
    tareas_arrastradas = []
    horas_extra_semana = {}
    overtime_semana = {}
    arrastres_semana = []

    stats_usuarios = {}
    stats_trabajadores = {}
    usuarios_por_id = {u.usuario_id: u for u in gestor.usuarios}

    print()
    for dia in DIAS_SEMANA:
        tareas_dia = gestor.obtener_tareas_del_dia(dia)

        if tareas_arrastradas:
            usuarios_con_visita_natural = {t.usuario_id for t in tareas_dia}
            nuevas_arrastradas = []
            postergadas = []
            for tarea in tareas_arrastradas:
                if tarea.usuario_id in usuarios_con_visita_natural:
                    postergadas.append(tarea)
                else:
                    nuevas_arrastradas.append(tarea)

            if nuevas_arrastradas:
                print(
                    f"  [!] Inyectando {len(nuevas_arrastradas)} arrastradas a {dia.capitalize()} "
                    f"({len(postergadas)} aplazadas por tener ya visita natural hoy)."
                )
                tareas_dia.extend(nuevas_arrastradas)

            tareas_arrastradas = postergadas

        if not tareas_dia:
            continue

        print(f"  [{dia.upper()}]")

        tareas_validas = []
        coordenadas_validas = [dict_coord_global[SEDE_CENTRAL]]
        tareas_sin_coord = []

        for tarea in tareas_dia:
            if tarea.direccion in dict_coord_global:
                tareas_validas.append(tarea)
                coordenadas_validas.append(dict_coord_global[tarea.direccion])
            else:
                tareas_sin_coord.append(tarea)

        if not tareas_validas:
            print("  Sin tareas geocodificadas. Día omitido.\n")
            continue

        sys.stdout.write("  ")
        sys.stdout.flush()
        matriz_tiempos = osrm.calcular_matriz_tiempos(coordenadas_validas)

        presupuesto_overtime = {
            t.id_real: max(0, TIEMPO_EXTRA_SEMANAL_MAX_MINUTOS - overtime_semana.get(t.id_real, 0))
            for t in gestor.trabajadores_virtuales
        }

        optimizador = OptimizadorRutas(
            matriz_tiempos,
            tareas_validas,
            gestor.trabajadores_virtuales,
            max_overtime_por_vehiculo=presupuesto_overtime,
            parametros=PARAMETROS_OPTIMIZACION,
        )
        rutas_del_dia = optimizador.resolver()

        omitidas_tras_fase_1 = list(getattr(optimizador, "omitidas_dia", []))
        rescatadas_dia = 0

        if omitidas_tras_fase_1:
            print(f"  [!] Fase 2: Quedan visitas sin asignar en {dia.capitalize()}. Reintentando en MODO RESCATE...")
            optimizador = OptimizadorRutas(
                matriz_tiempos,
                tareas_validas,
                gestor.trabajadores_virtuales,
                max_overtime_por_vehiculo=presupuesto_overtime,
                modo_rescate=True,
                parametros=PARAMETROS_OPTIMIZACION,
            )
            rutas_del_dia = optimizador.resolver()
            omitidas_tras_fase_2 = len(getattr(optimizador, "omitidas_dia", []))
            rescatadas_dia += max(0, len(omitidas_tras_fase_1) - omitidas_tras_fase_2)

        if dia == "viernes" and getattr(optimizador, "omitidas_dia", []):
            if CONTINUIDAD_ACTIVA:
                print(
                    "  [!] Fase 3 (CRÍTICA): Quedan visitas sin asignar el viernes. "
                    "IGNORANDO SOLO RESTRICCIONES HARD DEL CSV; LA ASIGNACIÓN GLOBAL DE LA SEMANA SE MANTIENE..."
                )
            else:
                print(
                    "  [!] Fase 3 (CRÍTICA): Quedan visitas sin asignar el viernes. "
                    "IGNORANDO SOLO RESTRICCIONES HARD DEL CSV."
                )
            omitidas_antes_fase_3 = len(getattr(optimizador, "omitidas_dia", []))
            optimizador = OptimizadorRutas(
                matriz_tiempos,
                tareas_validas,
                gestor.trabajadores_virtuales,
                max_overtime_por_vehiculo=presupuesto_overtime,
                modo_rescate=True,
                ignorar_quien=True,
                parametros=PARAMETROS_OPTIMIZACION,
            )
            rutas_del_dia = optimizador.resolver()
            omitidas_despues_fase_3 = len(getattr(optimizador, "omitidas_dia", []))
            rescatadas_dia += max(0, omitidas_antes_fase_3 - omitidas_despues_fase_3)

        detalle_asignaciones = getattr(optimizador, "asignaciones_dia_detalle", {})
        if CONTINUIDAD_ACTIVA:
            for usuario_id, trabajadores_dia in detalle_asignaciones.items():
                if len(trabajadores_dia) > 1:
                    raise RuntimeError(
                        "Se detectó una asignación que incumple la continuidad del usuario."
                    )

                trabajador_global = asignaciones_globales.get(usuario_id)
                if trabajador_global and trabajador_global not in trabajadores_dia:
                    raise RuntimeError(
                        "Se detectó una asignación incompatible con la planificación semanal de continuidad."
                    )

        for id_virtual, ruta in rutas_del_dia.items():
            id_real = next(t.id_real for t in gestor.trabajadores_virtuales if t.id_virtual == id_virtual)
            if "Día Libre" not in ruta:
                calendario_unificado[id_real][dia].append(ruta)

        for visita in getattr(optimizador, "visitas_realizadas_dia", []):
            usuario_id = visita["usuario_id"]
            nombre_usuario = visita["usuario"]
            trabajador_id = visita["trabajador"]

            if usuario_id not in stats_usuarios:
                usuario_ref = usuarios_por_id[usuario_id]
                stats_usuarios[usuario_id] = {
                    "display_name": nombre_usuario,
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

            if trabajador_id not in stats_trabajadores:
                stats_trabajadores[trabajador_id] = {
                    "nombre": trabajador_id,
                    "minutos_visitas": 0,
                    "minutos_jornada": 0,
                    "n_visitas": 0,
                    "dias_trabajados": set(),
                    "turnos_utilizados": set(),
                }

            st = stats_trabajadores[trabajador_id]
            st["minutos_visitas"] += visita["duracion"]
            st["n_visitas"] += 1
            st["dias_trabajados"].add(dia)

        for trabajador_id, turnos in getattr(optimizador, "turnos_utilizados_dia", {}).items():
            if trabajador_id not in stats_trabajadores:
                stats_trabajadores[trabajador_id] = {
                    "nombre": trabajador_id,
                    "minutos_visitas": 0,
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

        for trab_id, minutos in getattr(optimizador, "horas_extra_dia", {}).items():
            horas_extra_semana.setdefault(trab_id, {})[dia] = minutos
            overtime_semana[trab_id] = overtime_semana.get(trab_id, 0) + minutos

        omitidas_optimizer = getattr(optimizador, "omitidas_dia", [])
        for tarea in omitidas_optimizer:
            if not tarea.dia_original:
                tarea.dia_original = dia
            if not hasattr(tarea, "_registrado_en_arrastres"):
                tarea._registrado_en_arrastres = True
                arrastres_semana.append(
                    (
                        tarea.nombre_usuario,
                        tarea.dia_original,
                        descripcion_restriccion_trabajador(tarea),
                    )
                )
        tareas_arrastradas.extend(omitidas_optimizer)

        resumen[dia] = {
            "total": len(tareas_dia),
            "asignadas": len(tareas_dia) - len(tareas_sin_coord) - len(omitidas_optimizer),
            "sin_coord": tareas_sin_coord,
            "omitidas": omitidas_optimizer,
            "geo_fallos": geo_fallos_global,
            "rescatadas": rescatadas_dia,
        }

    rescate_info = [
        (t.nombre_usuario, t.dia_original or "?", descripcion_restriccion_trabajador(t))
        for t in tareas_arrastradas
    ]
    if tareas_arrastradas:
        print(f"\n  [FINAL] Visitas irrecuperables: {len(tareas_arrastradas)}")
    else:
        print("\n  [FINAL] Todas las visitas asignadas con éxito.")

    calendario_final_pdf = {}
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

    preferencias_guardadas, n_pref_actualizadas = consolidar_preferencias_para_persistir(
        preferencias_previas=preferencias_persistidas,
        gestor=gestor,
        stats_usuarios=stats_usuarios,
        visitas_planificadas_por_usuario=visitas_planificadas_por_usuario,
    )
    guardar_preferencias_persistidas(RUTA_ASIGNACIONES, preferencias_guardadas)

    sin_coord_usuario = [
        (u.nombre, u.direccion)
        for u in gestor.usuarios
        if u.direccion in set(geo_fallos_global)
    ]

    datos_resumen_pdf = {
        "fecha": date.today().strftime("%d/%m/%Y"),
        "total_usuarios": len(gestor.usuarios),
        "total_trabajadores": len(gestor.trabajadores_reales),
        "resumen_dias": resumen,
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
    }

    sys.stdout.write("\n  Generando PDF...")
    sys.stdout.flush()
    crear_pdf_horarios(
        calendario_final_pdf,
        ruta_salida=RUTA_PDF_SALIDA,
        datos_resumen=datos_resumen_pdf,
    )
    sys.stdout.write(f" guardado como '{RUTA_PDF_SALIDA}'\n")

    duracion = (datetime.now() - t0).seconds
    print("\n" + "=" * W)
    print("  RESUMEN DE ASIGNACIONES (Fase Global + Ruteo Diario)")
    print("=" * W)

    for dia in DIAS_SEMANA:
        if dia not in resumen:
            continue
        r = resumen[dia]
        n_prob = len(r["sin_coord"]) + len(r["omitidas"])
        marca = "OK" if n_prob == 0 else f"{len(r['omitidas'])} arrastradas a mañana"
        print(f"  {dia.capitalize():<12} Procesadas: {r['total']:>3} | Asignadas: {r['asignadas']:>3} | {marca}")

    print("\n  [BALANCE FINAL]")
    if rescate_info:
        print(f"  URGENTE: {len(rescate_info)} visitas NO pudieron asignarse ni en el rescate.")
        print("  -> Revisar manualmente: posible imposibilidad estructural (horario/trabajador incompatibles).")
    elif tareas_arrastradas:
        print(f"  URGENTE: {len(tareas_arrastradas)} visitas quedaron huérfanas al terminar la semana.")
    else:
        print("  ÉXITO: Todas las visitas semanales han sido asignadas (incluyendo rescates si los hubo).")

    if sin_coord_usuario:
        print(f"\n  [ERRORES DE DIRECCIÓN] {len(sin_coord_usuario)} direcciones requieren corregir el CSV.")

    print(f"\n  Preferencias consolidadas guardadas: {len(preferencias_guardadas)} usuarios")
    print(f"  Preferencias nuevas/actualizadas esta semana: {n_pref_actualizadas}")
    print(f"  Tiempo total de ejecución: {duracion}s")
    print("=" * W + "\n")


if __name__ == "__main__":
    main()

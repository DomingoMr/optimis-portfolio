"""
Módulo encargado de leer los archivos CSV de datos y cargarlos en el GestorDatos.

Formato de trabajadores.csv:
    nombre, turno_1_inicio, turno_1_fin, turno_2_inicio, turno_2_fin
    - turno_2_inicio y turno_2_fin son opcionales (para jornadas partidas).

Formato de usuarios.csv:
    nombre, direccion, dia, duracion, hora, flexibilidad, trabajador_asignado, restriccion
    - Una fila por visita.
    - 'trabajador_asignado' puede contener uno o varios trabajadores separados por '|'.
    - 'restriccion' puede ser: hard, medium, none.
"""

import csv
import os
from collections import OrderedDict

from core.data_model import TIPOS_RESTRICCION_VALIDOS

DIAS_VALIDOS = {"lunes", "martes", "miercoles", "jueves", "viernes", "sábado", "sabado", "domingo"}


def _campo_requerido(fila: dict, campo: str, num_fila: int, errores: list[str]) -> str:
    valor = (fila.get(campo) or "").strip()
    if not valor:
        errores.append(f"Fila {num_fila}: el campo '{campo}' es obligatorio.")
    return valor


def _validar_hora(hora: str, num_fila: int, campo: str, errores: list[str]) -> None:
    try:
        hh, mm = map(int, hora.split(":"))
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError
    except Exception:
        errores.append(f"Fila {num_fila}: '{campo}' debe tener formato HH:MM válido. Valor recibido: '{hora}'.")


def _normalizar_lista_trabajadores(asignado_raw: str) -> list[str]:
    return [t.strip() for t in asignado_raw.split('|') if t.strip()]


def cargar_trabajadores_desde_csv(gestor, ruta_csv: str):
    if not os.path.exists(ruta_csv):
        raise FileNotFoundError(f"No se encontró el archivo de trabajadores: {ruta_csv}")

    errores: list[str] = []
    trabajadores_cargados = []

    with open(ruta_csv, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for num_fila, fila in enumerate(reader, start=2):
            nombre = _campo_requerido(fila, 'nombre', num_fila, errores)
            inicio_1 = _campo_requerido(fila, 'turno_1_inicio', num_fila, errores)
            fin_1 = _campo_requerido(fila, 'turno_1_fin', num_fila, errores)
            if not nombre or not inicio_1 or not fin_1:
                continue

            _validar_hora(inicio_1, num_fila, 'turno_1_inicio', errores)
            _validar_hora(fin_1, num_fila, 'turno_1_fin', errores)

            turnos = [(inicio_1, fin_1)]

            inicio_2 = (fila.get('turno_2_inicio') or '').strip()
            fin_2 = (fila.get('turno_2_fin') or '').strip()
            if inicio_2 or fin_2:
                if not inicio_2 or not fin_2:
                    errores.append(
                        f"Fila {num_fila}: si existe un segundo turno, 'turno_2_inicio' y 'turno_2_fin' deben venir ambos informados."
                    )
                else:
                    _validar_hora(inicio_2, num_fila, 'turno_2_inicio', errores)
                    _validar_hora(fin_2, num_fila, 'turno_2_fin', errores)
                    turnos.append((inicio_2, fin_2))

            trabajadores_cargados.append((nombre, turnos))

    if errores:
        raise ValueError("Errores al cargar trabajadores.csv:\n- " + "\n- ".join(errores))

    for nombre, turnos in trabajadores_cargados:
        gestor.cargar_trabajador(nombre, turnos)


def cargar_usuarios_desde_csv(gestor, ruta_csv: str):
    if not os.path.exists(ruta_csv):
        raise FileNotFoundError(f"No se encontró el archivo de usuarios: {ruta_csv}")

    planes = OrderedDict()
    errores: list[str] = []

    with open(ruta_csv, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for num_fila, fila in enumerate(reader, start=2):
            nombre = _campo_requerido(fila, 'nombre', num_fila, errores)
            direccion = _campo_requerido(fila, 'direccion', num_fila, errores)
            dia = _campo_requerido(fila, 'dia', num_fila, errores).lower()
            duracion_raw = _campo_requerido(fila, 'duracion', num_fila, errores)
            hora = _campo_requerido(fila, 'hora', num_fila, errores)
            if not nombre or not direccion or not dia or not duracion_raw or not hora:
                continue

            if dia not in DIAS_VALIDOS:
                errores.append(f"Fila {num_fila}: 'dia' no válido: '{dia}'.")

            _validar_hora(hora, num_fila, 'hora', errores)

            try:
                duracion = int(duracion_raw)
                if duracion <= 0:
                    raise ValueError
            except ValueError:
                errores.append(f"Fila {num_fila}: 'duracion' debe ser un entero positivo. Valor recibido: '{duracion_raw}'.")
                continue

            flex_raw = (fila.get('flexibilidad') or '').strip()
            if not flex_raw:
                flexibilidad = 30
            else:
                try:
                    flexibilidad = int(flex_raw)
                    if flexibilidad < 0:
                        raise ValueError
                except ValueError:
                    errores.append(f"Fila {num_fila}: 'flexibilidad' debe ser un entero >= 0. Valor recibido: '{flex_raw}'.")
                    continue

            asignado_raw = (fila.get('trabajador_asignado') or '').strip()
            trabajadores_csv = _normalizar_lista_trabajadores(asignado_raw)

            restriccion = (fila.get('restriccion') or 'none').strip().lower() or 'none'
            if restriccion not in TIPOS_RESTRICCION_VALIDOS:
                errores.append(
                    f"Fila {num_fila}: 'restriccion' debe ser one of {sorted(TIPOS_RESTRICCION_VALIDOS)}. Valor recibido: '{restriccion}'."
                )
                continue

            if restriccion == 'hard' and not trabajadores_csv:
                errores.append(
                    f"Fila {num_fila}: si 'restriccion' es 'hard', 'trabajador_asignado' no puede estar vacío."
                )
                continue

            trabajadores_fijos = trabajadores_csv if restriccion == 'hard' else None
            trabajadores_preferidos = trabajadores_csv if restriccion == 'medium' and trabajadores_csv else None

            clave = (nombre, direccion)
            if clave not in planes:
                planes[clave] = {
                    'nombre': nombre,
                    'direccion': direccion,
                    'trabajadores_fijos': trabajadores_fijos,
                    'trabajadores_preferidos': trabajadores_preferidos,
                    'restriccion': restriccion,
                    'visitas': [],
                }
            else:
                existentes = planes[clave]
                if existentes['trabajadores_fijos'] != trabajadores_fijos:
                    errores.append(
                        f"Fila {num_fila}: trabajador_asignado inconsistente para el usuario '{nombre}' en '{direccion}'."
                    )
                if existentes['trabajadores_preferidos'] != trabajadores_preferidos:
                    errores.append(
                        f"Fila {num_fila}: trabajador_asignado/restriccion inconsistente para el usuario '{nombre}' en '{direccion}'."
                    )
                if existentes['restriccion'] != restriccion:
                    errores.append(
                        f"Fila {num_fila}: restriccion inconsistente para el usuario '{nombre}' en '{direccion}'."
                    )

            planes[clave]['visitas'].append({
                'dia': dia,
                'duracion': duracion,
                'hora': hora,
                'flexibilidad': flexibilidad,
            })

    if errores:
        raise ValueError("Errores al cargar usuarios.csv:\n- " + "\n- ".join(errores))

    for (_, _), datos in planes.items():
        if not datos['visitas']:
            raise ValueError(
                f"El usuario '{datos['nombre']}' en '{datos['direccion']}' no tiene visitas válidas en el CSV."
            )

        gestor.cargar_usuario_semanal(
            nombre=datos['nombre'],
            direccion=datos['direccion'],
            plan_visitas=datos['visitas'],
            trabajadores_fijos=datos['trabajadores_fijos'],
            trabajadores_preferidos=datos['trabajadores_preferidos'],
            restriccion=datos['restriccion'],
        )

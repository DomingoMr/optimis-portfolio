import math
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, List

from core.optimizer import ParametrosOptimizacion


@dataclass
class _EstadoTrabajador:
    trabajador: Any
    hora_actual: int
    nodo_actual: int = 0
    visitas: list[dict[str, Any]] = field(default_factory=list)
    minutos_extra: int = 0


class SimuladorCoordinador:
    """
    Planificador determinista no optimo.

    Simula una asignacion manual: procesa visitas por hora, prueba trabajadores
    en orden estable y acepta el primer encaje razonable sin buscar la mejor ruta.

    Los turnos virtuales de una misma persona comparten agenda y presupuesto de
    horas extra. El rescate no elimina ventanas hard, trabajadores fijos ni
    continuidad. ``ignorar_quien`` solo puede omitir prioridades blandas.
    La espera maxima limita huecos entre visitas del mismo turno, no el inicio
    de una ruta ni las pausas entre turnos distintos.
    """

    def __init__(
        self,
        matriz_tiempos: List[List[int]],
        tareas: List,
        trabajadores: List,
        modo_rescate: bool = False,
        max_overtime_por_vehiculo: dict | None = None,
        ignorar_quien: bool = False,
        parametros: ParametrosOptimizacion | None = None,
    ):
        self.matriz_tiempos = matriz_tiempos
        self.tareas = tareas
        self.trabajadores = trabajadores
        self.modo_rescate = modo_rescate
        self.max_overtime_por_vehiculo = {
            str(trabajador): minutos
            for trabajador, minutos in (max_overtime_por_vehiculo or {}).items()
        }
        self.ignorar_quien = ignorar_quien
        self.parametros = parametros or ParametrosOptimizacion()
        self.deposito = 0

        self.asignaciones_dia = {}
        self.asignaciones_dia_detalle = defaultdict(set)
        self.omitidas_dia = []
        self.horas_extra_dia = {}
        self.visitas_realizadas_dia = []
        self.turnos_utilizados_dia = {}
        self.desplazamientos_dia = []
        self._ultima_visita_por_trabajador = {}

    def resolver(self):
        sys.stdout.write(f"  Simulando coordinador ({len(self.tareas)} visitas)...")
        sys.stdout.flush()

        self.asignaciones_dia = {}
        self.asignaciones_dia_detalle = defaultdict(set)
        self.omitidas_dia = []
        self.horas_extra_dia = {}
        self.visitas_realizadas_dia = []
        self.turnos_utilizados_dia = {}
        self.desplazamientos_dia = []
        self._ultima_visita_por_trabajador = {}

        estados = [
            _EstadoTrabajador(
                trabajador=trabajador,
                hora_actual=trabajador.turno.inicio_minutos,
            )
            for trabajador in self.trabajadores
        ]

        for nodo_tarea, tarea in sorted(
            enumerate(self.tareas, start=1),
            key=lambda item: (item[1].hora_deseada_minutos, item[1].nombre_usuario, item[1].visita_id),
        ):
            asignacion = self._buscar_asignacion(tarea, nodo_tarea, estados, permitir_tarde=False)
            if asignacion is None:
                asignacion = self._buscar_asignacion(tarea, nodo_tarea, estados, permitir_tarde=True)

            if asignacion is None:
                self.omitidas_dia.append(tarea)
                continue

            estado, minuto_inicio, desplazamiento_min = asignacion
            self._registrar_asignacion(estado, tarea, nodo_tarea, minuto_inicio, desplazamiento_min)

        rutas = self._construir_rutas_texto(estados)
        for usuario_id, trabajadores in self.asignaciones_dia_detalle.items():
            if len(trabajadores) == 1:
                self.asignaciones_dia[usuario_id] = next(iter(trabajadores))

        sys.stdout.write(" OK\n")
        sys.stdout.flush()
        return rutas

    def _buscar_asignacion(self, tarea, nodo_tarea, estados, permitir_tarde: bool):
        for vehiculo_id in self._vehiculos_candidatos(tarea):
            estado = estados[vehiculo_id]
            encaje = self._calcular_encaje(estado, tarea, nodo_tarea, permitir_tarde)
            if encaje is not None:
                return estado, encaje["inicio"], encaje["desplazamiento"]
        return None

    def _vehiculos_candidatos(self, tarea) -> list[int]:
        # A fixed list and active continuity are simultaneous requirements, not
        # alternatives in priority order. An empty intersection omits the visit.
        permitidos = None
        if tarea.trabajadores_fijos:
            permitidos = {str(trabajador) for trabajador in tarea.trabajadores_fijos}
        if self.parametros.enforzar_continuidad:
            restricciones = [
                tarea.trabajador_bloqueado,
                self.asignaciones_dia.get(tarea.usuario_id),
            ]
            for trabajador in restricciones:
                if trabajador is not None:
                    exigido = {str(trabajador)}
                    permitidos = exigido if permitidos is None else permitidos & exigido

        candidatos: list[int] = []
        if tarea.trabajadores_preferidos and not self.ignorar_quien:
            candidatos.extend(self._vehiculos_por_ids_reales(tarea.trabajadores_preferidos))

        candidatos.extend(range(len(self.trabajadores)))
        return [
            indice for indice in self._dedupe(candidatos)
            if permitidos is None or str(self.trabajadores[indice].id_real) in permitidos
        ]

    def _vehiculos_por_ids_reales(self, ids_reales) -> list[int]:
        ids_set = {str(x) for x in ids_reales}
        return [
            idx
            for idx, trabajador in enumerate(self.trabajadores)
            if str(trabajador.id_real) in ids_set
        ]

    @staticmethod
    def _dedupe(valores: list[int]) -> list[int]:
        vistos = set()
        resultado = []
        for valor in valores:
            if valor not in vistos:
                vistos.add(valor)
                resultado.append(valor)
        return resultado

    def _calcular_encaje(self, estado: _EstadoTrabajador, tarea, nodo_tarea: int, permitir_tarde: bool):
        trabajador_real = str(estado.trabajador.id_real)
        anterior = self._ultima_visita_por_trabajador.get(trabajador_real)
        nodo_origen = anterior["nodo"] if anterior else self.deposito
        desplazamiento_min = self._minutos_desplazamiento(nodo_origen, nodo_tarea)
        # A split shift does not teleport the person or erase an earlier visit.
        # The break may absorb travel: require its physical end + travel, and
        # independently require the selected virtual shift's availability.
        llegada_real = anterior["fin"] + desplazamiento_min if anterior else estado.hora_actual
        llegada = max(estado.hora_actual, llegada_real)
        inicio_ventana = max(0, tarea.hora_deseada_minutos - tarea.flexibilidad_minutos)
        fin_ventana = min(1440, tarea.hora_deseada_minutos + tarea.flexibilidad_minutos)
        inicio = max(llegada, tarea.hora_deseada_minutos, inicio_ventana)

        if inicio > fin_ventana:
            if tarea.tipo_restriccion == "hard":
                return None
            if not self.modo_rescate and not permitir_tarde:
                return None

        if anterior and anterior["trabajador_virtual"] == estado.trabajador.id_virtual:
            espera = max(0, inicio - llegada)
            if espera > self.parametros.espera_maxima_minutos:
                return None

        fin = inicio + tarea.duracion_minutos
        if fin > self.parametros.limite_jornada_minutos:
            return None
        limite_extra = self._limite_extra(estado.trabajador)
        extra_turno = max(0, fin - estado.trabajador.turno.fin_minutos)
        delta_extra = max(0, extra_turno - estado.minutos_extra)
        if self.horas_extra_dia.get(trabajador_real, 0) + delta_extra > limite_extra:
            return None

        return {"inicio": inicio, "desplazamiento": desplazamiento_min}

    def _limite_extra(self, trabajador) -> int:
        return max(0, self.max_overtime_por_vehiculo.get(str(trabajador.id_real), 30))

    def _minutos_desplazamiento(self, nodo_origen: int, nodo_destino: int) -> int:
        if nodo_origen == self.deposito or nodo_destino == self.deposito:
            return 0
        return math.ceil(self.matriz_tiempos[nodo_origen][nodo_destino] / 60)

    def _registrar_asignacion(
        self,
        estado: _EstadoTrabajador,
        tarea,
        nodo_tarea: int,
        minuto_inicio: int,
        desplazamiento_min: int,
    ) -> None:
        trabajador = estado.trabajador
        trabajador_real = str(trabajador.id_real)
        minuto_fin = minuto_inicio + tarea.duracion_minutos

        anterior = self._ultima_visita_por_trabajador.get(trabajador_real)
        if anterior and desplazamiento_min > 0:
            visita_anterior = anterior["tarea"]
            desplazamiento = {
                "trabajador": trabajador_real,
                "trabajador_virtual": trabajador.id_virtual,
                "visita_origen_id": visita_anterior.visita_id,
                "usuario_origen": visita_anterior.nombre_usuario,
                "visita_destino_id": tarea.visita_id,
                "usuario_destino": tarea.nombre_usuario,
                "minutos": desplazamiento_min,
            }
            if anterior["trabajador_virtual"] != trabajador.id_virtual:
                desplazamiento["entre_turnos"] = True
            self.desplazamientos_dia.append(desplazamiento)

        visita_actual = {
            "tarea": tarea,
            "nodo": nodo_tarea,
            "inicio": minuto_inicio,
            "fin": minuto_fin,
            "trabajador_virtual": trabajador.id_virtual,
        }
        estado.visitas.append(visita_actual)
        self._ultima_visita_por_trabajador[trabajador_real] = visita_actual
        estado.hora_actual = minuto_fin
        estado.nodo_actual = nodo_tarea

        self.turnos_utilizados_dia.setdefault(trabajador_real, set()).add(
            (trabajador.id_virtual, trabajador.turno.inicio_minutos, trabajador.turno.fin_minutos)
        )
        self.asignaciones_dia_detalle[tarea.usuario_id].add(trabajador_real)
        if tarea.usuario_id not in self.asignaciones_dia:
            self.asignaciones_dia[tarea.usuario_id] = trabajador_real

        desviacion = minuto_inicio - tarea.hora_deseada_minutos
        preferencia_incumplida = bool(
            tarea.trabajadores_preferidos
            and trabajador_real not in {str(x) for x in tarea.trabajadores_preferidos}
        )
        self.visitas_realizadas_dia.append({
            "visit_id": tarea.visita_id,
            "usuario_id": tarea.usuario_id,
            "usuario": tarea.nombre_usuario,
            "trabajador": trabajador_real,
            "trabajador_virtual": trabajador.id_virtual,
            "hora_real": minuto_inicio,
            "hora_deseada": tarea.hora_deseada_minutos,
            "desviacion": desviacion,
            "duracion": tarea.duracion_minutos,
            "flexibilidad": tarea.flexibilidad_minutos,
            "tipo_restriccion": tarea.tipo_restriccion,
            "dia_original": tarea.dia_original,
            "trabajadores_preferidos": list(tarea.trabajadores_preferidos or []),
            "trabajador_bloqueado": tarea.trabajador_bloqueado,
            "preferencia_incumplida": preferencia_incumplida,
        })

        if minuto_fin > trabajador.turno.fin_minutos:
            extra = minuto_fin - trabajador.turno.fin_minutos
            delta_extra = max(0, extra - estado.minutos_extra)
            estado.minutos_extra = extra
            self.horas_extra_dia[trabajador_real] = (
                self.horas_extra_dia.get(trabajador_real, 0) + delta_extra
            )

    def _construir_rutas_texto(self, estados: list[_EstadoTrabajador]) -> dict[str, str]:
        rutas = {}
        for estado in estados:
            trabajador = estado.trabajador
            if not estado.visitas:
                rutas[trabajador.id_virtual] = "   -> Día Libre / Sin visitas asignadas\n"
                continue

            ruta_texto = ""
            for visita in estado.visitas:
                tarea = visita["tarea"]
                lugar = tarea.nombre_usuario
                if tarea.dia_original:
                    lugar += f" [Recuperada del {tarea.dia_original.capitalize()}]"
                ruta_texto += (
                    f"   -> {self._fmt_hora(visita['inicio'])} - {self._fmt_hora(visita['fin'])}"
                    f" | Atención en: {lugar}\n"
                )

            ultima_fin = estado.visitas[-1]["fin"]
            extra_info = ""
            if ultima_fin > trabajador.turno.fin_minutos:
                extra_info = f" [! {ultima_fin - trabajador.turno.fin_minutos} min extra]"
            ruta_texto += f"   -> {self._fmt_hora(ultima_fin)} | Fin de jornada (en último domicilio){extra_info}\n"
            rutas[trabajador.id_virtual] = ruta_texto

        return rutas

    @staticmethod
    def _fmt_hora(minutos: int) -> str:
        return f"{minutos // 60:02d}:{minutos % 60:02d}"

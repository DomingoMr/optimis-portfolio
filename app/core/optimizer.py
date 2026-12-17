import math
from collections import defaultdict
from dataclasses import dataclass
from typing import List

from ortools.constraint_solver import pywrapcp, routing_enums_pb2


@dataclass(frozen=True)
class ParametrosOptimizacion:
    espera_maxima_minutos: int = 120
    limite_jornada_minutos: int = 1440
    enforzar_continuidad: bool = True

    margen_balance_min: int = 60
    coste_balance_por_min: int = 10

    overtime_coste_normal: int = 300
    overtime_coste_rescate: int = 5
    # Se conserva por compatibilidad; el rescate también respeta el presupuesto explícito.
    overtime_rescate_max_min: int = 240

    penalizacion_no_visita_hard: int = 400_000
    penalizacion_no_visita_medium: int = 200_000
    penalizacion_no_visita_none: int = 100_000
    penalizacion_no_visita_rescate: int = 1_000_000

    penalizacion_ventana_none_antes: int = 3
    penalizacion_ventana_none_despues: int = 7
    penalizacion_ventana_medium_antes: int = 12
    penalizacion_ventana_medium_despues: int = 30

    penalizacion_preferencia_medium_normal: int = 180
    penalizacion_preferencia_medium_rescate: int = 40
    penalizacion_preferencia_none_normal: int = 60
    penalizacion_preferencia_none_rescate: int = 15

    tiempo_limite_pequeno_s: int = 60
    tiempo_limite_grande_s: int = 120
    umbral_tareas_grande: int = 20


class OptimizadorRutas:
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
        self.modo_rescate = modo_rescate
        self.max_overtime_por_vehiculo = max_overtime_por_vehiculo or {}
        self.ignorar_quien = ignorar_quien
        self.matriz_tiempos = matriz_tiempos
        self.tareas = tareas
        self.trabajadores = trabajadores
        self.parametros = parametros or ParametrosOptimizacion()

        self.num_nodos = len(tareas) + 1
        self.num_vehiculos = len(trabajadores)
        self.deposito = 0

        self.manager = pywrapcp.RoutingIndexManager(self.num_nodos, self.num_vehiculos, self.deposito)
        self.routing = pywrapcp.RoutingModel(self.manager)

        self.asignaciones_dia = {}
        self.asignaciones_dia_detalle = defaultdict(set)
        self.omitidas_dia = []
        self.horas_extra_dia = {}
        self.visitas_realizadas_dia = []
        self.turnos_utilizados_dia = {}
        self.desplazamientos_dia = []

    def _tiempo_base_arco(self, from_node: int, to_node: int) -> int:
        # Depósito ficticio: el sistema no modela commute casa->primer usuario.
        if from_node == self.deposito or to_node == self.deposito:
            tiempo_viaje = 0
        else:
            tiempo_viaje = math.ceil(self.matriz_tiempos[from_node][to_node] / 60)

        tiempo_servicio = 0
        if from_node != self.deposito:
            tiempo_servicio = self.tareas[from_node - 1].duracion_minutos

        return tiempo_viaje + tiempo_servicio

    def _vehiculos_por_id_real(self, ids_reales: List[str]) -> List[int]:
        ids_set = {str(x) for x in ids_reales}
        return [
            v_id
            for v_id, trabajador in enumerate(self.trabajadores)
            if str(trabajador.id_real) in ids_set
        ]

    def _penalizacion_preferencia_trabajador(self, to_node: int, vehiculo_id: int) -> int:
        if to_node == self.deposito:
            return 0

        tarea = self.tareas[to_node - 1]

        # Si la continuidad está activa y el usuario ya viene bloqueado,
        # no hay preferencia blanda: la restricción ya es dura.
        if self.parametros.enforzar_continuidad and tarea.trabajador_bloqueado:
            return 0

        if tarea.trabajadores_fijos:
            return 0

        if not tarea.trabajadores_preferidos:
            return 0

        trabajador_real = str(self.trabajadores[vehiculo_id].id_real)
        if trabajador_real in {str(x) for x in tarea.trabajadores_preferidos}:
            return 0

        if tarea.tipo_restriccion == "medium":
            return (
                self.parametros.penalizacion_preferencia_medium_rescate
                if self.modo_rescate
                else self.parametros.penalizacion_preferencia_medium_normal
            )

        return (
            self.parametros.penalizacion_preferencia_none_rescate
            if self.modo_rescate
            else self.parametros.penalizacion_preferencia_none_normal
        )

    def _penalizacion_no_visita(self, tarea) -> int:
        if self.modo_rescate:
            return self.parametros.penalizacion_no_visita_rescate
        if tarea.tipo_restriccion == "hard":
            return self.parametros.penalizacion_no_visita_hard
        if tarea.tipo_restriccion == "medium":
            return self.parametros.penalizacion_no_visita_medium
        return self.parametros.penalizacion_no_visita_none

    def _configurar_ventana_temporal(self, index_nodo: int, tarea, time_dimension):
        inicio_ideal = max(0, tarea.hora_deseada_minutos - tarea.flexibilidad_minutos)
        fin_ideal = min(1440, tarea.hora_deseada_minutos + tarea.flexibilidad_minutos)

        # El rescate modifica preferencias blandas, nunca una ventana obligatoria.
        if tarea.tipo_restriccion == "hard":
            time_dimension.CumulVar(index_nodo).SetRange(inicio_ideal, fin_ideal)
            return

        if self.modo_rescate:
            return

        if tarea.tipo_restriccion == "medium":
            pen_antes = self.parametros.penalizacion_ventana_medium_antes
            pen_despues = self.parametros.penalizacion_ventana_medium_despues
        else:
            pen_antes = self.parametros.penalizacion_ventana_none_antes
            pen_despues = self.parametros.penalizacion_ventana_none_despues

        time_dimension.SetCumulVarSoftLowerBound(index_nodo, inicio_ideal, pen_antes)
        time_dimension.SetCumulVarSoftUpperBound(index_nodo, fin_ideal, pen_despues)

    def _configurar_restriccion_trabajador(self, index_nodo: int, tarea):
        ids_permitidos = None
        if tarea.trabajadores_fijos:
            ids_permitidos = {str(x) for x in tarea.trabajadores_fijos}

        # Un bloqueo de continuidad debe ser compatible con los trabajadores fijos.
        # ignorar_quien se mantiene en la firma por compatibilidad, pero no relaja fijos.
        if self.parametros.enforzar_continuidad and tarea.trabajador_bloqueado:
            id_bloqueado = {str(tarea.trabajador_bloqueado)}
            ids_permitidos = (
                id_bloqueado if ids_permitidos is None else ids_permitidos & id_bloqueado
            )

        if ids_permitidos is not None:
            vehiculos_permitidos = self._vehiculos_por_id_real(list(ids_permitidos))
            self.routing.VehicleVar(index_nodo).SetValues(vehiculos_permitidos + [-1])

    def _registrar_costes_por_vehiculo(self):
        for vehiculo_id in range(self.num_vehiculos):
            def make_callback(current_vehicle_id: int):
                def cost_callback(from_index, to_index):
                    from_node = self.manager.IndexToNode(from_index)
                    to_node = self.manager.IndexToNode(to_index)
                    coste_base = self._tiempo_base_arco(from_node, to_node)
                    coste_preferencia = self._penalizacion_preferencia_trabajador(to_node, current_vehicle_id)
                    return coste_base + coste_preferencia
                return cost_callback

            callback_index = self.routing.RegisterTransitCallback(make_callback(vehiculo_id))
            self.routing.SetArcCostEvaluatorOfVehicle(callback_index, vehiculo_id)

    def _enforzar_continuidad_por_usuario_en_este_dia(self):
        """
        Las visitas atendidas de un usuario comparten trabajador real, aunque usen
        turnos distintos. Una visita omitida no impide atender las demás.
        """
        nodos_por_usuario = defaultdict(list)
        for i, tarea in enumerate(self.tareas, start=1):
            nodos_por_usuario[tarea.usuario_id].append(self.manager.NodeToIndex(i))

        solver = self.routing.solver()
        codigos_reales = {
            id_real: codigo
            for codigo, id_real in enumerate(dict.fromkeys(
                str(trabajador.id_real) for trabajador in self.trabajadores
            ))
        }
        # VehicleVar vale -1 para una visita omitida; desplazar el índice evita
        # confundir esa omisión con cualquiera de los trabajadores reales.
        trabajador_por_vehiculo = [-1] + [
            codigos_reales[str(trabajador.id_real)] for trabajador in self.trabajadores
        ]
        for numero_usuario, indices in enumerate(nodos_por_usuario.values()):
            if len(indices) <= 1:
                continue
            trabajador_usuario = solver.IntVar(
                0, len(codigos_reales) - 1, f"continuidad_usuario_{numero_usuario}"
            )
            for index in indices:
                trabajador_visita = solver.Element(
                    trabajador_por_vehiculo, self.routing.VehicleVar(index) + 1
                ).Var()
                mismo_trabajador = solver.IsEqualVar(trabajador_visita, trabajador_usuario)
                solver.Add(mismo_trabajador + (1 - self.routing.ActiveVar(index)) >= 1)

    def _vehiculos_ordenados_por_trabajador(self):
        vehiculos_por_real = defaultdict(list)
        for vehiculo, trabajador in enumerate(self.trabajadores):
            vehiculos_por_real[str(trabajador.id_real)].append(vehiculo)
        for vehiculos in vehiculos_por_real.values():
            vehiculos.sort(key=lambda vehiculo: (
                self.trabajadores[vehiculo].turno.inicio_minutos,
                self.trabajadores[vehiculo].turno.fin_minutos,
                str(self.trabajadores[vehiculo].id_virtual),
            ))
        return vehiculos_por_real

    def _presupuesto_extra(self, trabajador):
        return max(0, self.max_overtime_por_vehiculo.get(
            trabajador.id_real,
            self.max_overtime_por_vehiculo.get(str(trabajador.id_real), 30),
        ))

    def _enforzar_presupuesto_extra(self, time_dimension):
        """Los turnos de una persona consumen un único presupuesto diario restante."""
        solver = self.routing.solver()
        for vehiculos in self._vehiculos_ordenados_por_trabajador().values():
            extras = []
            for vehiculo in vehiculos:
                trabajador = self.trabajadores[vehiculo]
                extension = solver.Max(
                    time_dimension.CumulVar(self.routing.End(vehiculo))
                    - trabajador.turno.fin_minutos,
                    0,
                )
                extras.append(solver.ConditionalExpression(
                    self.routing.ActiveVehicleVar(vehiculo), extension, 0
                ))
            presupuesto = self._presupuesto_extra(self.trabajadores[vehiculos[0]])
            solver.Add(solver.Sum(extras) <= presupuesto)

    def _enforzar_agenda_por_trabajador(self, time_dimension):
        """Enlaza turnos usados consecutivos para evitar solapes y viajes imposibles."""
        grupos = [
            vehiculos for vehiculos in self._vehiculos_ordenados_por_trabajador().values()
            if len(vehiculos) > 1
        ]
        if not grupos:
            return

        solver = self.routing.solver()
        # Los índices de fin no tienen NextVar, pero sí nodo y variable temporal.
        indices = range(self.manager.GetNumberOfIndices())
        nodos_por_indice = [self.manager.IndexToNode(index) for index in indices]
        duraciones_por_indice = [
            self.tareas[nodo - 1].duracion_minutos if nodo != self.deposito else 0
            for nodo in nodos_por_indice
        ]
        tiempos = [time_dimension.CumulVar(index) for index in indices]
        sucesores = [self.routing.NextVar(index) for index in range(self.routing.Size())]
        viajes = [
            math.ceil(self.matriz_tiempos[origen][destino] / 60)
            if origen != self.deposito and destino != self.deposito else 0
            for origen in range(self.num_nodos)
            for destino in range(self.num_nodos)
        ]

        for vehiculos in grupos:
            primeros = {}
            ultimos = {}
            for vehiculo in vehiculos:
                primero = self.routing.NextVar(self.routing.Start(vehiculo))
                ultimo = solver.IndexExpression(sucesores, self.routing.End(vehiculo)).Var()
                primeros[vehiculo] = (
                    solver.Element(nodos_por_indice, primero).Var(),
                    solver.Element(tiempos, primero).Var(),
                )
                ultimos[vehiculo] = (
                    solver.Element(nodos_por_indice, ultimo).Var(),
                    # El fin virtual puede contener espera por balance. La
                    # disponibilidad real empieza al terminar el último servicio.
                    solver.Element(tiempos, ultimo)
                    + solver.Element(duraciones_por_indice, ultimo),
                )

            for posicion, origen in enumerate(vehiculos[:-1]):
                nodo_origen, fin_servicio = ultimos[origen]
                for siguiente_posicion in range(posicion + 1, len(vehiculos)):
                    destino = vehiculos[siguiente_posicion]
                    nodo_destino, inicio_servicio = primeros[destino]
                    viaje = solver.Element(
                        viajes, nodo_origen * self.num_nodos + nodo_destino
                    )
                    precedencia = solver.IsGreaterOrEqualVar(
                        inicio_servicio, fin_servicio + viaje
                    )
                    intermedios_usados = [
                        self.routing.ActiveVehicleVar(intermedio)
                        for intermedio in vehiculos[posicion + 1:siguiente_posicion]
                    ]
                    # Solo unir turnos usados consecutivos: un turno vacío se
                    # salta, y uno usado evita imponer un viaje directo ficticio.
                    solver.Add(
                        precedencia
                        + (1 - self.routing.ActiveVehicleVar(origen))
                        + (1 - self.routing.ActiveVehicleVar(destino))
                        + solver.Sum(intermedios_usados)
                        >= 1
                    )

    def resolver(self):
        import sys

        sys.stdout.write("  Configurando OR-Tools...")
        sys.stdout.flush()

        def time_callback(from_index, to_index):
            from_node = self.manager.IndexToNode(from_index)
            to_node = self.manager.IndexToNode(to_index)
            return self._tiempo_base_arco(from_node, to_node)

        transit_callback_index = self.routing.RegisterTransitCallback(time_callback)
        self._registrar_costes_por_vehiculo()

        self.routing.AddDimension(
            transit_callback_index,
            self.parametros.espera_maxima_minutos,
            self.parametros.limite_jornada_minutos,
            False,
            'Time',
        )
        time_dimension = self.routing.GetDimensionOrDie('Time')

        for id_vehiculo, trabajador in enumerate(self.trabajadores):
            index_inicio = self.routing.Start(id_vehiculo)
            index_fin = self.routing.End(id_vehiculo)

            time_dimension.CumulVar(index_inicio).SetRange(
                trabajador.turno.inicio_minutos,
                trabajador.turno.fin_minutos,
            )

            presupuesto = self._presupuesto_extra(trabajador)
            limite_fin = min(
                self.parametros.limite_jornada_minutos,
                trabajador.turno.fin_minutos + presupuesto,
            )
            coste_overtime = (
                self.parametros.overtime_coste_rescate
                if self.modo_rescate else self.parametros.overtime_coste_normal
            )

            time_dimension.CumulVar(index_fin).SetRange(
                trabajador.turno.inicio_minutos,
                limite_fin,
            )
            time_dimension.SetCumulVarSoftUpperBound(
                index_fin,
                trabajador.turno.fin_minutos,
                coste_overtime,
            )

            if not self.modo_rescate:
                umbral_balance = trabajador.turno.fin_minutos - self.parametros.margen_balance_min
                if umbral_balance > trabajador.turno.inicio_minutos:
                    time_dimension.SetCumulVarSoftLowerBound(
                        index_fin,
                        umbral_balance,
                        self.parametros.coste_balance_por_min,
                    )

        for i, tarea in enumerate(self.tareas):
            index_nodo = self.manager.NodeToIndex(i + 1)
            self.routing.AddDisjunction([index_nodo], self._penalizacion_no_visita(tarea))
            self._configurar_ventana_temporal(index_nodo, tarea, time_dimension)
            self._configurar_restriccion_trabajador(index_nodo, tarea)

        if self.parametros.enforzar_continuidad:
            self._enforzar_continuidad_por_usuario_en_este_dia()

        self._enforzar_presupuesto_extra(time_dimension)
        self._enforzar_agenda_por_trabajador(time_dimension)

        search_parameters = pywrapcp.DefaultRoutingSearchParameters()
        search_parameters.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
        search_parameters.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH

        tiempo_limite = (
            self.parametros.tiempo_limite_grande_s
            if len(self.tareas) > self.parametros.umbral_tareas_grande
            else self.parametros.tiempo_limite_pequeno_s
        )
        search_parameters.time_limit.seconds = tiempo_limite

        sys.stdout.write(f" Optimizando {len(self.tareas)} visitas (max {tiempo_limite}s)...")
        sys.stdout.flush()
        solution = self.routing.SolveWithParameters(search_parameters)
        sys.stdout.write(" OK\n")
        sys.stdout.flush()

        if solution:
            return self.obtener_rutas_texto(solution, time_dimension)

        sys.stdout.write(" SIN SOLUCIÓN\n")
        self.omitidas_dia = list(self.tareas)
        self.asignaciones_dia = {}
        self.asignaciones_dia_detalle = defaultdict(set)
        self.desplazamientos_dia = []
        return {}

    def obtener_rutas_texto(self, solution, time_dimension):
        rutas_dia = {}
        self.asignaciones_dia = {}
        self.asignaciones_dia_detalle = defaultdict(set)
        self.omitidas_dia = []
        self.horas_extra_dia = {}
        self.visitas_realizadas_dia = []
        self.turnos_utilizados_dia = {}
        self.desplazamientos_dia = []
        extremos_por_vehiculo = {}

        for i, tarea in enumerate(self.tareas):
            index_nodo = self.manager.NodeToIndex(i + 1)
            if solution.Value(self.routing.NextVar(index_nodo)) == index_nodo:
                self.omitidas_dia.append(tarea)

        for id_vehiculo, trabajador in enumerate(self.trabajadores):
            index = self.routing.Start(id_vehiculo)
            ruta_texto = ""
            turno_utilizado = False

            if self.routing.IsEnd(solution.Value(self.routing.NextVar(index))):
                rutas_dia[trabajador.id_virtual] = "   -> Día Libre / Sin visitas asignadas\n"
                continue

            self.turnos_utilizados_dia.setdefault(str(trabajador.id_real), set()).add(
                (trabajador.id_virtual, trabajador.turno.inicio_minutos, trabajador.turno.fin_minutos)
            )

            index = solution.Value(self.routing.NextVar(index))
            nodo_primero = self.manager.IndexToNode(index)
            while not self.routing.IsEnd(index):
                turno_utilizado = True
                time_var = time_dimension.CumulVar(index)
                minuto_llegada = solution.Min(time_var)
                hora_formateada = f"{minuto_llegada // 60:02d}:{minuto_llegada % 60:02d}"

                nodo_real = self.manager.IndexToNode(index)
                tarea_actual = self.tareas[nodo_real - 1]
                minuto_fin_visita = minuto_llegada + tarea_actual.duracion_minutos
                hora_fin_visita = f"{minuto_fin_visita // 60:02d}:{minuto_fin_visita % 60:02d}"

                lugar = tarea_actual.nombre_usuario
                if tarea_actual.dia_original:
                    lugar += f" [Recuperada del {tarea_actual.dia_original.capitalize()}]"

                trabajador_real = str(trabajador.id_real)
                self.asignaciones_dia_detalle[tarea_actual.usuario_id].add(trabajador_real)

                desviacion = minuto_llegada - tarea_actual.hora_deseada_minutos
                preferencia_incumplida = bool(
                    tarea_actual.trabajadores_preferidos
                    and trabajador_real not in {str(x) for x in tarea_actual.trabajadores_preferidos}
                )
                self.visitas_realizadas_dia.append({
                    'visit_id': tarea_actual.visita_id,
                    'usuario_id': tarea_actual.usuario_id,
                    'usuario': tarea_actual.nombre_usuario,
                    'trabajador': trabajador_real,
                    'trabajador_virtual': trabajador.id_virtual,
                    'hora_real': minuto_llegada,
                    'hora_deseada': tarea_actual.hora_deseada_minutos,
                    'desviacion': desviacion,
                    'duracion': tarea_actual.duracion_minutos,
                    'flexibilidad': tarea_actual.flexibilidad_minutos,
                    'tipo_restriccion': tarea_actual.tipo_restriccion,
                    'dia_original': tarea_actual.dia_original,
                    'trabajadores_preferidos': list(tarea_actual.trabajadores_preferidos or []),
                    'trabajador_bloqueado': tarea_actual.trabajador_bloqueado,
                    'preferencia_incumplida': preferencia_incumplida,
                })

                ruta_texto += f"   -> {hora_formateada} - {hora_fin_visita} | Atención en: {lugar}\n"
                siguiente_index = solution.Value(self.routing.NextVar(index))
                if not self.routing.IsEnd(siguiente_index):
                    nodo_siguiente = self.manager.IndexToNode(siguiente_index)
                    tarea_siguiente = self.tareas[nodo_siguiente - 1]
                    self.desplazamientos_dia.append({
                        "trabajador": trabajador_real,
                        "trabajador_virtual": trabajador.id_virtual,
                        "visita_origen_id": tarea_actual.visita_id,
                        "usuario_origen": tarea_actual.nombre_usuario,
                        "visita_destino_id": tarea_siguiente.visita_id,
                        "usuario_destino": tarea_siguiente.nombre_usuario,
                        "minutos": math.ceil(self.matriz_tiempos[nodo_real][nodo_siguiente] / 60),
                    })

                index = siguiente_index

            extremos_por_vehiculo[id_vehiculo] = (nodo_primero, nodo_real)

            time_var = time_dimension.CumulVar(index)
            minuto_fin = solution.Min(time_var)
            hora_fin_formateada = f"{minuto_fin // 60:02d}:{minuto_fin % 60:02d}"

            extra_info = ""
            if minuto_fin > trabajador.turno.fin_minutos:
                minutos_extra = minuto_fin - trabajador.turno.fin_minutos
                extra_info = f" [! {minutos_extra} min extra]"
                self.horas_extra_dia[trabajador.id_real] = self.horas_extra_dia.get(trabajador.id_real, 0) + minutos_extra

            if turno_utilizado:
                ruta_texto += f"   -> {hora_fin_formateada} | Fin de jornada (en último domicilio){extra_info}\n"
                rutas_dia[trabajador.id_virtual] = ruta_texto
            else:
                rutas_dia[trabajador.id_virtual] = "   -> Día Libre / Sin visitas asignadas\n"

        for vehiculos in self._vehiculos_ordenados_por_trabajador().values():
            usados = [vehiculo for vehiculo in vehiculos if vehiculo in extremos_por_vehiculo]
            for origen, destino in zip(usados, usados[1:]):
                nodo_origen = extremos_por_vehiculo[origen][1]
                nodo_destino = extremos_por_vehiculo[destino][0]
                tarea_origen = self.tareas[nodo_origen - 1]
                tarea_destino = self.tareas[nodo_destino - 1]
                trabajador_destino = self.trabajadores[destino]
                self.desplazamientos_dia.append({
                    "trabajador": str(trabajador_destino.id_real),
                    "trabajador_virtual": trabajador_destino.id_virtual,
                    "visita_origen_id": tarea_origen.visita_id,
                    "usuario_origen": tarea_origen.nombre_usuario,
                    "visita_destino_id": tarea_destino.visita_id,
                    "usuario_destino": tarea_destino.nombre_usuario,
                    "minutos": math.ceil(self.matriz_tiempos[nodo_origen][nodo_destino] / 60),
                    "entre_turnos": True,
                })

        for usuario_id, trabajadores in self.asignaciones_dia_detalle.items():
            if len(trabajadores) == 1:
                self.asignaciones_dia[usuario_id] = next(iter(trabajadores))

        return rutas_dia

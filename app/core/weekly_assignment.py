from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from ortools.sat.python import cp_model


@dataclass(frozen=True)
class ParametrosAsignacionSemanal:
    """Parámetros del problema global de asignación usuario->trabajador."""

    activar_balanceo: bool = True
    modo_ruta: str = "walking"

    # Carga aproximada añadida por cada visita para absorber desplazamientos.
    overhead_desplazamiento_por_visita_min: int = 15

    # Holgura para considerar compatible una visita con un turno.
    slack_factibilidad_min: int = 45

    # Pesos del objetivo.
    penalizacion_overtime_min: int = 700
    penalizacion_balance_min: int = 2
    penalizacion_distancia_min: int = 1
    penalizacion_preferencia_medium: int = 150
    penalizacion_preferencia_none: int = 40

    # Tiempo límite del solver semanal.
    tiempo_limite_s: int = 30


class PlanificadorAsignacionSemanal:
    """
    Fase 1 global: asigna cada usuario a un único trabajador real para toda la semana.

    No resuelve rutas; solo la asignación global, equilibrando carga semanal y diaria,
    respetando restricciones duras y aproximando la presión de desplazamientos.
    """

    DIAS_SEMANA = ["lunes", "martes", "miercoles", "jueves", "viernes"]

    def __init__(
        self,
        usuarios: List,
        trabajadores_reales: List,
        coordenadas_por_direccion: Optional[Dict[str, Tuple[float, float]]] = None,
        parametros: Optional[ParametrosAsignacionSemanal] = None,
    ):
        self.usuarios = usuarios
        self.trabajadores_reales = trabajadores_reales
        self.coordenadas_por_direccion = coordenadas_por_direccion or {}
        self.parametros = parametros or ParametrosAsignacionSemanal()

        self.trabajadores_nombres = [t.nombre for t in self.trabajadores_reales]
        self.trabajador_por_nombre = {t.nombre: t for t in self.trabajadores_reales}

        self._advertencias: List[str] = []

    def _velocidad_aproximada_kmh(self) -> float:
        if self.parametros.modo_ruta == "driving":
            return 25.0
        return 4.5

    def _haversine_min(self, coord1: Tuple[float, float], coord2: Tuple[float, float]) -> int:
        """Aproximación grosera de minutos según el modo de ruta configurado."""
        lon1, lat1 = coord1
        lon2, lat2 = coord2

        r = 6371.0
        phi1 = math.radians(lat1)
        phi2 = math.radians(lat2)
        dphi = math.radians(lat2 - lat1)
        dlambda = math.radians(lon2 - lon1)

        a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        km = r * c

        velocidad = self._velocidad_aproximada_kmh()
        minutos = int(round((km / velocidad) * 60))
        return max(0, minutos)

    def _capacidad_diaria_trabajador(self, nombre_trabajador: str) -> int:
        trabajador = self.trabajador_por_nombre[nombre_trabajador]
        return sum(max(0, turno.fin_minutos - turno.inicio_minutos) for turno in trabajador.turnos)

    def _capacidad_semanal_trabajador(self, nombre_trabajador: str) -> int:
        return self._capacidad_diaria_trabajador(nombre_trabajador) * len(self.DIAS_SEMANA)

    def _visitas_usuario_por_dia(self, usuario) -> Dict[str, List]:
        visitas = {d: [] for d in self.DIAS_SEMANA}
        for visita in usuario.plan_semanal:
            if visita.dia_semana in visitas:
                visitas[visita.dia_semana].append(visita)
        return visitas

    def _carga_aproximada_usuario_dia(self, usuario, dia: str) -> int:
        visitas = self._visitas_usuario_por_dia(usuario)[dia]
        if not visitas:
            return 0
        minutos_servicio = sum(v.duracion_minutos for v in visitas)
        overhead = len(visitas) * self.parametros.overhead_desplazamiento_por_visita_min
        return minutos_servicio + overhead

    def _minutos_servicio_usuario_semana(self, usuario) -> int:
        return sum(v.duracion_minutos for v in usuario.plan_semanal)

    def _es_visita_compatible_con_trabajador(self, visita, trabajador) -> bool:
        ventana_inicio = max(0, visita.hora_deseada_minutos - visita.flexibilidad_minutos)
        ventana_fin = min(1440, visita.hora_deseada_minutos + visita.flexibilidad_minutos)
        slack = self.parametros.slack_factibilidad_min

        for turno in trabajador.turnos:
            earliest = max(turno.inicio_minutos, ventana_inicio - slack)
            latest = min(turno.fin_minutos - visita.duracion_minutos, ventana_fin + slack)
            if earliest <= latest:
                return True
        return False

    def _trabajadores_factibles_para_usuario(self, usuario) -> List[str]:
        if usuario.trabajadores_fijos:
            return [t for t in usuario.trabajadores_fijos if t in self.trabajador_por_nombre]

        factibles = []
        for trabajador in self.trabajadores_reales:
            if all(self._es_visita_compatible_con_trabajador(v, trabajador) for v in usuario.plan_semanal):
                factibles.append(trabajador.nombre)

        if factibles:
            return factibles

        self._advertencias.append(
            f"Usuario '{usuario.nombre}' sin trabajador heurísticamente factible en la fase semanal; se abre a todos los trabajadores."
        )
        return list(self.trabajadores_nombres)

    def _semillas_geograficas_por_trabajador(self) -> Dict[str, Tuple[float, float]]:
        semillas: Dict[str, List[Tuple[float, float]]] = {t: [] for t in self.trabajadores_nombres}

        for usuario in self.usuarios:
            coord = self.coordenadas_por_direccion.get(usuario.direccion)
            if not coord:
                continue

            if usuario.trabajadores_fijos:
                for nombre in usuario.trabajadores_fijos:
                    if nombre in semillas:
                        semillas[nombre].append(coord)
                continue

            if usuario.trabajadores_preferidos and len(usuario.trabajadores_preferidos) == 1:
                nombre = usuario.trabajadores_preferidos[0]
                if nombre in semillas:
                    semillas[nombre].append(coord)

        centroides: Dict[str, Tuple[float, float]] = {}
        for nombre, coords in semillas.items():
            if not coords:
                continue
            lon = sum(c[0] for c in coords) / len(coords)
            lat = sum(c[1] for c in coords) / len(coords)
            centroides[nombre] = (lon, lat)
        return centroides

    def _coste_distancia_usuario_trabajador(
        self,
        usuario,
        nombre_trabajador: str,
        centroides: Dict[str, Tuple[float, float]],
    ) -> int:
        coord_usuario = self.coordenadas_por_direccion.get(usuario.direccion)
        coord_seed = centroides.get(nombre_trabajador)
        if not coord_usuario or not coord_seed:
            return 0

        minutos = self._haversine_min(coord_usuario, coord_seed)
        return min(90, minutos)

    def resolver(self) -> Tuple[Dict[str, str], Dict]:
        model = cp_model.CpModel()
        centroides = self._semillas_geograficas_por_trabajador()

        usuarios_ordenados = list(self.usuarios)
        factibles_por_usuario: Dict[str, List[str]] = {}
        x: Dict[Tuple[str, str], cp_model.IntVar] = {}

        for usuario in usuarios_ordenados:
            factibles = self._trabajadores_factibles_para_usuario(usuario)
            if not factibles:
                raise ValueError(
                    "Hay un usuario sin trabajador disponible en la fase semanal. Revisa las restricciones."
                )
            factibles_por_usuario[usuario.usuario_id] = factibles
            for nombre_trabajador in factibles:
                x[(usuario.usuario_id, nombre_trabajador)] = model.NewBoolVar(
                    f"x__{usuario.usuario_id}__{nombre_trabajador}"
                )
            model.Add(sum(x[(usuario.usuario_id, w)] for w in factibles) == 1)

        cargas_diarias: Dict[Tuple[str, str], cp_model.IntVar] = {}
        overtime_diario: Dict[Tuple[str, str], cp_model.IntVar] = {}

        max_carga_dia = sum(
            self._carga_aproximada_usuario_dia(u, d)
            for u in usuarios_ordenados
            for d in self.DIAS_SEMANA
        )

        for nombre_trabajador in self.trabajadores_nombres:
            capacidad_dia = self._capacidad_diaria_trabajador(nombre_trabajador)
            for dia in self.DIAS_SEMANA:
                carga = model.NewIntVar(0, max_carga_dia, f"carga__{nombre_trabajador}__{dia}")
                overtime = model.NewIntVar(0, max_carga_dia, f"overtime__{nombre_trabajador}__{dia}")

                model.Add(
                    carga
                    == sum(
                        self._carga_aproximada_usuario_dia(usuario, dia) * x[(usuario.usuario_id, nombre_trabajador)]
                        for usuario in usuarios_ordenados
                        if (usuario.usuario_id, nombre_trabajador) in x
                    )
                )
                model.Add(overtime >= carga - capacidad_dia)
                cargas_diarias[(nombre_trabajador, dia)] = carga
                overtime_diario[(nombre_trabajador, dia)] = overtime

        desbalance_pos: Dict[str, cp_model.IntVar] = {}
        desbalance_neg: Dict[str, cp_model.IntVar] = {}
        total_servicio = sum(self._minutos_servicio_usuario_semana(u) for u in usuarios_ordenados)

        if self.parametros.activar_balanceo:
            total_capacidad = sum(self._capacidad_semanal_trabajador(w) for w in self.trabajadores_nombres)

            for nombre_trabajador in self.trabajadores_nombres:
                carga_semana = model.NewIntVar(0, total_servicio, f"carga_semana__{nombre_trabajador}")
                model.Add(
                    carga_semana
                    == sum(
                        self._minutos_servicio_usuario_semana(usuario) * x[(usuario.usuario_id, nombre_trabajador)]
                        for usuario in usuarios_ordenados
                        if (usuario.usuario_id, nombre_trabajador) in x
                    )
                )

                target = 0
                capacidad_semana = self._capacidad_semanal_trabajador(nombre_trabajador)
                if total_capacidad > 0:
                    target = round(total_servicio * capacidad_semana / total_capacidad)

                pos = model.NewIntVar(0, total_servicio, f"desb_pos__{nombre_trabajador}")
                neg = model.NewIntVar(0, total_servicio, f"desb_neg__{nombre_trabajador}")
                model.Add(carga_semana - target == pos - neg)
                desbalance_pos[nombre_trabajador] = pos
                desbalance_neg[nombre_trabajador] = neg

        objective_terms = []

        for nombre_trabajador in self.trabajadores_nombres:
            for dia in self.DIAS_SEMANA:
                objective_terms.append(
                    self.parametros.penalizacion_overtime_min * overtime_diario[(nombre_trabajador, dia)]
                )
            if self.parametros.activar_balanceo:
                objective_terms.append(
                    self.parametros.penalizacion_balance_min * desbalance_pos[nombre_trabajador]
                )
                objective_terms.append(
                    self.parametros.penalizacion_balance_min * desbalance_neg[nombre_trabajador]
                )

        for usuario in usuarios_ordenados:
            factibles = factibles_por_usuario[usuario.usuario_id]
            for nombre_trabajador in factibles:
                var = x[(usuario.usuario_id, nombre_trabajador)]

                coste_dist = self._coste_distancia_usuario_trabajador(usuario, nombre_trabajador, centroides)
                if coste_dist:
                    objective_terms.append(self.parametros.penalizacion_distancia_min * coste_dist * var)

                if usuario.trabajadores_fijos:
                    continue
                if usuario.trabajadores_preferidos and nombre_trabajador not in set(usuario.trabajadores_preferidos):
                    if usuario.tipo_restriccion == "medium":
                        objective_terms.append(self.parametros.penalizacion_preferencia_medium * var)
                    else:
                        objective_terms.append(self.parametros.penalizacion_preferencia_none * var)

        model.Minimize(sum(objective_terms))

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = float(self.parametros.tiempo_limite_s)
        solver.parameters.num_search_workers = 8

        status = solver.Solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            raise RuntimeError("No se encontró una asignación semanal global factible.")

        asignaciones: Dict[str, str] = {}
        carga_por_trabajador = {w: 0 for w in self.trabajadores_nombres}
        usuarios_por_trabajador = {w: 0 for w in self.trabajadores_nombres}
        overtime_total = 0

        for usuario in usuarios_ordenados:
            for nombre_trabajador in factibles_por_usuario[usuario.usuario_id]:
                if solver.Value(x[(usuario.usuario_id, nombre_trabajador)]) == 1:
                    asignaciones[usuario.usuario_id] = nombre_trabajador
                    carga_por_trabajador[nombre_trabajador] += self._minutos_servicio_usuario_semana(usuario)
                    usuarios_por_trabajador[nombre_trabajador] += 1
                    break

        overtime_por_trabajador = {}
        for nombre_trabajador in self.trabajadores_nombres:
            total_worker = 0
            for dia in self.DIAS_SEMANA:
                val = solver.Value(overtime_diario[(nombre_trabajador, dia)])
                if val:
                    total_worker += val
            if total_worker:
                overtime_por_trabajador[nombre_trabajador] = total_worker
                overtime_total += total_worker

        resumen = {
            "usuarios_asignados": len(asignaciones),
            "trabajadores_activos": sum(1 for _, n in usuarios_por_trabajador.items() if n > 0),
            "usuarios_por_trabajador": usuarios_por_trabajador,
            "carga_por_trabajador": carga_por_trabajador,
            "overtime_aproximado_total": overtime_total,
            "overtime_aproximado_por_trabajador": overtime_por_trabajador,
            "advertencias": list(self._advertencias),
            "balanceo_activado": self.parametros.activar_balanceo,
            "modo_ruta": self.parametros.modo_ruta,
        }
        return asignaciones, resumen

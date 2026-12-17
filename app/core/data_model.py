from dataclasses import dataclass
from typing import List, Optional, Tuple

TIPOS_RESTRICCION_VALIDOS = {"hard", "medium", "none"}


# --- ENTIDADES DE TIEMPO Y TRABAJADORES ---

@dataclass
class Turno:
    inicio_minutos: int
    fin_minutos: int


@dataclass
class TrabajadorVirtual:
    id_virtual: str
    id_real: str
    turno: Turno


@dataclass
class TrabajadorReal:
    nombre: str
    turnos: List[Turno]


# --- ENTIDADES DE USUARIOS Y VISITAS ---

@dataclass
class VisitaSemanal:
    """Define una visita concreta dentro del plan semanal de un usuario."""
    visita_id: str
    dia_semana: str
    duracion_minutos: int
    hora_deseada_minutos: int
    flexibilidad_minutos: int


@dataclass
class Usuario:
    """Representa a la familia y todo su plan de asistencia semanal."""
    usuario_id: str
    nombre: str
    direccion: str
    plan_semanal: List[VisitaSemanal]
    trabajadores_fijos: Optional[List[str]] = None
    trabajadores_preferidos: Optional[List[str]] = None
    trabajador_bloqueado: Optional[str] = None
    tipo_restriccion: str = "none"


@dataclass
class TareaDiaria:
    """Visita concreta que leerá el optimizador para el día a resolver."""
    visita_id: str
    usuario_id: str
    nombre_usuario: str
    direccion: str
    duracion_minutos: int
    hora_deseada_minutos: int
    flexibilidad_minutos: int
    trabajadores_fijos: Optional[List[str]]
    trabajadores_preferidos: Optional[List[str]]
    trabajador_bloqueado: Optional[str]
    tipo_restriccion: str
    dia_semana: str
    dia_original: Optional[str] = None


# --- CLASE GESTORA DEL MODELO ---

class GestorDatos:
    def __init__(self):
        self.trabajadores_reales: List[TrabajadorReal] = []
        self.trabajadores_virtuales: List[TrabajadorVirtual] = []
        self.usuarios: List[Usuario] = []

    @staticmethod
    def hora_a_minutos(hora_str: str) -> int:
        horas, minutos = map(int, hora_str.split(':'))
        return horas * 60 + minutos

    @staticmethod
    def generar_usuario_id(nombre: str, direccion: str) -> str:
        return f"{nombre.strip()}|{direccion.strip()}"

    @staticmethod
    def generar_visita_id(usuario_id: str, visita: dict, indice: int) -> str:
        dia = visita["dia"].strip().lower()
        hora = visita["hora"].strip()
        duracion = int(visita["duracion"])
        return f"{usuario_id}__{dia}__{hora}__{duracion}__{indice:03d}"

    def cargar_trabajador(self, nombre: str, horarios_str: List[Tuple[str, str]]):
        turnos_procesados: List[Turno] = []
        for i, (inicio, fin) in enumerate(horarios_str):
            turno = Turno(
                inicio_minutos=self.hora_a_minutos(inicio),
                fin_minutos=self.hora_a_minutos(fin),
            )
            turnos_procesados.append(turno)

            id_virtual = f"{nombre}_Turno{i + 1}" if len(horarios_str) > 1 else nombre
            trabajador_virtual = TrabajadorVirtual(
                id_virtual=id_virtual,
                id_real=nombre,
                turno=turno,
            )
            self.trabajadores_virtuales.append(trabajador_virtual)

        trabajador = TrabajadorReal(nombre=nombre, turnos=turnos_procesados)
        self.trabajadores_reales.append(trabajador)

    def cargar_usuario_semanal(
        self,
        nombre: str,
        direccion: str,
        plan_visitas: List[dict],
        trabajadores_fijos: Optional[List[str]] = None,
        trabajadores_preferidos: Optional[List[str]] = None,
        restriccion: str = "none",
    ):
        """Recibe una lista de diccionarios con los días y horas semanales que necesita el usuario."""
        usuario_id = self.generar_usuario_id(nombre, direccion)
        visitas: List[VisitaSemanal] = []

        for indice, visita in enumerate(plan_visitas, start=1):
            visita_obj = VisitaSemanal(
                visita_id=self.generar_visita_id(usuario_id, visita, indice),
                dia_semana=visita["dia"].lower(),
                duracion_minutos=visita["duracion"],
                hora_deseada_minutos=self.hora_a_minutos(visita["hora"]),
                flexibilidad_minutos=visita.get("flexibilidad", 30),
            )
            visitas.append(visita_obj)

        usuario = Usuario(
            usuario_id=usuario_id,
            nombre=nombre,
            direccion=direccion,
            plan_semanal=visitas,
            trabajadores_fijos=trabajadores_fijos,
            trabajadores_preferidos=trabajadores_preferidos,
            trabajador_bloqueado=trabajadores_fijos[0] if trabajadores_fijos and len(trabajadores_fijos) == 1 else None,
            tipo_restriccion=restriccion,
        )
        self.usuarios.append(usuario)

    def obtener_tareas_del_dia(self, dia_objetivo: str) -> List[TareaDiaria]:
        """Filtra el plan semanal general y extrae solo las visitas que tocan en el día solicitado."""
        tareas_hoy: List[TareaDiaria] = []
        dia_objetivo = dia_objetivo.lower()

        for usuario in self.usuarios:
            for visita in usuario.plan_semanal:
                if visita.dia_semana == dia_objetivo:
                    tarea = TareaDiaria(
                        visita_id=visita.visita_id,
                        usuario_id=usuario.usuario_id,
                        nombre_usuario=usuario.nombre,
                        direccion=usuario.direccion,
                        duracion_minutos=visita.duracion_minutos,
                        hora_deseada_minutos=visita.hora_deseada_minutos,
                        flexibilidad_minutos=visita.flexibilidad_minutos,
                        trabajadores_fijos=list(usuario.trabajadores_fijos) if usuario.trabajadores_fijos else None,
                        trabajadores_preferidos=list(usuario.trabajadores_preferidos) if usuario.trabajadores_preferidos else None,
                        trabajador_bloqueado=usuario.trabajador_bloqueado,
                        tipo_restriccion=usuario.tipo_restriccion,
                        dia_semana=visita.dia_semana,
                    )
                    tareas_hoy.append(tarea)

        return tareas_hoy

    def obtener_direcciones_unicas_diarias(self, tareas_diarias: List[TareaDiaria]) -> List[str]:
        """Extrae las direcciones únicas solo de las tareas del día."""
        return list({tarea.direccion for tarea in tareas_diarias})

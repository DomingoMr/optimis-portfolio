import os
import sys
import unittest


APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app"))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from core.coordinator_simulator import SimuladorCoordinador
from core.data_model import TareaDiaria, TrabajadorVirtual, Turno
from core.optimizer import OptimizadorRutas, ParametrosOptimizacion
from services.optimizacion_service import _calcular_metricas_comerciales


def trabajador(nombre, inicio=8 * 60, fin=14 * 60):
    return TrabajadorVirtual(id_virtual=nombre, id_real=nombre, turno=Turno(inicio, fin))


def tarea(nombre, hora, duracion=30, fijos=None, preferidos=None, usuario_id=None, flexibilidad=30):
    usuario_id = usuario_id or nombre
    return TareaDiaria(
        visita_id=f"{usuario_id}-{hora}-{duracion}",
        usuario_id=usuario_id,
        nombre_usuario=nombre,
        direccion=f"Direccion {nombre}",
        duracion_minutos=duracion,
        hora_deseada_minutos=hora,
        flexibilidad_minutos=flexibilidad,
        trabajadores_fijos=fijos,
        trabajadores_preferidos=preferidos,
        trabajador_bloqueado=fijos[0] if fijos and len(fijos) == 1 else None,
        tipo_restriccion="hard" if fijos else "none",
        dia_semana="lunes",
    )


def matriz(n, minutos=None):
    datos = [[0 for _ in range(n)] for _ in range(n)]
    for (origen, destino), valor in (minutos or {}).items():
        datos[origen][destino] = valor * 60
    return datos


class SimuladorCoordinadorTests(unittest.TestCase):
    def test_respeta_trabajador_hard(self):
        sim = SimuladorCoordinador(
            matriz_tiempos=matriz(2),
            tareas=[tarea("Usuario", 8 * 60, fijos=["Bea"])],
            trabajadores=[trabajador("Ana"), trabajador("Bea")],
        )

        sim.resolver()

        self.assertEqual(sim.visitas_realizadas_dia[0]["trabajador"], "Bea")
        self.assertEqual(sim.omitidas_dia, [])

    def test_usa_primer_trabajador_viable_aunque_otro_desplace_menos(self):
        tareas = [
            tarea("Primera", 8 * 60),
            tarea("Segunda", 9 * 60, flexibilidad=180),
        ]
        sim = SimuladorCoordinador(
            matriz_tiempos=matriz(3, {(1, 2): 90}),
            tareas=tareas,
            trabajadores=[trabajador("Ana", fin=16 * 60), trabajador("Bea", fin=16 * 60)],
            parametros=ParametrosOptimizacion(espera_maxima_minutos=240),
        )

        sim.resolver()

        self.assertEqual([v["trabajador"] for v in sim.visitas_realizadas_dia], ["Ana", "Ana"])
        self.assertEqual(sim.desplazamientos_dia[0]["minutos"], 90)

    def test_procesa_visitas_por_hora_y_no_por_orden_de_entrada(self):
        sim = SimuladorCoordinador(
            matriz_tiempos=matriz(3),
            tareas=[tarea("Tarde", 11 * 60), tarea("Temprana", 8 * 60)],
            trabajadores=[trabajador("Ana")],
            parametros=ParametrosOptimizacion(espera_maxima_minutos=180),
        )

        sim.resolver()

        self.assertEqual(
            [v["usuario"] for v in sim.visitas_realizadas_dia],
            ["Temprana", "Tarde"],
        )

    def test_registra_horas_extra_y_omite_visitas_imposibles(self):
        sim_extra = SimuladorCoordinador(
            matriz_tiempos=matriz(2),
            tareas=[tarea("Extra", 8 * 60, duracion=90)],
            trabajadores=[trabajador("Ana", inicio=8 * 60, fin=9 * 60)],
            max_overtime_por_vehiculo={"Ana": 45},
        )
        sim_extra.resolver()

        self.assertEqual(sim_extra.horas_extra_dia["Ana"], 30)
        self.assertEqual(sim_extra.omitidas_dia, [])

        sim_omitida = SimuladorCoordinador(
            matriz_tiempos=matriz(2),
            tareas=[tarea("Imposible", 8 * 60, duracion=180)],
            trabajadores=[trabajador("Ana", inicio=8 * 60, fin=9 * 60)],
            max_overtime_por_vehiculo={"Ana": 30},
        )
        sim_omitida.resolver()

        self.assertEqual(len(sim_omitida.omitidas_dia), 1)
        self.assertEqual(sim_omitida.visitas_realizadas_dia, [])

    def test_metricas_comerciales_aceptan_salida_del_simulador(self):
        sim = SimuladorCoordinador(
            matriz_tiempos=matriz(3, {(1, 2): 20}),
            tareas=[tarea("A", 8 * 60), tarea("B", 9 * 60, flexibilidad=120)],
            trabajadores=[trabajador("Ana")],
        )
        sim.resolver()

        stats = {
            "Ana": {
                "nombre": "Ana",
                "minutos_visitas": sum(v["duracion"] for v in sim.visitas_realizadas_dia),
                "minutos_desplazamiento": sum(d["minutos"] for d in sim.desplazamientos_dia),
                "minutos_jornada": 360,
            }
        }
        metricas = _calcular_metricas_comerciales(stats)

        self.assertEqual(metricas["totales"]["minutos_desplazamiento"], 20)
        self.assertGreater(metricas["totales"]["porcentaje_ocupacion"], 0)

    def test_comparativo_coordinador_genera_mas_desplazamiento_que_optimizador(self):
        tareas = [
            tarea("Base A", 8 * 60, usuario_id="a", flexibilidad=240),
            tarea("Lejana", 9 * 60, usuario_id="b", flexibilidad=240),
            tarea("Cercana", 9 * 60, usuario_id="c", flexibilidad=240),
        ]
        tiempos = {
            (1, 2): 120,
            (2, 1): 120,
            (1, 3): 1,
            (3, 1): 1,
            (2, 3): 1,
            (3, 2): 1,
        }
        trabajadores = [trabajador("Ana", fin=16 * 60), trabajador("Bea", fin=16 * 60)]

        sim = SimuladorCoordinador(
            matriz_tiempos=matriz(4, tiempos),
            tareas=tareas,
            trabajadores=trabajadores,
            parametros=ParametrosOptimizacion(espera_maxima_minutos=240),
        )
        sim.resolver()

        opt = OptimizadorRutas(
            matriz_tiempos=matriz(4, tiempos),
            tareas=tareas,
            trabajadores=trabajadores,
            parametros=ParametrosOptimizacion(espera_maxima_minutos=240, tiempo_limite_pequeno_s=1),
        )
        opt.resolver()

        desplazamiento_sim = sum(d["minutos"] for d in sim.desplazamientos_dia)
        desplazamiento_opt = sum(d["minutos"] for d in opt.desplazamientos_dia)
        self.assertGreater(desplazamiento_sim, desplazamiento_opt)


if __name__ == "__main__":
    unittest.main()

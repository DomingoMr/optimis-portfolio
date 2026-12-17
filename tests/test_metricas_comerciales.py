import os
import sys
import unittest


APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app"))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from services.optimizacion_service import _calcular_metricas_comerciales


class MetricasComercialesTests(unittest.TestCase):
    def test_calcula_totales_y_medias_por_trabajador_activo(self):
        stats = {
            "Ana": {
                "nombre": "Ana",
                "minutos_visitas": 120,
                "minutos_desplazamiento": 30,
                "minutos_jornada": 480,
            },
            "Bea": {
                "nombre": "Bea",
                "minutos_visitas": 60,
                "minutos_desplazamiento": 0,
                "minutos_jornada": 300,
            },
            "Sin jornada": {
                "nombre": "Sin jornada",
                "minutos_visitas": 0,
                "minutos_desplazamiento": 0,
                "minutos_jornada": 0,
            },
        }

        metricas = _calcular_metricas_comerciales(stats)

        self.assertEqual(metricas["totales"]["trabajadores_activos"], 2)
        self.assertEqual(metricas["totales"]["minutos_jornada"], 780)
        self.assertEqual(metricas["totales"]["minutos_asistencia"], 180)
        self.assertEqual(metricas["totales"]["minutos_desplazamiento"], 30)
        self.assertEqual(metricas["totales"]["minutos_no_ocupados"], 570)
        self.assertEqual(metricas["totales"]["minutos_ocupados"], 210)
        self.assertEqual(metricas["totales"]["porcentaje_desplazamiento"], 3.8)
        self.assertEqual(metricas["totales"]["porcentaje_asistencia"], 23.1)
        self.assertEqual(metricas["totales"]["porcentaje_ocupacion"], 26.9)
        self.assertEqual(metricas["medias"]["minutos_desplazamiento_por_trabajador"], 15.0)
        self.assertEqual(metricas["medias"]["porcentaje_desplazamiento"], 3.1)
        self.assertEqual(metricas["medias"]["porcentaje_asistencia"], 22.5)
        self.assertEqual(metricas["medias"]["porcentaje_ocupacion"], 25.6)

    def test_no_capa_sobreocupacion(self):
        metricas = _calcular_metricas_comerciales({
            "Ana": {
                "nombre": "Ana",
                "minutos_visitas": 90,
                "minutos_desplazamiento": 20,
                "minutos_jornada": 100,
            }
        })

        detalle = metricas["detalle_trabajadores"][0]
        self.assertEqual(metricas["totales"]["minutos_no_ocupados"], -10)
        self.assertEqual(metricas["totales"]["porcentaje_ocupacion"], 110.0)
        self.assertEqual(detalle["porcentaje_ocupacion"], 110.0)
        self.assertEqual(detalle["porcentaje_no_ocupado"], -10.0)


if __name__ == "__main__":
    unittest.main()

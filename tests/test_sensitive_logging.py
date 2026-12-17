"""Privacidad de salidas y errores usando únicamente datos y proveedores falsos."""

from collections import Counter
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from io import StringIO
import logging
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from geopy.exc import GeocoderServiceError
import requests


APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from core.data_model import GestorDatos
from utils import geocoder
with patch.dict(os.environ, {
    "PYTHON_DOTENV_DISABLED": "1", "DATABASE_URL": "sqlite+pysqlite:///:memory:",
}):
    from api.routers import optimizacion
from schemas.optimizacion import ParametrosOptimizacionRequest


USUARIO = "PERSONA_SINTETICA_CANARIO"
TRABAJADOR = "TRABAJADOR_SINTETICO_CANARIO"
DIRECCION = "DOMICILIO_SINTETICO_CANARIO"
CLAVE = "CLAVE_FALSA_CANARIO_NO_VALIDA"

def request_with_runner():
    async def run_job(project_id, parameters):
        return optimizacion.optimizacion_service.ejecutar_optimizacion(None, project_id, parameters)
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        planning_jobs=SimpleNamespace(run_planning_job=run_job))))


@contextmanager
def capturar_salidas():
    """También recoge trazas y logs de librerías aunque se active DEBUG."""
    salida, errores, registros = StringIO(), StringIO(), StringIO()
    raiz = logging.getLogger()
    nivel_anterior = raiz.level
    handler = logging.StreamHandler(registros)
    handler.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
    raiz.addHandler(handler)
    raiz.setLevel(logging.DEBUG)
    try:
        with redirect_stdout(salida), redirect_stderr(errores):
            yield salida, errores, registros
    finally:
        raiz.removeHandler(handler)
        raiz.setLevel(nivel_anterior)


class SalidasPrivadasTests(unittest.TestCase):
    def comprobar_sin_datos_privados(self, capturas, valores):
        texto = "\n".join(captura.getvalue() for captura in capturas)
        for valor in valores:
            self.assertNotIn(valor, texto)
        return texto

    def test_carga_del_modelo_no_imprime_personas_direcciones_ni_turnos(self):
        gestor = GestorDatos()
        with capturar_salidas() as capturas:
            gestor.cargar_trabajador(TRABAJADOR, [("07:13", "15:27")])
            gestor.cargar_usuario_semanal(
                USUARIO, DIRECCION,
                [{"dia": "lunes", "hora": "08:19", "duracion": 30}],
                trabajadores_fijos=[TRABAJADOR], restriccion="hard",
            )

        self.comprobar_sin_datos_privados(
            capturas, (USUARIO, TRABAJADOR, DIRECCION, "07:13", "15:27", "08:19")
        )
        self.assertEqual(len(gestor.trabajadores_virtuales), 1)
        self.assertEqual(gestor.obtener_tareas_del_dia("lunes")[0].nombre_usuario, USUARIO)

    def test_geocodificador_no_abre_archivos_de_configuracion(self):
        with (
            patch.object(geocoder, "Nominatim"),
            patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": ""}),
            patch("builtins.open", side_effect=AssertionError("No debe leer archivos")),
        ):
            geo = geocoder.Geocodificador()
        self.assertFalse(geo.google_api_key)

    def test_error_no_reintentable_no_se_anade_a_las_direcciones_fallidas(self):
        consulta = Mock(side_effect=RuntimeError(f"Proveedor privado {DIRECCION}; key={CLAVE}"))
        with (
            patch.object(geocoder, "Nominatim", return_value=SimpleNamespace(geocode=consulta)),
            patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": ""}),
            capturar_salidas() as capturas,
        ):
            coordenadas, fallos = geocoder.Geocodificador().obtener_coordenadas([DIRECCION])
        self.assertEqual(coordenadas, {})
        self.assertEqual(fallos, [DIRECCION])
        self.comprobar_sin_datos_privados(capturas, (DIRECCION, CLAVE, "Proveedor privado"))

    def test_geocodificacion_reintentos_y_fallback_no_filtran_datos(self):
        direcciones = [DIRECCION + sufijo for sufijo in ("_OK", "_GOOGLE", "_FALLO")]
        llamadas = Counter()

        def nominatim_falso(direccion):
            llamadas[direccion] += 1
            logging.getLogger("geopy").debug("Consulta privada %s", direccion)
            if direccion == direcciones[0]:
                return SimpleNamespace(longitude=1.0, latitude=2.0)
            if direccion == direcciones[1]:
                return None
            raise GeocoderServiceError(f"{direccion}; URL privada; token={CLAVE}")

        def google_falso(url, *, params, timeout):
            logger = logging.getLogger("urllib3.connectionpool")
            logger.debug("GET %s %r", url, params)
            logger.warning("Reintento privado %r", params, exc_info=True)
            if params["address"] == direcciones[1]:
                return Mock(json=lambda: {
                    "status": "OK", "results": [{"geometry": {"location": {"lng": 3.0, "lat": 4.0}}}],
                })
            raise requests.RequestException(f"{DIRECCION}; {CLAVE}; SQL con datos privados")

        limitador_original = geocoder.RateLimiter

        def sin_esperas(funcion, **opciones):
            return limitador_original(
                funcion, min_delay_seconds=0, error_wait_seconds=0,
                max_retries=opciones["max_retries"],
            )

        with (
            patch.object(geocoder, "Nominatim", return_value=SimpleNamespace(geocode=nominatim_falso)),
            patch.object(geocoder, "RateLimiter", side_effect=sin_esperas),
            patch.object(geocoder.requests, "get", side_effect=google_falso) as peticiones,
            patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": CLAVE}),
            capturar_salidas() as capturas,
        ):
            geo = geocoder.Geocodificador()
            coordenadas, fallos = geo.obtener_coordenadas(direcciones)

        texto = self.comprobar_sin_datos_privados(capturas, (DIRECCION, CLAVE, "SQL con datos privados"))
        self.assertIn("Geocodificacion: 2/3 exitosas", texto)
        self.assertIn("1 direcciones rescatadas", texto)
        self.assertIn("Incidencia del proveedor de geocodificación", texto)
        self.assertNotIn("Traceback", texto)
        self.assertEqual(coordenadas, {direcciones[0]: (1.0, 2.0), direcciones[1]: (3.0, 4.0)})
        self.assertEqual(fallos, [direcciones[2]])
        self.assertEqual(llamadas[direcciones[2]], 4)  # Primer intento + tres reintentos.
        self.assertEqual(peticiones.call_count, 2)

        # La política del adaptador no silencia usos de geopy ajenos a él.
        with capturar_salidas() as fuera_del_adaptador:
            logging.getLogger("geopy").warning("Aviso externo sin datos personales")
        self.assertIn("Aviso externo sin datos personales", fuera_del_adaptador[2].getvalue())

    def test_cli_legado_muestra_agregados_sin_nombres_ni_direcciones(self):
        import main as cli

        def cargar_trabajadores(gestor, _ruta):
            gestor.cargar_trabajador(TRABAJADOR, [("07:13", "15:27")])

        def cargar_usuarios(gestor, _ruta):
            for sufijo in ("_OK", "_FALLO"):
                gestor.cargar_usuario_semanal(
                    USUARIO + sufijo, DIRECCION + sufijo,
                    [{"dia": "lunes", "hora": "08:19", "duracion": 30}],
                    trabajadores_fijos=[TRABAJADOR], restriccion="hard",
                )

        class OptimizadorSinAsignaciones:
            def __init__(self, _matriz, tareas, _trabajadores, **_opciones):
                self.omitidas_dia = list(tareas)

            def resolver(self):
                return {}

        geo_falso = SimpleNamespace(obtener_coordenadas=lambda _direcciones: (
            {cli.SEDE_CENTRAL: (0.0, 0.0), DIRECCION + "_OK": (1.0, 1.0)},
            [DIRECCION + "_FALLO"],
        ))
        with (
            patch.object(cli, "load_environment") as cargar_entorno,
            patch.object(cli, "cargar_trabajadores_desde_csv", side_effect=cargar_trabajadores),
            patch.object(cli, "cargar_usuarios_desde_csv", side_effect=cargar_usuarios),
            patch.object(cli, "cargar_preferencias_persistidas", return_value={}),
            patch.object(cli, "guardar_preferencias_persistidas"),
            patch.object(cli, "crear_pdf_horarios"),
            patch.object(cli, "Geocodificador", return_value=geo_falso),
            patch.object(cli, "MotorOSRM") as motor,
            patch.object(cli, "OptimizadorRutas", OptimizadorSinAsignaciones),
            patch.object(cli, "CONTINUIDAD_ACTIVA", False),
            capturar_salidas() as capturas,
        ):
            motor.return_value.calcular_matriz_tiempos.return_value = [[0, 60], [60, 0]]
            cli.main()

        cargar_entorno.assert_called_once_with()
        texto = self.comprobar_sin_datos_privados(
            capturas, (USUARIO, TRABAJADOR, DIRECCION, "07:13", "15:27", "08:19")
        )
        self.assertIn("1 visitas NO pudieron asignarse", texto)
        self.assertIn("1 direcciones requieren corregir", texto)


class ErroresHttpPrivadosTests(unittest.IsolatedAsyncioTestCase):
    async def test_error_runtime_no_expone_proveedor_sql_ni_traza(self):
        error = RuntimeError(f"Proveedor privado {DIRECCION}; key={CLAVE}")
        error.__cause__ = RuntimeError(f"SQL parámetros nombre={USUARIO}")
        with (
            patch.object(optimizacion.proyecto_service, "obtener_proyecto_o_404"),
            patch.object(optimizacion.optimizacion_service, "ejecutar_optimizacion", side_effect=error),
            capturar_salidas() as capturas,
        ):
            with self.assertRaises(HTTPException) as capturado:
                await optimizacion.lanzar_optimizacion("PROYECTO_DEMO", ParametrosOptimizacionRequest(), request=request_with_runner())

        self.assertEqual(capturado.exception.status_code, 500)
        self.assertEqual(
            capturado.exception.detail,
            "No se pudo completar la planificación. Inténtalo de nuevo más tarde.",
        )
        self.assertTrue(capturado.exception.__suppress_context__)
        texto = "\n".join(captura.getvalue() for captura in capturas)
        self.assertIn("tipo=RuntimeError", texto)
        for privado in (USUARIO, DIRECCION, CLAVE, "SQL parámetros", "Traceback"):
            self.assertNotIn(privado, texto)

    async def test_validacion_controlada_422_y_proyecto_inexistente_404_se_conservan(self):
        mensaje = "El proyecto no tiene trabajadores."
        with (
            patch.object(optimizacion.proyecto_service, "obtener_proyecto_o_404"),
            patch.object(optimizacion.optimizacion_service, "ejecutar_optimizacion", side_effect=ValueError(mensaje)),
        ):
            with self.assertRaises(HTTPException) as error:
                await optimizacion.lanzar_optimizacion("PROYECTO_DEMO", ParametrosOptimizacionRequest(), request=request_with_runner())
        self.assertEqual((error.exception.status_code, error.exception.detail), (422, mensaje))

        with patch.object(
            optimizacion.optimizacion_service, "ejecutar_optimizacion",
            side_effect=optimizacion.proyecto_service.ProyectoNoEncontrado("Proyecto no encontrado."),
        ):
            with self.assertRaises(HTTPException) as error:
                await optimizacion.lanzar_optimizacion("PROYECTO_DEMO", ParametrosOptimizacionRequest(), request=request_with_runner())
        self.assertEqual(error.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()

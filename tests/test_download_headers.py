"""Descargas PDF con nombres sintéticos, sin base de datos ni servicios externos."""

import os
import re
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import unquote


APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app"))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

# Importar el router no necesita la configuración local ni abrir conexiones.
with patch.dict(os.environ, {
    "PYTHON_DOTENV_DISABLED": "1", "DATABASE_URL": "sqlite+pysqlite:///:memory:",
}):
    from api.routers import optimizacion
from fastapi.responses import Response
from schemas.optimizacion import ParametrosOptimizacionRequest


def nombres_descarga(cabecera):
    coincidencia = re.fullmatch(r'attachment; filename="([^"]+)"; filename\*=UTF-8\'\'(.+)', cabecera)
    if not coincidencia:
        raise AssertionError(f"Content-Disposition inválido: {cabecera!r}")
    return coincidencia[1], unquote(coincidencia[2], encoding="utf-8", errors="strict")


class CabeceraDescargaTests(unittest.TestCase):
    def test_nombre_unicode_y_fallback_ascii(self):
        nombre = "planificación_Atención_domiciliaria_🚀.pdf"
        cabecera = optimizacion._content_disposition_pdf(nombre)
        ascii_nombre, unicode_nombre = nombres_descarga(cabecera)

        self.assertEqual(unicode_nombre, nombre)
        self.assertTrue(ascii_nombre.isascii())
        self.assertIn("planificacion_Atencion_domiciliaria", ascii_nombre)
        self.assertTrue(cabecera.isascii())
        # Starlette codifica las cabeceras a latin-1; antes fallaba con el emoji.
        respuesta = Response(b"%PDF-sintetico", headers={"Content-Disposition": cabecera})
        self.assertEqual(respuesta.headers["content-disposition"], cabecera)

    def test_controles_rutas_y_comillas_no_crean_cabeceras(self):
        cabecera = optimizacion._content_disposition_pdf(
            '../carpeta\\nombre";\r\nX-Inyectada: valor\x00\u202e.pdf'
        )
        ascii_nombre, unicode_nombre = nombres_descarga(cabecera)
        self.assertTrue(cabecera.isascii())
        for nombre in (ascii_nombre, unicode_nombre):
            self.assertNotRegex(nombre, r'[\r\n\x00<>:"/\\|?*]')
            self.assertNotIn("\u202e", nombre)
            self.assertFalse(nombre.startswith("."))
        respuesta = Response(headers={"Content-Disposition": cabecera})
        self.assertNotIn("x-inyectada", respuesta.headers)

    def test_limite_en_bytes_unicode_y_extension(self):
        # La descomposición NFKD de Ⅷ expande tres bytes a cuatro letras ASCII.
        for original in ("á🚀" * 400 + ".PDF", "Ⅷ" * 400 + ".pdf"):
            with self.subTest(original=original[:8]):
                cabecera = optimizacion._content_disposition_pdf(original)
                for nombre in nombres_descarga(cabecera):
                    self.assertLessEqual(len(nombre.encode("utf-8")), 180)
                    self.assertTrue(nombre.endswith(".pdf"))

    def test_nombres_vacios_o_sin_ascii_tienen_fallback(self):
        for nombre in ("", "...", "\r\n\x00", "🚀.pdf"):
            with self.subTest(nombre=nombre):
                ascii_nombre, unicode_nombre = nombres_descarga(
                    optimizacion._content_disposition_pdf(nombre)
                )
                self.assertEqual(ascii_nombre, "planificacion.pdf")
                self.assertTrue(unicode_nombre.endswith(".pdf"))


class RespuestaOptimizacionTests(unittest.IsolatedAsyncioTestCase):
    async def test_endpoint_descarga_proyecto_con_nombre_unicode(self):
        contenido = b"%PDF-prueba-sintetica"
        async def run_job(project_id, parameters):
            return optimizacion.optimizacion_service.ejecutar_optimizacion(None, project_id, parameters)
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            planning_jobs=SimpleNamespace(run_planning_job=run_job))))
        with (
            patch.object(optimizacion.proyecto_service, "obtener_proyecto_o_404"),
            patch.object(
                optimizacion.optimizacion_service, "ejecutar_optimizacion",
                return_value=(contenido, "planificación_Atención_🚀.pdf"),
            ),
        ):
            respuesta = await optimizacion.lanzar_optimizacion(
                "proyecto-sintetico", ParametrosOptimizacionRequest(), request=request
            )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.media_type, "application/pdf")
        self.assertEqual(respuesta.body, contenido)
        self.assertEqual(
            nombres_descarga(respuesta.headers["content-disposition"])[1],
            "planificación_Atención_🚀.pdf",
        )


if __name__ == "__main__":
    unittest.main()

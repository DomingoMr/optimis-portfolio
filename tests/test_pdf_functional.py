"""Regresiones de agenda PDF: texto completo, Unicode y límites físicos de página."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pypdf import PdfReader


APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app"))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)
from utils import pdf_generator


class PdfAgendaTests(unittest.TestCase):
    def generar_agenda(self, calendario):
        colocaciones = []

        class PDFConMedidas(pdf_generator.GeneradorPDF):
            def cell(self, w=None, h=None, text="", *args, **kwargs):
                # Comprobar tanto la caja como el ancho real de la cadena dibujada.
                # Las mediciones dry_run de multi_cell no generan estas celdas.
                colocaciones.append((
                    self.page_no(), self.get_x(), self.get_y(), w, h,
                    self.w, self.h, self.get_string_width(text), self.c_margin,
                ))
                return super().cell(w, h, text, *args, **kwargs)

        with TemporaryDirectory(prefix="optimis-pdf-test-") as directorio:
            destino = Path(directorio) / "agenda_sintetica.pdf"
            with patch.object(pdf_generator, "GeneradorPDF", PDFConMedidas):
                pdf_generator.crear_pdf_horarios(calendario, str(destino))
            lector = PdfReader(destino)
            textos = [pagina.extract_text() for pagina in lector.pages]
        return textos, colocaciones

    def comprobar_limites(self, colocaciones):
        self.assertTrue(colocaciones)
        for pagina, x, y, ancho, alto, ancho_pagina, alto_pagina, texto_w, margen in colocaciones:
            with self.subTest(pagina=pagina, x=x, y=y):
                self.assertGreaterEqual(x, 8 - 1e-6)
                self.assertGreaterEqual(y, 8 - 1e-6)
                self.assertLessEqual(x + ancho, ancho_pagina - 8 + 1e-6)
                self.assertLessEqual(y + alto, alto_pagina - 8 + 1e-6)
                self.assertLessEqual(texto_w, ancho - 2 * margen + 1e-6)

    def test_textos_largos_continuan_sin_perder_visitas_ni_salir_de_pagina(self):
        nombre = "María " + "Álvarez de la Peña " * 11 + "FINAL_NOMBRE"
        # El lunes obliga a envolver una única línea; el martes, a continuar
        # muchos saltos explícitos. Ambos deben conservar su último elemento.
        lunes = " ".join(
            f"VISITA_LUN_{i:03d} Atención en calle de la Constitución, número {i}; "
            "observación sintética para comprobar la planificación completa."
            for i in range(50)
        )
        martes = "\n".join(f"VISITA_MAR_{i:03d} 09:00 — 09:30" for i in range(95))
        paginas, colocaciones = self.generar_agenda({nombre: {"lunes": lunes, "martes": martes}})
        texto = "\n".join(paginas)

        self.assertGreater(len(paginas), 1)
        for dia, cantidad in (("LUN", 50), ("MAR", 95)):
            for i in range(cantidad):
                self.assertEqual(texto.count(f"VISITA_{dia}_{i:03d}"), 1)
        for pagina in paginas:
            self.assertIn(nombre, " ".join(pagina.split()))
            self.assertIn("Lunes", pagina)
            self.assertIn("Viernes", pagina)
        self.assertIn("Constitución", texto)
        self.assertIn("09:00 — 09:30", texto)
        self.assertNotIn("...", texto)
        self.comprobar_limites(colocaciones)

    def test_palabra_sin_espacios_se_conserva_completa(self):
        texto_original = "Á" * 1200 + "FINAL_UNICO"
        paginas, colocaciones = self.generar_agenda({"Íñigo Muñoz": {"lunes": texto_original}})
        texto_extraido = "".join("".join(paginas).split())
        self.assertIn(texto_original, texto_extraido)
        self.comprobar_limites(colocaciones)

    def test_agenda_corta_mantiene_una_pagina_por_trabajador(self):
        paginas, colocaciones = self.generar_agenda({
            "Íñigo Muñoz": {"lunes": "09:00 — 10:00 Atención domiciliaria"},
            "Begoña Pérez": {},
        })
        self.assertEqual(len(paginas), 2)
        self.assertIn("Íñigo Muñoz", paginas[0])
        self.assertIn("Begoña Pérez", paginas[1])
        self.assertIn("Dia Libre / Sin asignaciones", paginas[1])
        self.comprobar_limites(colocaciones)


class PdfMetricasTests(unittest.TestCase):
    def test_leyenda_asistencia_refleja_los_totales_de_cada_planificacion(self):
        casos = (
            ({"minutos_asistencia": 180, "porcentaje_asistencia": 23.1}, "Asistencia: 23.1% (3h 0m)"),
            ({"minutos_asistencia": 60, "porcentaje_asistencia": 10.0}, "Asistencia: 10.0% (1h 0m)"),
        )
        for totales, leyenda_esperada in casos:
            with self.subTest(totales=totales), TemporaryDirectory(prefix="optimis-metricas-test-") as directorio:
                destino = Path(directorio) / "metricas_sinteticas.pdf"
                pdf_generator.crear_pdf_horarios(
                    {}, str(destino),
                    {"resumen_dias": {}, "metricas_comerciales": {"totales": totales}},
                )
                lector = PdfReader(destino)
                texto = "\n".join(pagina.extract_text() for pagina in lector.pages)

                self.assertIn(leyenda_esperada, texto)
                for _, otra_leyenda in casos:
                    if otra_leyenda != leyenda_esperada:
                        self.assertNotIn(otra_leyenda, texto)
                self.assertNotIn("46.7% (478h 45m)", texto)
                self.assertNotIn("478h 45m", texto)


class PdfAssetsTests(unittest.TestCase):
    def test_fuentes_y_licencia_coinciden_con_el_manifiesto(self):
        fuentes = Path(APP_DIR) / "assets" / "fonts"
        manifiesto = dict(
            (nombre, digest)
            for digest, nombre in (
                linea.split() for linea in (fuentes / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
            )
        )
        self.assertEqual(set(manifiesto), {"DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "LICENSE_DEJAVU"})
        for nombre, digest in manifiesto.items():
            with self.subTest(archivo=nombre):
                self.assertEqual(hashlib.sha256((fuentes / nombre).read_bytes()).hexdigest(), digest)
        licencia = (fuentes / "LICENSE_DEJAVU").read_text(encoding="utf-8")
        for aviso in ("Bitstream Vera Fonts Copyright", "Arev Fonts Copyright", "DejaVu changes are in public domain"):
            self.assertIn(aviso, licencia)

    def test_pdf_offline_solo_con_recursos_del_repositorio_y_desde_otro_directorio(self):
        # Copia mínima sin app/utils/*.ttf, fuentes del sistema ni datos locales.
        # El subproceso evita reutilizar módulos o rutas ya importados en la suite.
        with TemporaryDirectory(prefix="optimis-pdf-clean-") as directorio:
            raiz = Path(directorio)
            app_copia = raiz / "app"
            utilidades = app_copia / "utils"
            utilidades.mkdir(parents=True)
            (utilidades / "__init__.py").write_text("", encoding="utf-8")
            shutil.copyfile(Path(pdf_generator.__file__), utilidades / "pdf_generator.py")
            shutil.copytree(Path(APP_DIR) / "assets" / "fonts", app_copia / "assets" / "fonts")
            cwd = raiz / "otro_directorio"
            cwd.mkdir()
            entorno = {nombre: os.environ[nombre] for nombre in ("PATH", "SYSTEMROOT", "WINDIR", "LANG") if nombre in os.environ}
            entorno.update({
                "PYTHONPATH": str(app_copia), "PYTHONDONTWRITEBYTECODE": "1", "PYTHON_DOTENV_DISABLED": "1",
            })
            codigo = """
from unittest.mock import patch
from pypdf import PdfReader
from utils.pdf_generator import crear_pdf_horarios
with patch('socket.socket', side_effect=AssertionError('El PDF no debe acceder a la red')):
    crear_pdf_horarios({'Íñigo Álvarez': {'lunes': 'Atención domiciliaria — planificación completa'}}, 'informe.pdf')
texto = ' '.join(PdfReader('informe.pdf').pages[0].extract_text().split())
assert 'Íñigo Álvarez' in texto
assert 'Atención domiciliaria —' in texto
assert 'planificación completa' in texto
"""
            resultado = subprocess.run(
                [sys.executable, "-c", codigo], cwd=cwd, env=entorno,
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(resultado.returncode, 0, resultado.stderr)


if __name__ == "__main__":
    unittest.main()

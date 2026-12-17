"""El adaptador no entrega matrices inválidas al callback nativo de OR-Tools."""

import sys
import os
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from core.osrm_api import MotorOSRM


COORDINATES = [(-3.7, 40.4), (-3.701, 40.401)]


class OSRMContractTests(unittest.TestCase):
    def calculate(self, payload):
        response = Mock()
        response.status_code = 200
        response.json.return_value = payload
        with patch("core.osrm_api.requests.get", return_value=response):
            return MotorOSRM().calcular_matriz_tiempos(COORDINATES)

    def test_matriz_valida_con_segundos_enteros_y_decimales(self):
        matrix = [[0, 90.5], [120, 0.0]]
        self.assertEqual(self.calculate({"code": "Ok", "durations": matrix}), matrix)

    def test_perfiles_y_url_se_conservan(self):
        for mode, profile in [("walking", "foot"), ("driving", "driving")]:
            response = Mock()
            response.status_code = 200
            response.json.return_value = {"code": "Ok", "durations": [[0]]}
            with self.subTest(mode=mode), patch("core.osrm_api.requests.get", return_value=response) as get:
                self.assertEqual(MotorOSRM(mode, timeout=7).calcular_matriz_tiempos([(0, 0)]), [[0]])
                get.assert_called_once_with(
                    f"http://127.0.0.1:5001/table/v1/{profile}/0,0?annotations=duration", timeout=7, allow_redirects=False)

    def test_coordenadas_invalidas_se_rechazan_antes_de_enviar_la_peticion(self):
        invalid = [
            None, [], {}, "0,0", [(0,)], [(0, 0, 0)], [None], ["0,0"],
            [("0", 0)], [(True, 0)], [(0, False)], [(float("nan"), 0)],
            [(0, float("inf"))], [(181, 0)], [(0, -91)], [(10**1000, 0)],
        ]
        with patch("core.osrm_api.requests.get") as get:
            for value in invalid:
                with self.subTest(value_type=type(value).__name__), self.assertRaises(ValueError):
                    MotorOSRM().calcular_matriz_tiempos(value)
            get.assert_not_called()

    def test_limites_geograficos_son_validos(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {"code": "Ok", "durations": [[0, 10], [10, 0]]}
        with patch("core.osrm_api.requests.get", return_value=response):
            self.assertEqual(MotorOSRM().calcular_matriz_tiempos([(-180, -90), (180, 90)]),
                             [[0, 10], [10, 0]])

    def test_error_de_codigo_osrm_no_se_trata_como_matriz_valida(self):
        for code in (None, "NoTable", "InvalidQuery", "Error", True):
            with self.subTest(code=code), self.assertRaisesRegex(RuntimeError, "matriz válida"):
                self.calculate({"code": code, "durations": [[0, 10], [10, 0]]})

    def test_json_invalido_y_respuestas_no_objeto(self):
        response = Mock()
        response.status_code = 200
        response.json.side_effect = ValueError("invalid json")
        with patch("core.osrm_api.requests.get", return_value=response), self.assertRaisesRegex(RuntimeError, "JSON inválido"):
            MotorOSRM().calcular_matriz_tiempos(COORDINATES)
        for payload in (None, [], "error", 3):
            with self.subTest(payload=payload), self.assertRaisesRegex(RuntimeError, "objeto JSON"):
                self.calculate(payload)

    def test_dimensiones_y_forma_cuadrada_obligatorias(self):
        for matrix in (None, [], "matrix", [[0]], [[0, 1], [1]],
                       [[0, 1], [1, 0], [1, 0]], [[0, 1], None], [[0, 1], "10"],
                       [[0, 1, 2], [1, 0, 2]]):
            with self.subTest(matrix=matrix), self.assertRaises(RuntimeError):
                self.calculate({"code": "Ok", "durations": matrix})

    def test_duracion_imposible_no_se_sustituye_por_cero(self):
        for value in (None, "20", {}, [], True, False, -1, float("nan"),
                      float("inf"), -float("inf"), 10**1000):
            with self.subTest(value_type=type(value).__name__), self.assertRaisesRegex(RuntimeError, "duración"):
                self.calculate({"code": "Ok", "durations": [[0, value], [10, 0]]})

    def test_timeout_y_error_http_tienen_error_controlado(self):
        with patch("core.osrm_api.requests.get", side_effect=requests.Timeout("timeout")), self.assertRaisesRegex(RuntimeError, "servicio de rutas"):
            MotorOSRM().calcular_matriz_tiempos(COORDINATES)
        response = Mock()
        response.status_code = 200
        response.raise_for_status.side_effect = requests.HTTPError("503")
        with patch("core.osrm_api.requests.get", return_value=response), self.assertRaisesRegex(RuntimeError, "servicio de rutas"):
            MotorOSRM().calcular_matriz_tiempos(COORDINATES)

    def test_servidor_configurable_para_servicios_en_contenedores(self):
        with patch.dict(os.environ, {"OSRM_BASE_URL": "http://osrm:5000/"}):
            self.assertEqual(MotorOSRM("driving").base_url, "http://osrm:5000/table/v1/driving/")
        for invalid in ("", "file:///etc/passwd", "http://user:password@osrm:5000", "http://osrm/path",
                        "http://osrm:99999", "http://osrm?key=private", "https://osrm#fragment",
                        "http://osrm bad:5000", "\r\nhttp://osrm:5000"):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                MotorOSRM(base_url=invalid)

    def test_no_se_siguen_redirecciones_del_servidor_de_rutas(self):
        response = Mock(status_code=302)
        with patch("core.osrm_api.requests.get", return_value=response) as get:
            with self.assertRaisesRegex(RuntimeError, "redirección"):
                MotorOSRM(base_url="http://osrm:5000").calcular_matriz_tiempos([(0, 0)])
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_entero_json_enorme_se_rechaza_sin_conversion_float(self):
        with self.assertRaisesRegex(RuntimeError, "int64"):
            self.calculate({"code": "Ok", "durations": [[0, 10**400], [10, 0]]})
        with patch("core.osrm_api.requests.get") as get, self.assertRaisesRegex(ValueError, "rango"):
            MotorOSRM().calcular_matriz_tiempos([(10**400, 0)])
        get.assert_not_called()

    def test_float_finito_enorme_se_rechaza_pero_ruta_larga_representable_se_conserva(self):
        with self.assertRaisesRegex(RuntimeError, "int64"):
            self.calculate({"code": "Ok", "durations": [[0, 1e308], [10, 0]]})
        # Este límite técnico no impone un máximo arbitrario de horas o días.
        for seconds in (10**14, 1e14, 60 * ((2**63 - 1) - 1440 - 4096)):
            matrix = [[0, seconds], [10, 0]]
            with self.subTest(seconds=seconds):
                self.assertEqual(self.calculate({"code": "Ok", "durations": matrix}), matrix)


if __name__ == "__main__":
    unittest.main()

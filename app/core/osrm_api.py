import math
import os
from numbers import Integral, Real
from urllib.parse import urlsplit

import requests


class MotorOSRM:
    # El callback añade servicio a ceil(segundos / 60) y devuelve un int64.
    # Reservar el máximo servicio de un día; no es un límite de negocio de ruta.
    _MAX_MINUTOS_VIAJE = (2**63 - 1) - 1440

    MODOS_VALIDOS = {
        "walking": "foot",
        "driving": "driving",
    }

    def __init__(self, modo_ruta: str = "walking", timeout: int = 20, base_url: str | None = None):
        modo_normalizado = (modo_ruta or "walking").strip().lower()
        if modo_normalizado not in self.MODOS_VALIDOS:
            raise ValueError(
                f"Modo de ruta no válido: '{modo_ruta}'. Usa 'walking' o 'driving'."
            )

        self.modo_ruta = modo_normalizado
        self.perfil_osrm = self.MODOS_VALIDOS[modo_normalizado]
        root_url = base_url if base_url is not None else os.environ.get("OSRM_BASE_URL", "http://127.0.0.1:5001")
        try:
            parsed = urlsplit(root_url)
            valid = (parsed.scheme in {"http", "https"} and bool(parsed.hostname) and root_url.isascii()
                     and not any(character.isspace() or ord(character) < 32 or ord(character) == 127 for character in root_url)
                     and parsed.path in {"", "/"} and not parsed.username and not parsed.password
                     and not parsed.query and not parsed.fragment and "*" not in root_url
                     and (parsed.port is None or 1 <= parsed.port <= 65535))
        except (ValueError, TypeError):
            valid = False
        if not valid:
            raise ValueError("OSRM_BASE_URL requiere una raíz HTTP(S) válida, sin rutas ni credenciales.")
        self.base_url = f"{root_url.rstrip('/')}/table/v1/{self.perfil_osrm}/"
        self.timeout = timeout

    def calcular_matriz_tiempos(self, lista_coordenadas):
        """
        Recibe una lista de tuplas de (longitud, latitud).
        Llama a la API Table de OSRM y devuelve una matriz bidimensional con los
        tiempos de viaje en segundos entre todos los puntos.
        """
        if not isinstance(lista_coordenadas, (list, tuple)) or not lista_coordenadas:
            raise ValueError("Las coordenadas deben ser una lista no vacía de pares (longitud, latitud).")
        for indice, coordenada in enumerate(lista_coordenadas):
            if not isinstance(coordenada, (list, tuple)) or len(coordenada) != 2:
                raise ValueError(f"La coordenada {indice} debe contener longitud y latitud.")
            longitud, latitud = coordenada
            if not self._numero_finito(longitud) or not self._numero_finito(latitud):
                raise ValueError(f"La coordenada {indice} debe contener números finitos, sin booleanos.")
            if not -180 <= longitud <= 180 or not -90 <= latitud <= 90:
                raise ValueError(f"La coordenada {indice} está fuera del rango de longitud/latitud.")

        coordenadas_str = ";".join([f"{lon},{lat}" for lon, lat in lista_coordenadas])
        url = f"{self.base_url}{coordenadas_str}?annotations=duration"

        etiqueta = "a pie" if self.modo_ruta == "walking" else "en coche"
        print(f"Llamando al motor OSRM para calcular la matriz de tiempos {etiqueta}...")
        try:
            respuesta = requests.get(url, timeout=self.timeout, allow_redirects=False)
            respuesta.raise_for_status()
        except requests.RequestException as exc:
            raise RuntimeError("No se pudo consultar el servicio de rutas.") from None

        if 300 <= respuesta.status_code < 400:
            raise RuntimeError("El servicio de rutas devolvió una redirección no admitida.")

        try:
            datos = respuesta.json()
        except ValueError as exc:
            raise RuntimeError("OSRM respondió con un JSON inválido.") from None
        if not isinstance(datos, dict):
            raise RuntimeError("OSRM debe responder con un objeto JSON.")
        if datos.get("code") != "Ok":
            raise RuntimeError("OSRM no pudo calcular una matriz válida.")
        matriz = datos.get("durations")
        cantidad = len(lista_coordenadas)
        if not isinstance(matriz, list) or len(matriz) != cantidad:
            raise RuntimeError("OSRM debe devolver una matriz 'durations' cuadrada con una fila por coordenada.")
        for fila in matriz:
            if not isinstance(fila, list) or len(fila) != cantidad:
                raise RuntimeError("La matriz 'durations' de OSRM tiene filas con un tamaño incorrecto.")
            for duracion in fila:
                if not self._numero_finito(duracion) or duracion < 0:
                    raise RuntimeError(
                        "OSRM devolvió una duración nula, no numérica, negativa o no finita; "
                        "no se puede construir una ruta válida."
                    )
                if not self._duracion_representable(duracion):
                    raise RuntimeError("La duración de OSRM excede el rango int64 del callback del planificador.")
        return matriz

    @staticmethod
    def _numero_finito(valor) -> bool:
        if isinstance(valor, bool) or not isinstance(valor, Real):
            return False
        # Los enteros de Python siempre son finitos; convertir un JSON con un
        # entero enorme a float solo para comprobarlo podría desbordar.
        if isinstance(valor, Integral):
            return True
        try:
            return math.isfinite(valor)
        except OverflowError:
            return False

    @classmethod
    def _duracion_representable(cls, segundos) -> bool:
        if isinstance(segundos, Integral):
            # Comprobar con aritmética exacta antes de la división flotante que
            # realiza el callback. Así un entero arbitrariamente grande no
            # alcanza una conversión a float que pueda generar OverflowError.
            if (int(segundos) + 59) // 60 > cls._MAX_MINUTOS_VIAJE:
                return False
        # También comprobar el cálculo efectivo del callback: cerca del límite
        # int64 el redondeo de float puede elevar un entero matemáticamente válido.
        return math.ceil(segundos / 60) <= cls._MAX_MINUTOS_VIAJE

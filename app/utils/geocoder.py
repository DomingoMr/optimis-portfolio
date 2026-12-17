# Archivo: app/utils/geocoder.py

from contextlib import contextmanager
from contextvars import ContextVar
import logging
import os
import sys

import requests
from geopy.geocoders import Nominatim
from geopy.extra.rate_limiter import RateLimiter


_CONSULTA_PRIVADA = ContextVar("optimis_consulta_geocodificacion", default=False)


class _FiltroLogsGeocodificacion(logging.Filter):
    """Oculta consultas y trazas solo durante las llamadas de este adaptador.

    geopy incluye direcciones en los reintentos y urllib3 puede registrar URLs
    con la clave de Google. El contexto es local al hilo/tarea: los registros de
    esas librerías fuera de nuestras consultas no se modifican.
    """

    def filter(self, registro):
        if not _CONSULTA_PRIVADA.get():
            return True
        if registro.levelno < logging.WARNING:
            return False
        registro.msg = "Incidencia del proveedor de geocodificación; detalle omitido por privacidad."
        registro.args = ()
        registro.exc_info = None
        registro.exc_text = None
        registro.stack_info = None
        return True


for _nombre_logger in ("geopy", "urllib3.connectionpool", "urllib3.util.retry"):
    logging.getLogger(_nombre_logger).addFilter(_FiltroLogsGeocodificacion())


@contextmanager
def _consulta_con_logs_privados():
    token = _CONSULTA_PRIVADA.set(True)
    try:
        yield
    finally:
        _CONSULTA_PRIVADA.reset(token)


class Geocodificador:
    def __init__(self):
        self.geolocator = Nominatim(user_agent="optimas_rutas_app", timeout=10)
        self._geocode_limitado = RateLimiter(self.geolocator.geocode, min_delay_seconds=1.5, max_retries=3)
        # La carga de configuración corresponde al punto de entrada API/CLI.
        self.google_api_key = os.environ.get("GOOGLE_MAPS_API_KEY")

    def geocode(self, direccion):
        with _consulta_con_logs_privados():
            return self._geocode_limitado(direccion)

    def _geocode_with_google(self, direccion):
        """
        Geocodifica usando la API de Google Maps Geocoding.
        Retorna (longitude, latitude) si tiene éxito, None en caso contrario.
        """
        if not self.google_api_key:
            return None
            
        url = "https://maps.googleapis.com/maps/api/geocode/json"
        params = {
            "address": direccion,
            "key": self.google_api_key
        }
        
        try:
            with _consulta_con_logs_privados():
                response = requests.get(url, params=params, timeout=10)
                data = response.json()
            if data.get("status") == "OK" and data.get("results"):
                location = data["results"][0]["geometry"]["location"]
                return (location["lng"], location["lat"])
        except Exception:
            pass
            
        return None

    def obtener_coordenadas(self, direcciones):
        """
        Geocodifica una lista de direcciones.
        Devuelve (diccionario_coordenadas, lista_de_fallos).
        Muestra solo una línea de progreso en tiempo real.
        """
        diccionario_coordenadas = {}
        fallos = []
        rescates_google = 0
        total = len(direcciones)

        for i, direccion in enumerate(direcciones):
            # Línea de progreso que se sobreescribe en tiempo real
            sys.stdout.write(f"\r  Geocodificando... [{i+1}/{total}]")
            sys.stdout.flush()
            try:
                localizacion = self.geocode(direccion)
                if localizacion:
                    diccionario_coordenadas[direccion] = (localizacion.longitude, localizacion.latitude)
                else:
                    # Intento de rescate con Google Maps
                    google_coords = self._geocode_with_google(direccion)
                    if google_coords:
                        diccionario_coordenadas[direccion] = google_coords
                        rescates_google += 1
                    else:
                        fallos.append(direccion)
            except Exception:
                # Intento de rescate con Google Maps si falla Nominatim (ej. timeout)
                google_coords = self._geocode_with_google(direccion)
                if google_coords:
                    diccionario_coordenadas[direccion] = google_coords
                    rescates_google += 1
                else:
                    fallos.append(direccion)

        # Limpiar la línea de progreso
        sys.stdout.write(f"\r  Geocodificacion: {len(diccionario_coordenadas)}/{total} exitosas" +
                         ("" if not fallos else f", {len(fallos)} fallos") + " " * 20 + "\n")
        sys.stdout.flush()

        if rescates_google:
            print(f"  [INFO] {rescates_google} direcciones rescatadas con Google Maps.")

        if fallos:
            print(f"  [WARNING] {len(fallos)} direcciones no encontradas.")
            if not self.google_api_key:
                print("    (Rescate con Google Maps no configurado.)")

        return diccionario_coordenadas, fallos

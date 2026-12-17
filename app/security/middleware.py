"""Protecciones ASGI antes del parseo y sin incluir entradas en errores o logs."""

import asyncio
import logging

from starlette.responses import JSONResponse

from security.auth import authorized


logger = logging.getLogger("optimis.security")


class SecurityMiddleware:
    def __init__(self, app, settings):
        self.app, self.settings = app, settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def reject(status, message, headers=None):
            await JSONResponse({"detail": message}, status_code=status, headers=headers)(scope, receive, safe_send)

        response_started = False

        async def safe_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                headers = list(message.get("headers", []))
                existing = {key.lower() for key, _value in headers}
                for key, value in [(b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"),
                                   (b"x-frame-options", b"DENY"), (b"referrer-policy", b"no-referrer")]:
                    if key not in existing:
                        headers.append((key, value))
                message = {**message, "headers": headers}
            await send(message)

        # Solo salud es pública. Documentación, cuando se habilita, también requiere token.
        public_health = scope.get("path") == "/" and scope.get("method") in {"GET", "HEAD"}
        if not public_health and not authorized(scope.get("headers", []), self.settings.api_token):
            await reject(401, "Autenticación requerida.", {"WWW-Authenticate": "Bearer"})
            return

        headers = scope.get("headers", [])
        lengths = [value for name, value in headers if name.lower() == b"content-length"]
        if lengths:
            try:
                length = int(lengths[0])
                valid = len(lengths) == 1 and length >= 0
            except ValueError:
                valid = False
            if not valid:
                await reject(400, "Content-Length inválido.")
                return
            if length > self.settings.max_body_bytes:
                await reject(413, "El cuerpo de la petición supera el límite permitido.")
                return

        if scope.get("method") in {"POST", "PUT", "PATCH"}:
            content_types = [value.decode("latin1").split(";", 1)[0].strip().lower()
                             for name, value in headers if name.lower() == b"content-type"]
            if len(content_types) != 1 or not (content_types[0] == "application/json" or content_types[0].endswith("+json")):
                await reject(415, "Se requiere un cuerpo JSON.")
                return
            if any(name.lower() == b"content-encoding" and value.lower() != b"identity" for name, value in headers):
                await reject(415, "No se admiten cuerpos comprimidos.")
                return
            data, size = bytearray(), 0
            deadline = asyncio.get_running_loop().time() + self.settings.body_timeout_seconds
            try:
                while True:
                    remaining = deadline - asyncio.get_running_loop().time()
                    if remaining <= 0:
                        raise TimeoutError
                    message = await asyncio.wait_for(receive(), remaining)
                    if message["type"] == "http.disconnect":
                        return
                    chunk = message.get("body", b"")
                    size += len(chunk)
                    if size > self.settings.max_body_bytes:
                        await reject(413, "El cuerpo de la petición supera el límite permitido.")
                        return
                    data.extend(chunk)
                    if not message.get("more_body", False):
                        break
            except TimeoutError:
                await reject(408, "Se agotó el plazo para recibir el cuerpo.")
                return
            body = bytes(data)
            replayed = False
            actual_receive = receive

            async def replay():
                nonlocal replayed
                if not replayed:
                    replayed = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return await actual_receive()

            receive = replay

        try:
            await self.app(scope, receive, safe_send)
        except Exception as error:
            # SQLAlchemy, validadores o servicios pueden llevar datos/credenciales
            # en str(error), sus parámetros y traceback: no registrarlos.
            logger.error("Error interno de petición (%s)", type(error).__name__)
            if not response_started:
                await reject(500, "Error interno del servicio.")

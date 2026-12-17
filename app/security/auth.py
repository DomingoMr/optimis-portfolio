"""Credencial de operador para una instancia de confianza, sin identidad multiusuario."""

import hmac

from fastapi import HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


operator_scheme = HTTPBearer(auto_error=False, scheme_name="OperatorToken",
                             description="Credencial privada del operador de esta instancia")


def authorized(headers, secret: str) -> bool:
    values = [value for name, value in headers if name.lower() == b"authorization"]
    if len(values) != 1 or len(values[0]) > 512:
        return False
    parts = values[0].split()
    return (len(parts) == 2 and parts[0].lower() == b"bearer"
            and len(parts[1]) <= 128 and hmac.compare_digest(parts[1], secret.encode("ascii")))


async def require_operator(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Security(operator_scheme),
) -> None:
    # El middleware autentica antes de leer el cuerpo. Esta dependencia también
    # documenta el esquema en OpenAPI y protege rutas montadas sin ese middleware.
    if credentials is None or not authorized(request.scope.get("headers", []), request.app.state.settings.api_token):
        raise HTTPException(401, "Autenticación requerida.", headers={"WWW-Authenticate": "Bearer"})

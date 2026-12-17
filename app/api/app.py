"""API privada de operador. El esquema solo se crea con una opción local explícita."""

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from config import Settings
from security.auth import require_operator
from security.middleware import SecurityMiddleware
from security.planning_jobs import PlanningJobRunner


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    from api.routers import optimizacion, proyectos, trabajadores, usuarios
    from db.base import Base
    from db.session import SessionLocal, engine
    from services import optimizacion_service

    @asynccontextmanager
    async def lifespan(application):
        if settings.auto_create_schema:
            Base.metadata.create_all(bind=engine)
        runner = PlanningJobRunner(SessionLocal, optimizacion_service.ejecutar_optimizacion)
        application.state.planning_jobs = runner
        try:
            yield
        finally:
            await runner.shutdown()

    application = FastAPI(
        title="Optimis — API de Planificación de Asistencia Domiciliaria",
        description="API privada de operador para gestionar proyectos y generar planificaciones semanales.",
        version="1.0.0",
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
        lifespan=lifespan,
        debug=False,
    )
    application.state.settings = settings
    for router in (proyectos.router, trabajadores.router, usuarios.router, optimizacion.router):
        application.include_router(router, dependencies=[Depends(require_operator)])

    @application.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError):
        # Los detalles estándar incluyen input y context que pueden contener datos personales.
        errors = [{"loc": item["loc"], "type": item["type"], "msg": "Valor no válido."}
                  for item in error.errors()[:20]]
        return JSONResponse({"detail": errors}, status_code=422)

    @application.get("/", tags=["Health"], summary="Health check", include_in_schema=False)
    def health_check():
        return {"status": "ok", "service": "Optimis API"}

    application.add_middleware(SecurityMiddleware, settings=settings)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Content-Disposition", "Retry-After"],
        max_age=600,
    )
    application.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))
    return application


app = create_app()

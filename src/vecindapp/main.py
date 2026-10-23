"""Punto de entrada de la API.

Se ejecuta con la fábrica para no construir la aplicación al importar::

    uv run uvicorn vecindapp.main:create_app --factory --reload
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from vecindapp.api import ejecutar_modelo, health
from vecindapp.api.errors import register_error_handlers
from vecindapp.core.config import Settings, get_settings
from vecindapp.core.logging_setup import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="VecindApp Seguro API",
        version="0.1.0",
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )

    if settings.cors_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_allowed_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    register_error_handlers(app)
    app.include_router(health.router)
    # El disparador del modelo. Importar este módulo NO carga torch ni los
    # pesos: sólo lanza un proceso aparte cuando llega una petición.
    app.include_router(ejecutar_modelo.router)
    return app

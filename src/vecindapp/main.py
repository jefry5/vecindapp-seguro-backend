"""Punto de entrada de la API.

Se ejecuta con la fábrica para no construir la aplicación al importar::

    uv run uvicorn vecindapp.main:create_app --factory --reload
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from vecindapp.api import ejecutar_modelo, health
from vecindapp.api import v1 as api_v1
from vecindapp.api.errors import API_PREFIX, assign_request_id, register_error_handlers
from vecindapp.core.config import Settings, get_settings
from vecindapp.core.logging_setup import configure_logging
from vecindapp.services.model_import import run_once

logger = logging.getLogger(__name__)


async def _import_model_events(settings: Settings, interval: float) -> None:
    """Importa periódicamente la tabla del modelo, en un hilo aparte.

    La consulta es síncrona; ``to_thread`` evita bloquear el bucle de eventos.
    Un fallo se registra y el ciclo continúa.
    """
    while True:
        try:
            await asyncio.to_thread(run_once, settings)
        except Exception:
            logger.exception("Falló la importación de eventos del modelo")
        await asyncio.sleep(interval)


def _lifespan(settings: Settings) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        task = None
        interval = settings.model_import_interval_seconds
        if interval > 0 and settings.database_url is not None:
            task = asyncio.create_task(_import_model_events(settings, interval))
        yield
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    return lifespan


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="VecindApp Seguro API",
        version="0.1.0",
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
        lifespan=_lifespan(settings),
    )
    app.state.settings = settings

    if settings.cors_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_allowed_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    app.middleware("http")(assign_request_id)

    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(api_v1.router, prefix=API_PREFIX)
    # El disparador del modelo. Importar este módulo NO carga torch ni los
    # pesos: sólo lanza un proceso aparte cuando llega una petición.
    app.include_router(ejecutar_modelo.router)
    return app

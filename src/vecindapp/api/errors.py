"""Manejo de errores.

No existe todavía un contrato de errores acordado, así que se conserva el
formato por defecto de FastAPI (``{"detail": ...}``). Este módulo solo evita
que una excepción no controlada devuelva trazas al cliente.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


async def _unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    # Se registra método y ruta, sin query string, cabeceras ni cuerpo.
    logger.exception("Error no controlado en %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(Exception, _unhandled_exception)

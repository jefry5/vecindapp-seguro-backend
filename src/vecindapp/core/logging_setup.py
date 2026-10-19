"""Configuración inicial de logging.

Regla: nunca registrar credenciales, tokens, cabeceras ``Authorization``,
cuerpos de solicitud, URLs firmadas ni datos personales. Registra
identificadores y resultados, no contenido.
"""

import logging

_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def configure_logging(level: str) -> None:
    logging.basicConfig(level=level, format=_FORMAT, force=True)

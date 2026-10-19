from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    # Solo indica que el proceso atiende solicitudes. No comprueba base de
    # datos, almacenamiento ni modelo: cuando existan, se añadirán aquí
    # comprobaciones reales y explícitas.
    status: Literal["ok"]


@router.get("/health", summary="El proceso de la API responde")
def health() -> HealthResponse:
    return HealthResponse(status="ok")

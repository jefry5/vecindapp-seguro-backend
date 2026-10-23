"""
Disparador del modelo de detección.

Simula lo que en producción será una cámara: algo arranca el análisis y nadie
se queda esperando el resultado. El endpoint lanza el worker como proceso
aparte y responde al instante. El clip acaba en Cloudinary y el evento en
Supabase por su cuenta, a los pocos segundos de cada detección.

POR QUÉ UN PROCESO APARTE
-------------------------
Medido: el modelo ocupa ~600 MB de RAM y satura los 6 núcleos de la máquina de
pruebas. Dentro del proceso de la API, una caída del modelo se llevaría la API
por delante. Con `Popen` cada análisis vive y muere solo.

El arranque en frío cuesta 10,7 s (importar torch, cargar pesos, calentar).
Como nadie espera la respuesta, no importa.

LÍMITE DE CONCURRENCIA
----------------------
Medido con 1, 2 y 3 procesos simultáneos:

    1 proceso   477 MB   1,00x
    2 procesos  954 MB   1,42x más lento cada uno
    3 procesos 1428 MB   1,91x más lento cada uno

La CPU sólo reparte; lo que rompe es la RAM. De ahí el tope.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

# .../src/vecindapp/api/ejecutar_modelo.py -> raíz del repositorio
RAIZ = Path(__file__).resolve().parents[3]
CATALOGO = RAIZ / "videos_cloudinary.json"
LOGS = RAIZ / "logs"
MAX_SIMULTANEOS = int(os.environ.get("VECINDAPP_MAX_ANALISIS", "2"))

router = APIRouter(tags=["modelo"])

# número de vídeo -> datos del proceso en curso
_activos: dict[str, dict] = {}


class VideoDisponible(BaseModel):
    numero: str
    tipo: str | None = None
    url: str | None = None


class ListaVideos(BaseModel):
    total: int
    videos: list[VideoDisponible]


class ProcesoActivo(BaseModel):
    video: str
    pid: int
    segundos: float
    log: str


class Ejecuciones(BaseModel):
    activos: int
    maximo: int
    procesos: list[ProcesoActivo]


class Lanzamiento(BaseModel):
    lanzado: bool
    video: str
    tipo: str | None
    url: str | None
    pid: int
    log: str
    activos: int
    nota: str


def _catalogo() -> dict:
    """Se relee en cada petición: se pueden añadir vídeos sin reiniciar."""
    if not CATALOGO.exists():
        raise HTTPException(500, f"No existe {CATALOGO.name} en la raíz del repositorio")
    try:
        return json.loads(CATALOGO.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(500, f"{CATALOGO.name} no es JSON válido: {exc}") from exc


def _limpiar() -> None:
    """Saca de la lista los procesos que ya terminaron."""
    for numero, info in list(_activos.items()):
        if info["proc"].poll() is not None:
            info["fh"].close()
            _activos.pop(numero)


@router.get("/videos", response_model=ListaVideos, summary="Vídeos que se pueden disparar")
def videos() -> ListaVideos:
    cat = _catalogo()
    return ListaVideos(
        total=len(cat),
        videos=[
            VideoDisponible(numero=n, tipo=v.get("tipo"), url=v.get("url"))
            for n, v in sorted(cat.items(), key=lambda kv: int(kv[0]))
        ],
    )


@router.get("/ejecuciones", response_model=Ejecuciones, summary="Análisis en curso")
def ejecuciones() -> Ejecuciones:
    _limpiar()
    ahora = time.time()
    return Ejecuciones(
        activos=len(_activos),
        maximo=MAX_SIMULTANEOS,
        procesos=[
            ProcesoActivo(
                video=n,
                pid=i["proc"].pid,
                segundos=round(ahora - i["inicio"], 1),
                log=i["log"],
            )
            for n, i in _activos.items()
        ],
    )


@router.post(
    "/ejecutar-modelo/video/{numero}",
    response_model=Lanzamiento,
    status_code=202,
    summary="Dispara el análisis de un vídeo y responde de inmediato",
)
def ejecutar(numero: str, anotado: bool = False) -> Lanzamiento:
    _limpiar()
    cat = _catalogo()

    if numero not in cat:
        raise HTTPException(
            404,
            f"El vídeo {numero} no está en {CATALOGO.name}. "
            f"Disponibles: {', '.join(sorted(cat, key=int))}",
        )
    if numero in _activos:
        raise HTTPException(409, f"El vídeo {numero} ya se está analizando")
    if len(_activos) >= MAX_SIMULTANEOS:
        raise HTTPException(
            409,
            f"Ya hay {len(_activos)} análisis en curso (tope {MAX_SIMULTANEOS}). "
            f"Cada uno ocupa ~600 MB. Espera a que termine alguno.",
        )

    LOGS.mkdir(exist_ok=True)
    marca = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    log = LOGS / f"video{numero}_{marca}.log"

    orden = [sys.executable, "-m", "vecindapp.inference.analizar", "--video", numero]
    if not anotado:
        orden.append("--sin-video")

    # El worker se ejecuta como módulo del paquete. `PYTHONPATH` apunta a
    # `src/` para que `vecindapp` sea importable sin instalar el paquete.
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = str(RAIZ / "src") + os.pathsep + entorno.get("PYTHONPATH", "")

    # El log deja rastro: sin él, "no hay evento" y "el modelo se cayó" se
    # parecen demasiado.
    fh = open(log, "w", encoding="utf-8")
    proc = subprocess.Popen(orden, cwd=RAIZ, env=entorno, stdout=fh, stderr=subprocess.STDOUT)

    _activos[numero] = {"proc": proc, "inicio": time.time(), "log": log.name, "fh": fh}

    return Lanzamiento(
        lanzado=True,
        video=numero,
        tipo=cat[numero].get("tipo"),
        url=cat[numero].get("url"),
        pid=proc.pid,
        log=f"logs/{log.name}",
        activos=len(_activos),
        nota="El endpoint no espera al modelo. Mira Supabase en unos segundos.",
    )

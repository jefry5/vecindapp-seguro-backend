"""
Publicacion de una evidencia: el clip a Cloudinary, el evento a Supabase.

CUANDO OCURRE
-------------
En linea, en cuanto `Evidencia` termina de escribir cada clip --es decir, 5 s
de video despues de la deteccion, no al final del analisis. Asi se comporta un
agente real: detecta, corta y envia. Y si el proceso muere a mitad del video,
los eventos anteriores ya estan guardados.

Medido el 22-10-2026: subir un clip de 1,68 MB cuesta 2,26 s (0,74 MB/s). Eso
frena el bucle de analisis durante ese tiempo. Es inofensivo sobre archivo
--nadie espera la respuesta-- pero cuando la fuente sea RTSP en vivo habra que
mover esta llamada a un hilo aparte para no perder cuadros. Ver FASE 4.

ORDEN
-----
La subida va PRIMERO porque el evento referencia al clip: `clip_public_id` y
`clip_url` solo existen una vez Cloudinary responde. No se pueden lanzar en
paralelo sin arriesgarse a dejar filas apuntando a un clip que fallo.

DEGRADACION
-----------
Si faltan credenciales, se avisa y se sigue. El analisis local debe funcionar
sin Cloudinary ni Supabase.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

# El modelo habla en ingles por dentro (`src/evento.py`, los 22 eventos ya
# medidos, los nombres de archivo). La base de datos habla en espanol. La
# traduccion ocurre aqui, en la frontera, y en ningun otro sitio.
TIPO_ES = {
    "possible_robbery": "posible_atraco",
    "robbery_highly_likely": "atraco_altamente_probable",
}

SENAL_ES = {
    "weapon": "arma",
    "aiming_posture": "apuntar",
    "submission_posture": "en_suelo",
}


# .../src/vecindapp/integrations/publicar.py -> raiz del repositorio
_RAIZ = Path(__file__).resolve().parents[3]
_env_cargado = False


def _cargar_env() -> None:
    """Lee `.env` de la raiz del proyecto, una sola vez.

    No pisa variables que ya existan en el entorno: en un contenedor o en el
    backend mandan las del sistema, y el `.env` es solo la comodidad local.
    """
    global _env_cargado
    if _env_cargado:
        return
    _env_cargado = True
    try:
        from dotenv import load_dotenv
    except ImportError:
        return                      # sin python-dotenv se usa el entorno tal cual
    load_dotenv(_RAIZ / ".env", override=False)


def _hay_cloudinary() -> bool:
    _cargar_env()
    return bool(os.environ.get("CLOUDINARY_URL"))


def _hay_supabase() -> bool:
    _cargar_env()
    return bool(os.environ.get("SUPABASE_URL")
                and os.environ.get("SUPABASE_SERVICE_ROLE_KEY"))


def subir_clip(ruta: Path) -> dict | None:
    """Sube el clip y devuelve {public_id, url}. None si no se pudo."""
    if not _hay_cloudinary():
        return None
    # Import diferido: el analisis local no necesita el SDK instalado.
    import cloudinary
    import cloudinary.uploader

    cloudinary.config()
    carpeta = os.environ.get("CLOUDINARY_CARPETA_CLIPS", "vecindapp/evidencias")
    try:
        r = cloudinary.uploader.upload(
            str(ruta),
            resource_type="video",
            folder=carpeta,
            public_id=Path(ruta).stem,   # determinista: reanalizar reemplaza
            overwrite=True,
        )
    except Exception as exc:
        print(f"      [cloudinary] FALLO la subida: {exc}")
        return None
    return {"public_id": r["public_id"], "url": r["secure_url"]}


def guardar_evento(ev, clip: dict | None, video_id) -> str:
    """Inserta una fila en la tabla de eventos via PostgREST.

    Devuelve "guardado", "duplicado", "sin_credenciales" o "fallo".
    """
    if not _hay_supabase():
        return "sin_credenciales"
    base = os.environ["SUPABASE_URL"].rstrip("/")
    clave = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    tabla = os.environ.get("SUPABASE_TABLA_EVENTOS", "eventos")

    fila = {
        "video_id": int(video_id) if str(video_id).isdigit() else None,
        "tipo": TIPO_ES.get(ev.event_type, ev.event_type),
        "detectado_en": ev.detected_at,
        "segundo_video": round(ev.t_video, 2),
        "personas": ev.people_count,
        "senales": [SENAL_ES.get(d["type"], d["type"]) for d in ev.detections],
        "confianza": round(ev.confidence, 4),
        "clip_public_id": clip["public_id"] if clip else None,
        "clip_url": clip["url"] if clip else None,
    }
    # Supabase convive con dos formatos de clave:
    #   - legado `service_role`: un JWT, empieza por "eyJ". Va en `apikey` y
    #     tambien en `Authorization: Bearer`.
    #   - nueva `sb_secret_...`: NO es un JWT. Va solo en `apikey`; ponerla en
    #     `Authorization: Bearer` hace que la pasarela intente parsearla como
    #     JWT y responda 401.
    # Las legadas se retiran a finales de 2026.
    cabeceras = {
        "apikey": clave,
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }
    if clave.startswith("eyJ"):
        cabeceras["Authorization"] = f"Bearer {clave}"

    pet = urllib.request.Request(
        f"{base}/rest/v1/{tabla}",
        data=json.dumps(fila).encode("utf-8"),
        headers=cabeceras,
        method="POST",
    )
    try:
        with urllib.request.urlopen(pet, timeout=15) as r:
            return "guardado" if 200 <= r.status < 300 else "fallo"
    except urllib.error.HTTPError as exc:
        cuerpo = exc.read().decode("utf-8", "replace")
        # 23505 = clave duplicada. No es un fallo: es el indice
        # `eventos_sin_duplicados` haciendo su trabajo cuando se reanaliza el
        # mismo video. Informarlo como error confunde a quien lee el log.
        if exc.code == 409 and '"23505"' in cuerpo:
            return "duplicado"
        print(f"      [supabase] HTTP {exc.code}: {cuerpo[:200]}")
    except Exception as exc:
        print(f"      [supabase] FALLO: {exc}")
    return "fallo"


def _limpiar_local(ruta_clip: Path) -> None:
    """Borra el clip y el JSON del evento del disco.

    Solo se llama cuando la evidencia YA esta en Cloudinary y el evento en
    Supabase. Mantener una tercera copia en el servidor no aporta nada: no se
    consulta, no se sirve, y en un contenedor efimero desaparece igualmente.

    Si la publicacion fallo no se borra nada: el disco es el ultimo respaldo.
    """
    for p in (ruta_clip, ruta_clip.with_suffix(".json")):
        try:
            p.unlink(missing_ok=True)
        except OSError as exc:
            print(f"      [local] no se pudo borrar {p.name}: {exc}")


def publicar(ev, ruta_clip: Path, video_id=None) -> None:
    """Sube el clip y guarda el evento. Informa de lo que hizo y de lo que no."""
    if ev is None:
        return
    clip = subir_clip(ruta_clip)
    if clip:
        print(f"      [cloudinary] {clip['public_id']}")
    elif _hay_cloudinary():
        pass                                   # ya se informo del fallo
    else:
        print("      [cloudinary] sin CLOUDINARY_URL: clip solo en disco")

    estado = guardar_evento(ev, clip, video_id)
    mensaje = {
        "guardado": "evento guardado",
        "duplicado": "evento ya registrado (mismo video, mismo instante): no se duplica",
        "sin_credenciales": "sin credenciales: evento solo en disco",
    }.get(estado)
    if mensaje:
        print(f"      [supabase]   {mensaje}")

    # La evidencia vive en Cloudinary y el evento en Supabase: el disco local
    # ya no pinta nada. Si algo fallo, las copias se quedan como respaldo.
    if clip and estado in ("guardado", "duplicado"):
        _limpiar_local(ruta_clip)
        print("      [local]      copias locales borradas (ya estan publicadas)")
    elif clip or estado in ("guardado", "duplicado"):
        print("      [local]      se conservan en disco: la publicacion no se completo")

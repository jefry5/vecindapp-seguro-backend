"""Entrega en H.264 de los clips alojados en Cloudinary (EVT-EVIDENCE, ``codec=h264``).

El modelo escribe los clips con ``mp4v`` (MPEG-4 Part 2), que Chrome no
reproduce, y los sube sin transformar. Cloudinary puede entregarlos
transcodificados si la URL lleva ``vc_h264``. Aquí solo se construye esa URL:
sin red ni credenciales. Que la transformación exista y responda solo se sabe
al pedirla, así que lo comprueba quien reproduce el clip.

La URL guardada (``resource_url``) y el ``public_id`` (``events.evidence_ref``)
llegan por caminos distintos desde la tabla del modelo; solo se transforma si
ambos describen el mismo video público de la cuenta configurada.
"""

import re
from urllib.parse import unquote, urlsplit

import cloudinary.utils  # type: ignore[import-untyped]

from vecindapp.core.config import CLOUD_NAME_PATTERN

CLOUDINARY_HOST = "res.cloudinary.com"
_VERSION = re.compile(r"v(\d{1,12})")
_SOURCE_EXTENSIONS = frozenset({"mp4", "webm", "mov"})


class DeliveryRefusedError(ValueError):
    """La evidencia no se puede entregar transformada. El mensaje no lleva secretos."""


def h264_url(resource_url: str, evidence_ref: str | None, cloud_name: str | None) -> str:
    """URL MP4/H.264 del mismo recurso, o ``DeliveryRefusedError`` con el motivo.

    Se exige la versión: ``secure_url`` siempre la trae y es lo que separa sin
    ambigüedad las transformaciones del ``public_id``.
    """
    if not cloud_name:
        raise DeliveryRefusedError("sin cuenta de Cloudinary configurada")
    if re.fullmatch(CLOUD_NAME_PATTERN, cloud_name) is None:
        raise DeliveryRefusedError("la cuenta de Cloudinary configurada no es válida")
    if not evidence_ref:
        raise DeliveryRefusedError("la evidencia no tiene evidence_ref")

    parts = urlsplit(resource_url)
    if parts.scheme != "https":
        raise DeliveryRefusedError("la URL no es https")
    if parts.username is not None or parts.password is not None or parts.port is not None:
        raise DeliveryRefusedError("la URL lleva credenciales o puerto")
    if parts.hostname != CLOUDINARY_HOST:
        raise DeliveryRefusedError("la URL no es de Cloudinary")
    if parts.query or parts.fragment:
        raise DeliveryRefusedError("la URL lleva query o fragmento")

    segments = parts.path.split("/")
    if len(segments) < 6 or segments[0] != "":
        raise DeliveryRefusedError("ruta de Cloudinary incompleta")
    account, resource_type, delivery_type, version_segment = segments[1:5]
    if account != cloud_name:
        raise DeliveryRefusedError("la URL es de otra cuenta de Cloudinary")
    if resource_type != "video":
        raise DeliveryRefusedError("el recurso no es un video")
    # Solo `upload` es público: transformar `authenticated` o `private` exigiría firmar.
    if delivery_type != "upload":
        raise DeliveryRefusedError("el tipo de entrega no es upload")
    version = _VERSION.fullmatch(version_segment)
    if version is None:
        raise DeliveryRefusedError("la URL no lleva versión")

    path, dot, extension = unquote("/".join(segments[5:])).rpartition(".")
    if not dot or extension.lower() not in _SOURCE_EXTENSIONS:
        raise DeliveryRefusedError("extensión de video no admitida")
    if any(segment in {"", ".", ".."} for segment in path.split("/")):
        raise DeliveryRefusedError("public_id con segmentos no válidos")
    if path != evidence_ref:
        raise DeliveryRefusedError("evidence_ref no coincide con la URL")

    url, _ = cloudinary.utils.cloudinary_url(
        path,
        resource_type="video",
        type="upload",
        video_codec="h264",
        format="mp4",
        secure=True,
        cloud_name=account,
        version=version.group(1),
        # Todo explícito: si no, el SDK toma dominio, CDN y firma de CLOUDINARY_URL.
        force_version=False,
        private_cdn=False,
        secure_distribution=None,
        cname=None,
        cdn_subdomain=False,
        secure_cdn_subdomain=False,
        sign_url=False,
        shorten=False,
        use_root_path=False,
        url_suffix=None,
    )
    return str(url)

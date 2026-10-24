"""MOD-EMIT — Importa la salida real del modelo a ``events``.

El servicio del modelo no se modifica: sigue escribiendo en su tabla
(``eventos``). Este adaptador lee las filas que aún no tienen evento,
las traduce a ``NormalizedDetection`` y las pasa por EVT-INGEST. Lo ya
importado se reconoce por ``producer_event_id`` = ``eventos.id``, así que
importar dos veces no duplica nada.

Traducción acordada:
- ``atraco_altamente_probable`` -> severidad ``high``;
  ``posible_atraco`` -> ``medium``. Solo ``high`` llega a los vecinos.
- Dos o más atacantes -> ``possible_multiple_robbery``; si no,
  ``possible_robbery``. ``eventos`` no guarda atacantes: se calculan como el
  modelo, ``personas - atendientes_fijos``.
- ``clip_url`` -> evidencia ``available``. Sin clip, o con URL no HTTPS o de
  tipo desconocido -> ``unavailable`` con causa; nunca una URL inventada.

Uso::

    uv run python -m vecindapp.services.model_import            # una pasada
    uv run python -m vecindapp.services.model_import --loop 10  # cada 10 s
"""

import argparse
import logging
import time
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from urllib.parse import urlparse

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vecindapp.core.config import Settings, get_settings
from vecindapp.core.logging_setup import configure_logging
from vecindapp.enums import EventType, EvidenceStatus, Severity
from vecindapp.integrations.db.session import session_scope
from vecindapp.integrations.model_events import ModelEventRow, fetch_pending, table_exists
from vecindapp.schemas.events import NormalizedDetection
from vecindapp.services.errors import ServiceError, ValidationFailedError
from vecindapp.services.events import DetectionDiagnostics, EvidenceInput, ingest_detection

logger = logging.getLogger(__name__)

_SEVERITY_BY_MODEL_TYPE = {
    "atraco_altamente_probable": Severity.HIGH,
    "posible_atraco": Severity.MEDIUM,
}
_MEDIA_TYPE_BY_EXTENSION = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}


@dataclass
class ImportReport:
    imported: int = 0
    duplicates: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)
    missing_table: bool = False


def _evidence(row: ModelEventRow) -> EvidenceInput:
    if not row.clip_url:
        # El modelo no pudo subir el clip (sin credenciales o fallo de red).
        return EvidenceInput(status=EvidenceStatus.UNAVAILABLE, failure_code="NOT_UPLOADED")
    if not row.clip_url.startswith("https://"):
        return EvidenceInput(status=EvidenceStatus.UNAVAILABLE, failure_code="INVALID_RESOURCE_URL")
    extension = PurePosixPath(urlparse(row.clip_url).path).suffix.lower()
    media_type = _MEDIA_TYPE_BY_EXTENSION.get(extension)
    if media_type is None:
        return EvidenceInput(status=EvidenceStatus.UNAVAILABLE, failure_code="UNKNOWN_MEDIA_TYPE")
    # La duración real no se mide al subir: null antes que un valor supuesto.
    return EvidenceInput(
        status=EvidenceStatus.AVAILABLE, resource_url=row.clip_url, media_type=media_type
    )


def translate(
    row: ModelEventRow, settings: Settings
) -> tuple[NormalizedDetection, DetectionDiagnostics, EvidenceInput]:
    severity = _SEVERITY_BY_MODEL_TYPE.get(row.tipo)
    if severity is None:
        raise ValidationFailedError(
            "UNSUPPORTED_MODEL_OUTPUT", f"Tipo de evento desconocido: {row.tipo}"
        )
    attackers = max(0, (row.people or 0) - settings.model_fixed_attendants)
    event_type = (
        EventType.POSSIBLE_MULTIPLE_ROBBERY if attackers >= 2 else EventType.POSSIBLE_ROBBERY
    )
    detection = NormalizedDetection(
        producer_event_id=row.id,
        camera_id=settings.model_camera_id,
        occurred_at=row.detected_at,
        type=event_type.value,
        severity=severity,
        evidence_ref=row.clip_public_id,
        model_version=None,
    )
    diagnostics = DetectionDiagnostics(
        source_offset_ms=round(row.video_second * 1000),
        people_count=row.people,
        signals=row.signals,
        weapon_confidence=row.confidence,
    )
    return detection, diagnostics, _evidence(row)


def import_pending(session: Session, settings: Settings) -> ImportReport:
    """Importa un lote. Cada fila va en su propio savepoint: una mala no frena al resto."""
    report = ImportReport()
    if not table_exists(session, settings.model_events_table):
        report.missing_table = True
        return report
    rows = fetch_pending(
        session,
        table_name=settings.model_events_table,
        producer_id=settings.model_producer_id,
        limit=settings.model_import_batch_size,
    )
    for row in rows:
        try:
            with session.begin_nested():
                detection, diagnostics, evidence = translate(row, settings)
                result = ingest_detection(
                    session,
                    settings,
                    settings.model_producer_id,
                    detection,
                    diagnostics=diagnostics,
                    evidence=evidence,
                )
        except ServiceError as exc:
            report.failed.append((row.id, exc.code))
            continue
        except ValidationError:
            report.failed.append((row.id, "INVALID_MODEL_OUTPUT"))
            continue
        except IntegrityError:
            # Otra importación concurrente la registró primero.
            report.duplicates += 1
            continue
        if result.duplicate:
            report.duplicates += 1
        else:
            report.imported += 1
    return report


def run_once(settings: Settings) -> ImportReport:
    """Una pasada en su propia transacción, con registro del resultado.

    La usan este comando y el bucle en segundo plano de la API.
    """
    with session_scope(settings) as session:
        report = import_pending(session, settings)
    if report.missing_table:
        logger.warning("No existe la tabla %s del modelo.", settings.model_events_table)
        return report
    if report.imported or report.failed:
        logger.info(
            "Eventos del modelo: importados %d, ya existentes %d, con error %d.",
            report.imported,
            report.duplicates,
            len(report.failed),
        )
    for row_id, code in report.failed:
        logger.warning("Fila %s no importada: %s", row_id, code)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Importa los eventos que guardó el modelo.")
    parser.add_argument(
        "--loop", type=float, metavar="SEGUNDOS", help="Repite cada N segundos en lugar de una vez."
    )
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level)

    while True:
        run_once(settings)
        if args.loop is None:
            break
        time.sleep(args.loop)


if __name__ == "__main__":
    main()

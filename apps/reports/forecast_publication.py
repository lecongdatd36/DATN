"""Database publication for independent web and scheduled forecast processes.

Training and artifact validation happen outside database transactions. A database
session lock serializes jobs across machines, and a single short transaction
replaces the public snapshot only after all artifact checks succeed.
"""
import hmac
import json
import logging
import re
import sys
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ai_tools.forecast_store import (
    SOURCES, UpdateAlreadyRunning, load_bundle, read_published, sha256,
    validate_result, vietnam_today,
)
from ai_tools.forecast_update import update_forecast
from core.db_locks import session_lock
from .models import OrderForecastPublication

logger = logging.getLogger(__name__)
LOCK_KEYS = {"mo_phong": 77183001, "application_export": 77183002, "bootstrap_live": 77183003}


def payload_checksum(manifest, metadata, rows):
    payload = json.dumps(
        {"manifest": manifest, "metadata": metadata, "rows": rows},
        sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
    ).encode("utf-8")
    return sha256(payload)


def read_database_publication(source):
    if source not in SOURCES:
        raise ValueError("Unknown forecast source")
    try:
        snapshot = OrderForecastPublication.objects.get(pk=source)
    except OrderForecastPublication.DoesNotExist as exc:
        raise FileNotFoundError("No database forecast publication") from exc
    manifest, metadata, rows = snapshot.manifest, snapshot.metadata, snapshot.forecast_rows
    digest = payload_checksum(manifest, metadata, rows)
    if not snapshot.payload_sha256 or not hmac.compare_digest(digest, snapshot.payload_sha256):
        raise ValueError("Database forecast checksum mismatch")
    if manifest["schema_version"] != 2 or manifest["data_source"] != source:
        raise ValueError("Invalid database forecast manifest")
    run_id = manifest["run_id"]
    if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", run_id):
        raise ValueError("Invalid forecast run identity")
    reference = date.fromisoformat(manifest["reference_date"])
    published_at = datetime.fromisoformat(manifest["published_at"])
    if timezone.is_naive(published_at):
        raise ValueError("Publication time must include timezone")
    validate_result(metadata, rows, source, reference, run_id)
    return manifest, metadata, rows, snapshot.last_failure_at


def publish_database_result(root, source):
    manifest, metadata, rows = read_published(root, source)
    folder = Path(root) / source / "runs" / manifest["run_id"]
    # Verify input, model and evaluation too, without unpickling the model.
    load_bundle(folder, source, date.fromisoformat(manifest["reference_date"]),
                manifest["run_id"], hashes=manifest["sha256"], full=True)
    digest = payload_checksum(manifest, metadata, rows)
    with transaction.atomic():
        OrderForecastPublication.objects.update_or_create(
            source=source,
            defaults={"manifest": manifest, "metadata": metadata, "forecast_rows": rows,
                      "payload_sha256": digest, "last_failure_at": None},
        )
    return manifest


def update_database_forecast(*, source=None, ai_python=None, force=False,
                             input_path=None, observed_from=None, seed_path=None,
                             reference_date=None, trainer=None):
    source = source or settings.ORDER_FORECAST_SOURCE
    if source not in SOURCES:
        raise ValueError("Unknown forecast source")
    reference = reference_date or vietnam_today()
    with session_lock(LOCK_KEYS[source]) as acquired:
        if not acquired:
            raise UpdateAlreadyRunning("Another database forecast update holds the lock")
        if not force:
            try:
                current, _, _, _ = read_database_publication(source)
            except (OSError, ValueError, KeyError, TypeError, OverflowError):
                current = None
            if current and current["reference_date"] == reference.isoformat():
                return current, False
        try:
            if source == "mo_phong" and (input_path is not None or observed_from is not None):
                raise ValueError("Demo forecasts cannot use application input")
            if input_path is not None and observed_from is not None:
                raise ValueError("Choose an input CSV or an observation start, not both")
            if seed_path is not None and source != "bootstrap_live":
                raise ValueError("Seed history is only supported by bootstrap_live")
            if source == "bootstrap_live" and (input_path is not None or observed_from is None):
                raise ValueError("bootstrap_live requires a fixed observation start and seed CSV")
            # All generated files are disposable; only validated public JSON is
            # committed to the shared database. No web disk or AI imports needed.
            with TemporaryDirectory(prefix="qlnh-forecast-") as directory:
                root = Path(directory)
                if source == "application_export" and observed_from is not None:
                    from scripts.export_daily_orders import export_daily_orders
                    input_path = root / "application_input.csv"
                    export_daily_orders(observed_from, reference, input_path)
                elif source == "bootstrap_live":
                    from ai_tools.forecast_bootstrap import build_bootstrap_input
                    from scripts.export_daily_orders import export_daily_orders
                    live_path = None
                    if observed_from < reference:
                        live_path = root / "application_input.csv"
                        export_daily_orders(observed_from, reference, live_path)
                    input_path = root / "bootstrap_input.csv"
                    build_bootstrap_input(
                        seed_path or settings.ORDER_FORECAST_SEED_CSV, live_path,
                        observed_from, reference, input_path,
                    )
                kwargs = {"trainer": trainer} if trainer is not None else {}
                update_forecast(
                    settings.BASE_DIR, root, source=source, reference_date=reference,
                    input_path=input_path, ai_python=Path(ai_python or sys.executable),
                    **kwargs,
                )
                if reference_date is None and vietnam_today() != reference:
                    raise ValueError("Vietnam date changed during training; retry for the new day")
                manifest = publish_database_result(root, source)
            return manifest, True
        except Exception:
            logger.exception("Daily forecast failed; previous database publication retained; source=%s", source)
            try:
                # Update status only. Never replace a previous good snapshot.
                OrderForecastPublication.objects.update_or_create(
                    source=source, defaults={"last_failure_at": timezone.now()},
                )
            except Exception:
                logger.exception("Could not record forecast failure status")
            raise

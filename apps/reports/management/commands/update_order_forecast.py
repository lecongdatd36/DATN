"""Scheduled entry point; never called while serving a web request."""
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from ai_tools.forecast_store import SOURCES, UpdateAlreadyRunning
from apps.reports.forecast_publication import update_database_forecast


class Command(BaseCommand):
    help = "Train and atomically publish the daily 7-day order forecast to the database."

    def add_arguments(self, parser):
        parser.add_argument("--source", choices=SOURCES, default=None)
        parser.add_argument("--ai-python", type=Path)
        parser.add_argument("--force", action="store_true")
        parser.add_argument("--seed", type=Path, help="Initial daily history for bootstrap_live")
        inputs = parser.add_mutually_exclusive_group()
        inputs.add_argument("--input", type=Path, help="Validated application daily CSV")
        inputs.add_argument("--observed-from", type=date.fromisoformat,
                            help="Confirmed first observation day for application exports")

    def handle(self, *args, **options):
        if settings.ORDER_FORECAST_STORAGE != "database":
            raise CommandError("Set ORDER_FORECAST_STORAGE=database for both the web service and this job.")
        source = options["source"] or settings.ORDER_FORECAST_SOURCE
        observed_from = options["observed_from"]
        if source in {"application_export", "bootstrap_live"} and observed_from is None and options["input"] is None:
            configured = settings.ORDER_FORECAST_OBSERVED_FROM
            if configured:
                try:
                    observed_from = date.fromisoformat(configured)
                except ValueError as exc:
                    raise CommandError("ORDER_FORECAST_OBSERVED_FROM must be YYYY-MM-DD.") from exc
        if source == "bootstrap_live" and observed_from is None:
            raise CommandError("Set a fixed ORDER_FORECAST_OBSERVED_FROM for bootstrap_live.")
        try:
            manifest, updated = update_database_forecast(
                source=source, ai_python=options["ai_python"], force=options["force"],
                input_path=options["input"], observed_from=observed_from,
                seed_path=Path(options["seed"]) if options["seed"] is not None else None,
            )
        except UpdateAlreadyRunning:
            self.stdout.write("Skipped: another forecast update is running.")
            return
        except Exception as exc:
            # Details are in worker logs. Avoid including DB credentials or raw
            # connection errors in the command's public success/error output.
            raise CommandError("Forecast update failed; previous publication retained. Check worker logs.") from exc
        action = "Published" if updated else "Already current"
        self.stdout.write(self.style.SUCCESS(
            f"{action}: source={source} date={manifest['reference_date']} run={manifest['run_id']}"
        ))

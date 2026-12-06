from datetime import date, datetime, time, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from ai_tools.forecast_store import UpdateAlreadyRunning, VIETNAM, csv_bytes, read_daily
from ai_tools.tests.test_forecast_update import fixture_trainer
from apps.reports.forecast import get_order_forecast
from apps.reports.forecast_publication import (
    payload_checksum, read_database_publication, update_database_forecast,
)
from apps.reports.models import OrderForecastPublication
from scripts.export_daily_orders import export_daily_orders


@override_settings(ORDER_FORECAST_STORAGE="database", ORDER_FORECAST_SOURCE="mo_phong",
                   ORDER_FORECAST_OBSERVED_FROM="")
class DatabaseForecastTests(TestCase):
    reference = date(2026, 12, 12)

    def update(self, **kwargs):
        return update_database_forecast(
            reference_date=kwargs.pop("reference_date", self.reference),
            trainer=kwargs.pop("trainer", fixture_trainer), **kwargs,
        )

    def test_database_snapshot_survives_disposable_worker_files_and_renders_chart(self):
        manifest, changed = self.update()
        self.assertTrue(changed)
        # The temporary training directory has been removed. GET only reads SQL.
        with override_settings(ORDER_FORECAST_ROOT="does-not-exist"), self.assertNumQueries(1):
            result = get_order_forecast(self.reference)
        self.assertEqual(result["run_id"], manifest["run_id"])
        self.assertEqual(len(result["rows"]), 7)
        self.assertFalse(result["is_stale"])
        user = get_user_model().objects.create_superuser(username="daily_forecast_manager", password="test")
        self.client.force_login(user)
        before = list(OrderForecastPublication.objects.values())
        with patch("subprocess.run", side_effect=AssertionError("GET must not train")):
            response = self.client.get(reverse("reports:order_forecast"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="forecast-bars"')
        self.assertEqual(list(OrderForecastPublication.objects.values()), before)

    def test_same_day_skips_training_and_force_creates_new_run(self):
        first, _ = self.update()
        second, changed = self.update(trainer=lambda *a: self.fail("Repeated training"))
        self.assertFalse(changed)
        self.assertEqual(first["run_id"], second["run_id"])
        third, changed = self.update(force=True)
        self.assertTrue(changed)
        self.assertNotEqual(third["run_id"], first["run_id"])
        self.assertEqual(OrderForecastPublication.objects.count(), 1)

    def test_failed_update_preserves_last_good_result_and_success_clears_failure(self):
        old, _ = self.update()
        def fail(*args):
            raise RuntimeError("controlled training failure")
        with self.assertLogs(level="ERROR"), self.assertRaises(RuntimeError):
            self.update(reference_date=self.reference + timedelta(days=1), trainer=fail)
        state = get_order_forecast(self.reference + timedelta(days=1))
        self.assertEqual(state["run_id"], old["run_id"])
        self.assertTrue(state["is_stale"])
        self.assertTrue(state["last_update_failed"])
        self.update(reference_date=self.reference + timedelta(days=1))
        self.assertFalse(get_order_forecast(self.reference + timedelta(days=1))["last_update_failed"])

    def test_invalid_trained_artifacts_never_replace_database_publication(self):
        old, _ = self.update()
        def corrupt(*args):
            fixture_trainer(*args)
            (args[2] / "forecast_demo.joblib").write_bytes(b"tampered")
        with self.assertLogs(level="ERROR"), self.assertRaises(ValueError):
            self.update(force=True, trainer=corrupt)
        self.assertEqual(read_database_publication("mo_phong")[0]["run_id"], old["run_id"])

    def test_corrupt_database_payload_is_rejected_then_repaired_on_next_run(self):
        old, _ = self.update()
        record = OrderForecastPublication.objects.get(pk="mo_phong")
        record.forecast_rows[0]["so_don_du_kien"] = "999"
        record.save(update_fields=["forecast_rows"])
        with self.assertLogs("apps.reports.forecast", level="ERROR"):
            self.assertFalse(get_order_forecast(self.reference)["ready"])
        new, changed = self.update()
        self.assertTrue(changed)
        self.assertNotEqual(old["run_id"], new["run_id"])

    def test_semantically_invalid_rows_rejected_even_with_matching_checksum(self):
        self.update()
        record = OrderForecastPublication.objects.get(pk="mo_phong")
        record.forecast_rows.pop()
        record.payload_sha256 = payload_checksum(record.manifest, record.metadata, record.forecast_rows)
        record.save()
        with self.assertRaises(ValueError):
            read_database_publication("mo_phong")

    def test_missing_database_result_does_not_fall_back_to_files_or_another_source(self):
        self.update()
        with override_settings(ORDER_FORECAST_SOURCE="application_export"):
            with self.assertLogs("apps.reports.forecast", level="ERROR"):
                result = get_order_forecast(self.reference)
        self.assertFalse(result["ready"])
        self.assertFalse(result["is_demo"])

    def test_application_source_requires_confirmed_input_and_never_generates_demo(self):
        self.update()
        with self.assertLogs(level="ERROR"), self.assertRaises(ValueError):
            self.update(source="application_export")
        self.assertTrue(read_database_publication("mo_phong")[0])
        self.assertFalse(OrderForecastPublication.objects.get(pk="application_export").manifest)

    def test_observed_application_days_include_zero_counts_with_true_source(self):
        start = self.reference - timedelta(days=120)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "daily.csv"
            exported = export_daily_orders(start, self.reference, path)
            self.assertEqual(len(exported), 120)
            self.assertEqual(read_daily(path, "application_export")[-1]["ngay"], "2026-12-11")
        manifest, changed = self.update(source="application_export", observed_from=start)
        self.assertTrue(changed)
        self.assertEqual(manifest["data_source"], "application_export")
        self.assertEqual(read_database_publication("application_export")[1]["training_days"], 120)

    def test_short_application_history_is_rejected_without_demo_fallback(self):
        with self.assertLogs(level="ERROR"), self.assertRaises(ValueError):
            self.update(source="application_export", observed_from=self.reference - timedelta(days=119))
        self.assertFalse(OrderForecastPublication.objects.get(pk="application_export").manifest)

    def test_crossing_vietnam_midnight_does_not_publish_a_stale_run(self):
        old, _ = self.update()
        with patch("apps.reports.forecast_publication.vietnam_today", side_effect=[self.reference, self.reference + timedelta(days=1)]):
            with self.assertLogs(level="ERROR"), self.assertRaises(ValueError):
                update_database_forecast(force=True, trainer=fixture_trainer)
        self.assertEqual(read_database_publication("mo_phong")[0]["run_id"], old["run_id"])

    def test_bootstrap_appends_completed_orders_and_zero_days_without_creating_orders(self):
        from apps.orders.models import Order
        cutover = self.reference - timedelta(days=2)
        opened = datetime.combine(cutover, time(11), tzinfo=VIETNAM)
        completed = Order.objects.create(status="COMPLETED", opened_at=opened, closed_at=opened)
        Order.objects.create(status="COMPLETED", opened_at=opened, closed_at=opened, split_root=completed)
        Order.objects.create(status="CANCELLED", opened_at=opened, closed_at=opened)
        Order.objects.create(status="OPEN", opened_at=opened)
        Order.objects.create(status="COMPLETED", opened_at=datetime.combine(self.reference, time(1), tzinfo=VIETNAM),
                             closed_at=datetime.combine(self.reference, time(2), tzinfo=VIETNAM))
        before = Order.objects.count()
        with TemporaryDirectory() as directory:
            seed = Path(directory) / "seed.csv"
            seed.write_bytes(csv_bytes([
                {"ngay": str(cutover - timedelta(days=120-i)), "so_don": "40"}
                for i in range(120)
            ], ["ngay", "so_don"]))
            def checking_trainer(*args):
                rows = read_daily(args[2] / "input.csv", "bootstrap_live")
                self.assertEqual([row["so_don"] for row in rows[-2:]], ["1", "0"])
                self.assertEqual([row["row_origin"] for row in rows[-2:]],
                                 ["application_export", "application_export"])
                fixture_trainer(*args)
            manifest, changed = self.update(source="bootstrap_live", observed_from=cutover,
                                            seed_path=seed, trainer=checking_trainer)
            self.assertTrue(changed)
            self.assertEqual(manifest["reference_date"], str(self.reference))
            _, changed = self.update(source="bootstrap_live", observed_from=cutover,
                                      seed_path=seed, trainer=lambda *a: self.fail("Repeated training"))
            self.assertFalse(changed)
        self.assertEqual(Order.objects.count(), before)
        with override_settings(ORDER_FORECAST_SOURCE="bootstrap_live"):
            result = get_order_forecast(self.reference)
        self.assertTrue(result["is_bootstrap"])
        self.assertFalse(result["is_demo"])
        self.assertEqual(len(result["rows"]), 7)

    def test_bootstrap_missing_seed_after_success_preserves_previous_publication(self):
        with TemporaryDirectory() as directory:
            seed = Path(directory) / "seed.csv"
            seed.write_bytes(csv_bytes([
                {"ngay": str(self.reference - timedelta(days=120-i)), "so_don": "40"}
                for i in range(120)
            ], ["ngay", "so_don"]))
            old, _ = self.update(source="bootstrap_live", observed_from=self.reference, seed_path=seed)
        with self.assertLogs(level="ERROR"), self.assertRaises(FileNotFoundError):
            self.update(source="bootstrap_live", observed_from=self.reference, seed_path=seed,
                        reference_date=self.reference + timedelta(days=1))
        self.assertEqual(read_database_publication("bootstrap_live")[0]["run_id"], old["run_id"])

    def test_bootstrap_command_requires_fixed_cutover_and_accepts_seed_path(self):
        with self.assertRaises(CommandError):
            call_command("update_order_forecast", source="bootstrap_live")
        command = "apps.reports.management.commands.update_order_forecast.update_database_forecast"
        with override_settings(ORDER_FORECAST_OBSERVED_FROM="2026-12-06"):
            with patch(command, return_value=({"reference_date": "2026-12-12", "run_id": "test"}, True)) as updater:
                call_command("update_order_forecast", source="bootstrap_live", seed="daily_orders.csv", stdout=StringIO())
        self.assertEqual(updater.call_args.kwargs["observed_from"], date(2026, 12, 6))
        self.assertEqual(updater.call_args.kwargs["seed_path"], Path("daily_orders.csv"))

    def test_command_does_not_report_success_after_failure_and_accepts_confirmed_start(self):
        with override_settings(ORDER_FORECAST_STORAGE="files"), self.assertRaises(CommandError):
            call_command("update_order_forecast")
        command = "apps.reports.management.commands.update_order_forecast.update_database_forecast"
        with patch(command, side_effect=RuntimeError("internal failure")), self.assertRaises(CommandError):
            call_command("update_order_forecast")
        with override_settings(ORDER_FORECAST_OBSERVED_FROM="2026-01-01"):
            with patch(command, return_value=({"reference_date": "2026-12-12", "run_id": "test_run"}, True)) as updater:
                output = StringIO()
                call_command("update_order_forecast", source="application_export", stdout=output)
        self.assertEqual(updater.call_args.kwargs["observed_from"], date(2026, 1, 1))
        self.assertIn("Published", output.getvalue())


@override_settings(ORDER_FORECAST_STORAGE="database", ORDER_FORECAST_SOURCE="mo_phong")
@skipUnless(connection.vendor in {"microsoft", "postgresql"}, "Requires shared database session locks")
class DatabaseForecastConcurrencyTests(TransactionTestCase):
    def test_two_workers_share_lock_while_web_reads_last_published_snapshot(self):
        reference = date(2026, 12, 12)
        old, _ = update_database_forecast(reference_date=reference - timedelta(days=1), trainer=fixture_trainer)
        started, release = threading.Event(), threading.Event()
        failures = []
        def blocked_trainer(*args):
            fixture_trainer(*args)
            started.set()
            if not release.wait(20):
                raise RuntimeError("Test worker timed out")
        def worker():
            close_old_connections()
            try:
                update_database_forecast(reference_date=reference, trainer=blocked_trainer)
            except Exception as exc:
                failures.append(exc)
            finally:
                close_old_connections()
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        try:
            self.assertTrue(started.wait(15))
            self.assertEqual(get_order_forecast(reference)["run_id"], old["run_id"])
            with self.assertRaises(UpdateAlreadyRunning):
                update_database_forecast(reference_date=reference, trainer=fixture_trainer)
        finally:
            release.set()
            thread.join(20)
        self.assertFalse(thread.is_alive())
        self.assertEqual(failures, [])
        current = get_order_forecast(reference)
        self.assertNotEqual(current["run_id"], old["run_id"])
        self.assertFalse(current["is_stale"])

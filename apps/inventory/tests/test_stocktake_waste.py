from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.inventory.models import Ingredient, InventoryTransaction, Stocktake, WasteRecord
from apps.inventory.selectors import daily_ingredient_usage, inventory_waste_records, stocktake_shortages
from apps.inventory.services import create_stocktake, post_stocktake, record_waste
from apps.reports.selectors import report_data


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class StocktakeWasteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username="stocktake-waste")
        cls.user.groups.add(Group.objects.get(name="INVENTORY"))
        cls.rice = Ingredient.objects.create(code="KK-RICE", name="Gạo kiểm kê", unit="kg",
                                            stock_quantity=10, average_unit_cost=20000)
        cls.day = timezone.localdate()
        cls.start = timezone.make_aware(datetime.combine(cls.day, time.min))

    def post_count(self, actual):
        stocktake = create_stocktake(actor=self.user, note="Kiểm tra cuối ca")
        post_stocktake(actor=self.user, stocktake_id=stocktake.pk,
                       actual_quantities={line.pk: actual for line in stocktake.lines.all()})
        return stocktake

    def test_shortage_automatically_updates_all_reports_without_another_deduction(self):
        stocktake = self.post_count("8")
        transaction_count = InventoryTransaction.objects.count()
        for _ in range(2):
            rows = inventory_waste_records()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].waste_code, stocktake.stocktake_code)
            self.assertEqual(rows[0].get_reason_display(), "Thiếu qua kiểm kê")
            self.assertEqual(rows[0].quantity, Decimal("2"))
            self.assertEqual(rows[0].total_cost, Decimal("40000"))
            self.assertEqual(rows[0].stocktake_id, stocktake.pk)
            usage = daily_ingredient_usage(day=self.day)
            self.assertEqual(usage["usage_rows"][0]["waste_quantity"], Decimal("2"))
            self.assertEqual(usage["usage_rows"][0]["used_quantity"], 0)
            self.assertEqual(report_data(self.start, self.start + timedelta(days=1))["waste_cost"], 40000)
        self.rice.refresh_from_db()
        self.assertEqual(self.rice.stock_quantity, Decimal("8"))
        self.assertEqual(InventoryTransaction.objects.count(), transaction_count)
        self.assertFalse(WasteRecord.objects.exists())
        with self.assertRaises(ValidationError):
            post_stocktake(actor=self.user, stocktake_id=stocktake.pk,
                           actual_quantities={stocktake.lines.get().pk: "6"})
        self.rice.refresh_from_db()
        self.assertEqual(self.rice.stock_quantity, Decimal("8"))

    def test_manual_waste_and_shortage_are_added_once_using_saved_cost(self):
        self.post_count("8")
        record_waste(actor=self.user, ingredient_id=self.rice.pk, quantity="0.5",
                     reason=WasteRecord.Reason.SPOILED)
        Ingredient.objects.filter(pk=self.rice.pk).update(average_unit_cost=90000)
        rows = inventory_waste_records()
        self.assertEqual(len(rows), 2)
        self.assertEqual(sum(row.total_cost for row in rows), Decimal("50000"))
        usage = daily_ingredient_usage(day=self.day)
        self.assertEqual(usage["usage_rows"][0]["waste_quantity"], Decimal("2.5"))
        self.assertEqual(usage["usage_transaction_count"], 2)
        self.assertEqual(report_data(self.start, self.start + timedelta(days=1))["waste_cost"], 50000)
        self.rice.refresh_from_db()
        self.assertEqual(self.rice.stock_quantity, Decimal("7.5"))

    def test_surplus_and_unchanged_counts_do_not_become_waste_or_offset_shortage(self):
        self.post_count("8")
        self.post_count("11")
        self.post_count("11")
        self.assertEqual(Stocktake.objects.filter(status="POSTED").count(), 3)
        self.assertEqual(InventoryTransaction.objects.filter(transaction_type="STOCKTAKE").count(), 2)
        self.assertEqual(len(inventory_waste_records()), 1)
        self.assertEqual(daily_ingredient_usage(day=self.day)["usage_rows"][0]["waste_quantity"], 2)
        self.assertEqual(report_data(self.start, self.start + timedelta(days=1))["waste_cost"], 40000)
        self.rice.refresh_from_db()
        self.assertEqual(self.rice.stock_quantity, Decimal("11"))

    def test_draft_and_cancelled_counts_have_no_waste(self):
        stocktake = create_stocktake(actor=self.user)
        stocktake.lines.update(actual_quantity=8)
        self.assertEqual(inventory_waste_records(), [])
        stocktake.status = Stocktake.Status.CANCELLED
        stocktake.save(update_fields=("status",))
        self.assertEqual(inventory_waste_records(), [])
        self.assertEqual(report_data(self.start, self.start + timedelta(days=1))["waste_cost"], 0)

    def test_historical_shortages_follow_report_dates_and_round_each_loss(self):
        # Existing ledger entries need no migration or recreated waste records.
        for at in (self.start - timedelta(microseconds=1), self.start,
                   self.start + timedelta(days=1) - timedelta(microseconds=1),
                   self.start + timedelta(days=1)):
            entry = InventoryTransaction.objects.create(ingredient=self.rice, transaction_type="STOCKTAKE",
                quantity=Decimal("0.5"), stock_before=1, stock_after=Decimal("0.5"), unit_cost=1)
            InventoryTransaction.objects.filter(pk=entry.pk).update(created_at=at)
        self.assertEqual(len(inventory_waste_records()), 4)
        self.assertEqual(daily_ingredient_usage(day=self.day)["usage_rows"][0]["waste_quantity"], 1)
        self.assertEqual(report_data(self.start, self.start + timedelta(days=1))["waste_cost"], 2)
        self.assertEqual(stocktake_shortages().count(), 4)

    def test_waste_screen_pdf_and_limit_include_shortages_without_writes(self):
        stocktake = self.post_count("8")
        self.client.force_login(self.user)
        url = reverse("inventory:waste")
        self.assertContains(self.client.get(url), "Thiếu qua kiểm kê")
        self.assertContains(self.client.get(url), reverse("inventory:stocktake_detail", args=[stocktake.pk]))
        response = self.client.get(url, {"export": "pdf"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF-"))
        self.assertEqual(len(inventory_waste_records(limit=1)), 1)
        self.assertFalse(WasteRecord.objects.exists())
        self.assertEqual(InventoryTransaction.objects.count(), 1)
        self.rice.refresh_from_db()
        self.assertEqual(self.rice.stock_quantity, Decimal("8"))

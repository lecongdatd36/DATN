"""PDF downloads must preserve permissions, filters and complete report data."""
from datetime import datetime, time, timedelta
from decimal import Decimal
from io import StringIO
from html.parser import HTMLParser
import csv
import re
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.pdf import Report, render_pdf
from apps.employees.models import EmployeeProfile, JobPosition
from apps.inventory.models import Ingredient, InventoryTransaction, PurchaseReceipt, PurchaseReceiptLine, RecipeIngredient, Stocktake, StocktakeLine, Supplier, WasteRecord
from apps.menu.models import Category, Dish, Unit
from apps.orders.models import CashShift, Invoice, InvoiceRefund, OnlinePayment, Order, OrderItem, Payment, ZaloPayTransaction
from apps.workforce.models import Attendance, AttendanceLog, WorkSchedule, WorkShift


def forecast_snapshot():
    today = timezone.localdate()
    return {"ready": True, "is_demo": True, "is_bootstrap": False, "data_source": "mo_phong",
            "is_stale": True, "last_update_failed": True, "run_id": "pdf-test-run",
            "trained_until": today - timedelta(days=1), "date_from": today, "date_to": today + timedelta(days=6),
            "published_at": timezone.now(), "mae": 5.307, "baseline_mae": 6.036,
            "rows": [{"day": today + timedelta(days=i), "orders": i + 10} for i in range(7)]}


class PDFRendererTests(SimpleTestCase):
    def test_vietnamese_markup_long_cells_and_repeated_pages(self):
        report = Report("Báo cáo tiếng Việt", "test.pdf")
        report.note('<b>Giữ nguyên văn bản & dấu tiếng Việt</b>')
        report.table("Dữ liệu dài", ["Mã", "Nội dung"], [[i, "Nguyên liệu và điều chỉnh " * 8] for i in range(150)], widths=(1, 5))
        data = render_pdf(report, exported_by="Nguyễn Văn Đạt")
        self.assertTrue(data.startswith(b"%PDF-"))
        self.assertGreater(len(re.findall(rb"/Type\s*/Page\b", data)), 2)
        self.assertIn(b"/FontFile2", data)

    def test_large_chart_and_negative_values_split_across_pages(self):
        report = Report("Doanh thu có hoàn tiền", "chart.pdf", wide=True)
        report.chart("31 ngày", [f"{i:02d}/12" for i in range(1, 32)], [-100, 0] + list(range(29)))
        data = render_pdf(report)
        self.assertTrue(data.startswith(b"%PDF-"))
        self.assertGreater(len(re.findall(rb"/Type\s*/Page\b", data)), 1)


class PDFLinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "a" and "export=pdf" in values.get("href", ""):
            self.urls.append(values["href"])


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class PDFExportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.manager = User.objects.create_superuser(username="pdf-manager", password="test")
        cls.plain = User.objects.create_user(username="pdf-plain")
        cls.cashier = User.objects.create_user(username="pdf-cashier")
        cls.other_cashier = User.objects.create_user(username="pdf-other-cashier")
        cls.cashier.groups.add(Group.objects.get(name="CASHIER"))
        cls.other_cashier.groups.add(Group.objects.get(name="CASHIER"))
        cls.today = timezone.localdate()
        cls.start = timezone.make_aware(datetime.combine(cls.today, time.min))
        cls.ingredient = Ingredient.objects.create(code="PDF-RICE", name="Gạo & đậu <b>nguyên văn</b>", unit="kg", stock_quantity=25, average_unit_cost=1000, low_stock_threshold=30)
        cls.supplier = Supplier.objects.create(name="Nhà cung cấp PDF")
        cls.purchase = PurchaseReceipt.objects.create(receipt_code="PN-PDF", supplier=cls.supplier, created_by=cls.manager)
        PurchaseReceiptLine.objects.create(receipt=cls.purchase, ingredient=cls.ingredient, quantity=10, unit_cost=1000)
        cls.stocktake = Stocktake.objects.create(stocktake_code="KK-PDF", created_by=cls.manager)
        StocktakeLine.objects.create(stocktake=cls.stocktake, ingredient=cls.ingredient)
        WasteRecord.objects.create(waste_code="HH-PDF", ingredient=cls.ingredient, quantity=1, reason="SPOILED", total_cost=1000, recorded_by=cls.manager)
        cls.dish = Dish.objects.create(code="PDF-DISH", name="Cơm cá kho", category=Category.objects.create(name="Món PDF"), unit=Unit.objects.create(name="phần PDF"), price=100000)
        RecipeIngredient.objects.create(dish=cls.dish, ingredient=cls.ingredient, quantity=1)
        cls.cash_shift = CashShift.objects.create(cashier=cls.cashier, opening_amount=50000)
        cls.other_shift = CashShift.objects.create(cashier=cls.other_cashier, opening_amount=20000)
        cls.order = Order.objects.create(order_code="DH-PDF", status="COMPLETED", opened_at=cls.start + timedelta(hours=10), closed_at=cls.start + timedelta(hours=11))
        OrderItem.objects.create(order=cls.order, dish=cls.dish, dish_code=cls.dish.code, dish_name=cls.dish.name, unit_name=cls.dish.unit.name, unit_price=100000, quantity=1, total_price=100000, total_cost=40000, status="SERVED")
        cls.invoice = Invoice.objects.create(order=cls.order, invoice_code="HD-PDF", status="PAID", subtotal=100000, total=100000, total_amount=100000, paid_amount=100000, refunded_amount=30000, closed_at=cls.start + timedelta(hours=11))
        cls.payment = Payment.objects.create(invoice=cls.invoice, amount=100000, method="CASH", performed_by=cls.cashier, cash_shift=cls.cash_shift)
        cls.refund = InvoiceRefund.objects.create(invoice=cls.invoice, payment=cls.payment, amount=30000, method="BANK_TRANSFER", status="COMPLETED", reason="Hoàn tiền kiểm thử", reference="PDF-REFUND", requested_by=cls.cashier, completed_by=cls.cashier, completed_at=cls.start + timedelta(hours=12))
        online = OnlinePayment.objects.create(order=cls.order, txn_ref="PDF-ONLINE", amount=100000, subtotal=100000)
        ZaloPayTransaction.objects.create(app_id=2554, app_trans_id="PDF-ZALOPAY", order_payment=online, amount=100000, status="REVIEW", paid_at=timezone.now(), expires_at=timezone.now() + timedelta(minutes=10))
        group = Group.objects.create(name="PDF-EMPLOYEE")
        position = JobPosition.objects.create(code="PDF-POS", name="Nhân viên PDF", group=group)
        cls.employee = EmployeeProfile.objects.create(user=cls.plain, employee_code="PDF-NV", full_name="Nguyễn Đình Đạt", phone="0912345670", join_date=cls.today, job_position=position)
        shift = WorkShift.objects.create(code="PDF-SHIFT", name="Ca sáng PDF", starts_at=time(8), ends_at=time(14))
        cls.schedule = WorkSchedule.objects.create(employee=cls.employee, shift=shift, shift_name=shift.name, work_date=cls.today, starts_at=cls.start + timedelta(hours=8), ends_at=cls.start + timedelta(hours=14), status="PUBLISHED")
        Attendance.objects.create(schedule=cls.schedule, checked_in_at=cls.schedule.starts_at, checked_out_at=cls.schedule.ends_at, review="APPROVED", approved_at=timezone.now(), approved_by=cls.manager)
        AttendanceLog.objects.create(schedule=cls.schedule, actor=cls.manager, action="Duyệt", description="Đã duyệt công tiếng Việt")

    def setUp(self):
        self.client.force_login(self.manager)
        for module in ("apps.reports.views", "apps.reports.forecast"):
            patcher = patch(f"{module}.get_order_forecast", return_value=forecast_snapshot())
            patcher.start()
            self.addCleanup(patcher.stop)

    def routes(self):
        return [
            ("accounts:workspace", []), ("reports:dashboard", []), ("reports:order_forecast", []),
            ("reports:ai_quality", []), ("reports:ai_transactions", []), ("inventory:workspace", []),
            ("inventory:daily_usage", []), ("inventory:purchase_list", []),
            ("inventory:purchase_detail", [self.purchase.pk]), ("inventory:stocktake_list", []),
            ("inventory:stocktake_detail", [self.stocktake.pk]), ("inventory:waste", []),
            ("inventory:recipe", [self.dish.pk]), ("orders:cash_shifts", []),
            ("orders:cash_shift_detail", [self.cash_shift.pk]), ("orders:refunds", []),
            ("orders:reconciliation", []), ("orders:invoice_list", []),
            ("sales:invoice_print", [self.invoice.pk]), ("workforce:timesheet", []),
            ("workforce:schedules", []), ("workforce:attendance", [self.schedule.pk]),
        ]

    def assertPDF(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF-"))
        self.assertIn("attachment;", response["Content-Disposition"])
        self.assertIn("no-store", response["Cache-Control"])

    def capture(self, name, params=None, args=()):
        with patch("core.pdf.render_pdf", wraps=render_pdf) as renderer:
            response = self.client.get(reverse(name, args=args), {"export": "pdf", **(params or {})})
        self.assertPDF(response)
        return renderer.call_args.args[0]

    def test_all_report_screens_offer_real_pdf_and_html_buttons(self):
        for name, args in self.routes():
            with self.subTest(route=name):
                self.assertPDF(self.client.get(reverse(name, args=args), {"export": "pdf"}))
                if name != "reports:ai_transactions":
                    response = self.client.get(reverse(name, args=args))
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("PDF", response.content.decode())

    def test_anonymous_and_unprivileged_users_cannot_download_reports(self):
        for name, args in self.routes():
            url = reverse(name, args=args)
            with self.subTest(route=name, actor="anonymous"):
                self.client.logout()
                self.assertEqual(self.client.get(url, {"export": "pdf"}).status_code, 302)
            with self.subTest(route=name, actor="staff"):
                self.client.force_login(self.plain)
                self.assertEqual(self.client.get(url, {"export": "pdf"}).status_code, 403)

    def test_report_only_permission_does_not_export_orders_or_inventory(self):
        self.plain.user_permissions.add(Permission.objects.get(content_type__app_label="reports", codename="view_report"))
        self.client.force_login(self.plain)
        report = self.capture("accounts:workspace")
        content = str(report.sections)
        self.assertNotIn("Đơn tạo hôm nay", content)
        self.assertNotIn(self.ingredient.name, content)
        self.assertNotIn(self.order.order_code, content)
        for name in ("inventory:workspace", "orders:invoice_list", "orders:cash_shifts", "workforce:timesheet"):
            self.assertEqual(self.client.get(reverse(name), {"export": "pdf"}).status_code, 403)

    def test_invalid_dates_return_400_and_do_not_export_unfiltered_data(self):
        for name, params in [
            ("reports:dashboard", {"date_from": "bad", "date_to": self.today}),
            ("reports:dashboard", {"date_from": self.today, "date_to": self.today - timedelta(days=1)}),
            ("workforce:timesheet", {"start": self.today, "end": self.today + timedelta(days=100)}),
            ("workforce:schedules", {"start": "bad", "end": self.today}),
        ]:
            with self.subTest(route=name, params=params), patch("core.pdf.render_pdf") as renderer:
                self.assertEqual(self.client.get(reverse(name), {"export": "pdf", **params}).status_code, 400)
                renderer.assert_not_called()

    def test_operating_report_matches_csv_including_past_invoice_refund(self):
        Invoice.objects.filter(pk=self.invoice.pk).update(closed_at=self.start - timedelta(days=2))
        params = {"date_from": self.today, "date_to": self.today}
        report = self.capture("reports:dashboard", params)
        details = next(section[3] for section in report.sections if section[0] == "table" and section[1].startswith("Chi tiết toàn bộ hóa đơn"))
        self.assertEqual(len(details), 1)
        self.assertEqual(details[0][3], "-30.000 đ")
        csv_response = self.client.get(reverse("reports:export_revenue"), params)
        rows = list(csv.DictReader(StringIO(csv_response.content.decode("utf-8-sig"))))
        self.assertEqual(sum(Decimal(row["Doanh thu"]) for row in rows), Decimal(-30000))
        self.assertIn("-30.000 đ", str(report.sections))

    def test_inventory_filter_and_daily_usage_export_all_pages(self):
        Ingredient.objects.create(code="PDF-OTHER", name="Không được lọt bộ lọc", unit="quả", stock_quantity=100)
        report = self.capture("inventory:workspace", {"q": "PDF-RICE", "low_stock": "on"})
        rows = next(section[3] for section in report.sections if section[0] == "table" and section[1] == "Nguyên liệu theo bộ lọc")
        self.assertEqual(len(rows), 1)
        self.assertIn(self.ingredient.name, str(rows))
        for index in range(31):
            InventoryTransaction.objects.create(ingredient=self.ingredient, transaction_type="EXPORT", quantity=1, stock_before=100, stock_after=99, note=f"Giao dịch {index}")
        report = self.capture("inventory:daily_usage", {"page": "2"})
        rows = next(section[3] for section in report.sections if section[0] == "table" and section[1] == "Toàn bộ giao dịch trong ngày")
        self.assertEqual(len(rows), 31)

    def test_invoice_export_has_all_filtered_pages(self):
        for i in range(30):
            order = Order.objects.create(order_code=f"PDF-ORDER-{i}")
            Invoice.objects.create(order=order, invoice_code=f"PDF-LIST-{i}", total=1000)
        report = self.capture("orders:invoice_list", {"q": "PDF-LIST-", "status": "UNPAID", "page": "2"})
        rows = report.sections[0][3]
        self.assertEqual(len(rows), 30)
        self.assertNotIn("HD-PDF", str(rows))

    def test_cashier_only_exports_own_shifts(self):
        self.client.force_login(self.cashier)
        report = self.capture("orders:cash_shifts")
        self.assertIn("pdf-cashier", str(report.sections))
        self.assertNotIn("pdf-other-cashier", str(report.sections))
        self.assertEqual(self.client.get(reverse("orders:cash_shift_detail", args=[self.other_shift.pk]), {"export": "pdf"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("orders:reconciliation"), {"export": "pdf"}).status_code, 403)

    def test_personal_schedule_cannot_export_other_employee(self):
        self.client.force_login(self.plain)
        report = self.capture("workforce:mine", {"employee": "999999999"})
        self.assertIn(self.employee.full_name, str(report.sections))
        self.assertNotIn("999999999", report.scope)

    def test_forecast_pdf_preserves_provenance_staleness_and_failure(self):
        report = self.capture("reports:order_forecast")
        content = str(report.sections)
        for required in ("MÔ PHỎNG", "chưa được cập nhật", "thất bại", "pdf-test-run", "91"):
            self.assertIn(required, content)

    def test_pdf_download_link_preserves_filters_and_removes_pagination(self):
        params = {"date_from": str(self.today), "date_to": str(self.today), "page": "2"}
        response = self.client.get(reverse("reports:dashboard"), params)
        parser = PDFLinkParser()
        parser.feed(response.content.decode())
        links = [url for url in parser.urls if "date_from=" in url]
        self.assertEqual(len(links), 1)
        self.assertIn(f"date_from={self.today}", links[0])
        self.assertNotIn("page=", links[0])
        self.assertPDF(self.client.get(reverse("reports:dashboard") + links[0]))

    def test_pdf_export_does_not_change_business_records(self):
        models = (Order, Invoice, Payment, InvoiceRefund, InventoryTransaction, Stocktake, Attendance, AttendanceLog, CashShift)
        before = [list(model.objects.values()) for model in models]
        for name, args in self.routes():
            self.assertPDF(self.client.get(reverse(name, args=args), {"export": "pdf"}))
        self.assertEqual(before, [list(model.objects.values()) for model in models])

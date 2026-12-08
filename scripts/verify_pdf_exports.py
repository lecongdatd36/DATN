"""Generate and render PDF samples against a disposable test database only.

Requires pypdf and PyMuPDF in addition to application dependencies.
Run: python scripts/verify_pdf_exports.py (defaults to local PostgreSQL tests).
"""
from contextlib import ExitStack
from datetime import timedelta
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "QLNH.test_settings")

import django
django.setup()

import pymupdf
from pypdf import PdfReader
from PIL import Image, ImageOps, ImageDraw
from django.db import connection
from django.test import Client
from django.test.runner import DiscoverRunner
from django.urls import reverse
from django.utils import timezone
from apps.reports.tests.test_pdf_exports import PDFExportTests, forecast_snapshot
from apps.orders.models import Invoice, Order
from apps.orders.finance_services import close_shift
from core.pdf import Report, render_pdf


def main():
    out = ROOT / "artifacts" / "pdf-export-qa"
    out.mkdir(parents=True, exist_ok=True)
    connection.settings_dict["TEST"]["NAME"] = f"test_qlnh_pdf_{uuid4().hex}"
    runner = DiscoverRunner(verbosity=0, interactive=False)
    runner.setup_test_environment()
    old = runner.setup_databases(aliases={"default"})
    results, page_images = [], []
    try:
        with ExitStack() as stack:
            for module in ("apps.reports.views", "apps.reports.forecast"):
                stack.enter_context(patch(f"{module}.get_order_forecast", return_value=forecast_snapshot()))
            PDFExportTests.setUpTestData()
            fixture = PDFExportTests()
            client = Client()
            client.force_login(fixture.manager)

            def save(name, data):
                path = out / f"{name}.pdf"
                path.write_bytes(data)
                reader = PdfReader(path)
                extracted = "\n".join(page.extract_text() for page in reader.pages)
                assert "CƠM QUÊ" in extracted, name
                assert "\ufffd" not in extracted, name
                path.with_suffix(".txt").write_text(extracted, encoding="utf-8")
                with pymupdf.open(path) as document:
                    for i, page in enumerate(document):
                        image_path = out / f"{name}-page-{i+1}.png"
                        page.get_pixmap(matrix=pymupdf.Matrix(1.4, 1.4)).save(image_path)
                        page_images.append(image_path)
                        # Check painted text stays within page bounds.
                        for block in page.get_text("blocks"):
                            assert block[0] >= 0 and block[1] >= 0 and block[2] <= page.rect.width + 1 and block[3] <= page.rect.height + 1, (name, i, block[:4])
                results.append({"report": name, "pages": len(reader.pages), "bytes": len(data)})

            def download(name, args=(), params=None):
                response = client.get(reverse(name, args=args), {"export": "pdf", **(params or {})})
                assert response.status_code == 200, (name, response.status_code)
                assert response["Content-Type"] == "application/pdf", name
                save(name.replace(":", "-") + ("-filtered" if params else ""), response.content)

            for name, args in fixture.routes():
                download(name, args)
            order = Order.objects.create(order_code="PDF-ESTIMATE", status="OPEN")
            download("sales:estimate_print", [order.pk])
            client.force_login(fixture.plain)
            download("workforce:mine")
            client.force_login(fixture.manager)
            close_shift(actor=fixture.cashier, shift_id=fixture.cash_shift.pk, revision=1, counted_amount=150000, note="Bàn giao ca thử nghiệm")
            response = client.get(reverse("orders:cash_shift_detail", args=[fixture.cash_shift.pk]), {"export": "pdf"})
            assert response.status_code == 200
            save("closed-cash-shift", response.content)
            for i in range(55):
                order = Order.objects.create(order_code=f"MULTIPAGE-{i}")
                Invoice.objects.create(order=order, invoice_code=f"MULTIPAGE-{i}", total=100000)
            download("orders:invoice_list", params={"q": "MULTIPAGE-", "page": "2"})
            with patch("apps.reports.views.get_order_forecast", return_value={"ready": False, "is_demo": True}):
                response = client.get(reverse("reports:order_forecast"), {"export": "pdf"})
                save("forecast-unavailable", response.content)
            report = Report("Kiểm tra bảng dài và tiếng Việt", "stress.pdf", wide=True)
            report.table("Nội dung dài hơn một trang", ["Mã", "Ghi chú"], [["Dòng dài", "Ghi chú tiếng Việt <b>nguyên văn</b> & dữ liệu " * 150]], widths=(1, 6))
            report.chart("Doanh thu 31 ngày, có ngày âm", [f"{i:02d}/12" for i in range(1, 32)], [-30000, 0] + [10000 * i for i in range(29)])
            save("long-content", render_pdf(report, exported_by="Nguyễn Đình Đạt"))
    finally:
        runner.teardown_databases(old)
        runner.teardown_test_environment()

    # Contact sheets for visual inspection; full-resolution pages remain alongside.
    for start in range(0, len(page_images), 6):
        batch = page_images[start:start+6]
        sheet = Image.new("RGB", (1800, 3 * 900), "#cbd5e1")
        draw = ImageDraw.Draw(sheet)
        for index, path in enumerate(batch):
            with Image.open(path) as source:
                preview = ImageOps.contain(source.convert("RGB"), (870, 850))
                x, y = (index % 2) * 900 + 15, (index // 2) * 900 + 30
                sheet.paste(preview, (x, y))
                draw.text((x, y - 20), path.stem, fill="black")
        sheet.save(out / f"contact-{start//6+1}.png")
    (out / "verification.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"reports": len(results), "pages": len(page_images), "output": str(out)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

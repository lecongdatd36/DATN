"""Server-side PDF reports, with embedded Vietnamese fonts and shared pagination."""
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from threading import Lock
import re
import unicodedata
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.utils.module_loading import import_string
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import CondPageBreak, Flowable, LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle


_font_lock = Lock()
BLUE = colors.HexColor("#163e69")


def text(value):
    if value is None or value == "":
        return "-"
    # Treat all database content as text, including strings resembling markup.
    value = unicodedata.normalize("NFC", str(value))
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value).replace("\r\n", "\n")


def number(value, places=3):
    if value is None:
        return "-"
    result = f"{Decimal(str(value)):,.{places}f}".rstrip("0").rstrip(".") if places else f"{Decimal(str(value)):,.0f}"
    return result.replace(",", "_").replace(".", ",").replace("_", ".")


def money(value):
    return "-" if value is None else f"{number(value, 0)} đ"


def percentage(value):
    if type(value) not in (int, float, Decimal):
        return "Chưa có"
    rate = Decimal(str(value))
    return f"{number(rate * 100, 2)}%" if rate.is_finite() and 0 <= rate <= 1 else "Chưa có"


def day(value):
    return value.strftime("%d/%m/%Y") if isinstance(value, (date, datetime)) else text(value)


def moment(value):
    if not value:
        return "-"
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.strftime("%d/%m/%Y %H:%M:%S")


def username(user):
    return user.get_username() if user else "Hệ thống"


@dataclass
class Report:
    title: str
    filename: str
    scope: str = ""
    wide: bool = False
    sections: list = field(default_factory=list)

    def note(self, value):
        self.sections.append(("note", text(value)))
        return self

    def table(self, title, headers, rows, *, widths=None, numeric=()):
        self.sections.append(("table", title, list(headers), [list(row) for row in rows], widths, numeric))
        return self

    def chart(self, title, labels, values, *, formatter=number):
        self.sections.append(("chart", title, list(labels), list(values), formatter))
        return self


def _fonts():
    with _font_lock:
        if "CQSans" not in pdfmetrics.getRegisteredFontNames():
            root = Path(__file__).resolve().parent / "pdf_fonts"
            pdfmetrics.registerFont(TTFont("CQSans", str(root / "DejaVuSans.ttf")))
            pdfmetrics.registerFont(TTFont("CQSans-Bold", str(root / "DejaVuSans-Bold.ttf")))
            pdfmetrics.registerFontFamily("CQSans", normal="CQSans", bold="CQSans-Bold",
                                          italic="CQSans", boldItalic="CQSans-Bold")


class _Bars(Flowable):
    """Compact vector chart, including negative revenue after refunds."""
    def __init__(self, labels, values, width, formatter, domain=None):
        super().__init__()
        self.labels, self.values = labels, [float(v) for v in values]
        self.width, self.height = width, len(labels) * 18 + 12
        self.formatter = formatter
        self.domain = domain or (min([0] + self.values), max([0] + self.values))

    def split(self, availWidth, availHeight):
        count = int((availHeight - 12) // 18)
        if count < 1:
            return []
        return [_Bars(self.labels[:count], self.values[:count], self.width, self.formatter, self.domain),
                _Bars(self.labels[count:], self.values[count:], self.width, self.formatter, self.domain)]

    def draw(self):
        canvas = self.canv
        left, right = min(100, self.width * .25), 100
        span = self.width - left - right
        low, high = self.domain
        scale = span / (high - low) if high != low else 0
        origin = left - low * scale
        for index, (label, value) in enumerate(zip(self.labels, self.values)):
            y = self.height - (index + 1) * 18
            canvas.setFont("CQSans", 8)
            canvas.setFillColor(colors.HexColor("#334155"))
            canvas.drawString(0, y, text(label))
            canvas.setFillColor(BLUE if value >= 0 else colors.HexColor("#b91c1c"))
            canvas.rect(min(origin, origin + value * scale), y - 2, abs(value * scale), 10, fill=1, stroke=0)
            canvas.setFillColor(colors.HexColor("#334155"))
            canvas.drawRightString(self.width, y, self.formatter(value))
        canvas.setStrokeColor(colors.HexColor("#94a3b8"))
        canvas.line(origin, 4, origin, self.height)


def render_pdf(report, *, exported_by="", exported_at=None):
    _fonts()
    exported_at = exported_at or timezone.now()
    output = BytesIO()
    page_size = landscape(A4) if report.wide else A4
    document = SimpleDocTemplate(output, pagesize=page_size, rightMargin=14 * mm,
                                 leftMargin=14 * mm, topMargin=21 * mm, bottomMargin=18 * mm,
                                 title=text(report.title), author="Cơm Quê", pageCompression=1)
    body = ParagraphStyle("CQBody", fontName="CQSans", fontSize=8.5, leading=12, spaceAfter=7,
                          textColor=colors.HexColor("#263445"), splitLongWords=True)
    title_style = ParagraphStyle("CQTitle", parent=body, fontName="CQSans-Bold", fontSize=19,
                                 leading=25, spaceAfter=10)
    heading = ParagraphStyle("CQHeading", parent=body, fontName="CQSans-Bold", fontSize=11,
                             leading=15, spaceBefore=12, spaceAfter=7)
    cell = ParagraphStyle("CQCell", parent=body, fontSize=8, leading=11, spaceAfter=0)
    head_cell = ParagraphStyle("CQHeadCell", parent=cell, fontName="CQSans-Bold", textColor=colors.white)
    right_cell = ParagraphStyle("CQRightCell", parent=cell, alignment=TA_RIGHT)

    def paragraph(value, style=body):
        return Paragraph(escape(text(value)).replace("\n", "<br/>"), style)

    story = [paragraph(report.title, title_style)]
    if report.scope:
        story.append(paragraph(report.scope))
    story.append(paragraph(f"Xuất lúc: {moment(exported_at)} (giờ Việt Nam)    Người xuất: {exported_by}"))
    for section in report.sections:
        kind = section[0]
        if kind == "note":
            story.append(paragraph(section[1]))
        elif kind == "table":
            _, label, headers, rows, widths, numeric = section
            # Keep room for the heading and first rows, without wrapping an
            # entire multi-page table in KeepTogether (which creates blank covers).
            story.extend([CondPageBreak(110), paragraph(label, heading)])
            if not rows:
                story.append(paragraph("Không có dữ liệu phù hợp."))
                continue
            weights = widths or [1] * len(headers)
            column_widths = [document.width * weight / sum(weights) for weight in weights]
            cells = [[paragraph(value, head_cell) for value in headers]]
            cells.extend([paragraph(value, right_cell if index in numeric else cell)
                          for index, value in enumerate(row)] for row in rows)
            table = LongTable(cells, colWidths=column_widths, repeatRows=1, hAlign="LEFT",
                              splitByRow=1, splitInRow=1)
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), BLUE),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LINEBELOW", (0, 0), (-1, 0), .5, BLUE),
                ("LINEBELOW", (0, 1), (-1, -1), .25, colors.HexColor("#dbe3ec")),
            ]))
            story.extend([table, Spacer(1, 7)])
        elif kind == "chart" and section[2]:
            _, label, labels, values, formatter = section
            story.extend([CondPageBreak(100), paragraph(label, heading), _Bars(labels, values, document.width, formatter), Spacer(1, 8)])

    def decorate(canvas, doc):
        canvas.saveState()
        canvas.setFont("CQSans-Bold", 9)
        canvas.setFillColor(BLUE)
        canvas.drawString(doc.leftMargin, page_size[1] - 13 * mm, "CƠM QUÊ")
        canvas.setStrokeColor(colors.HexColor("#dbe3ec"))
        canvas.line(doc.leftMargin, page_size[1] - 16 * mm, page_size[0] - doc.rightMargin, page_size[1] - 16 * mm)
        canvas.setFont("CQSans", 8)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(doc.leftMargin, 10 * mm, "Báo cáo từ hệ thống quản lý nhà hàng")
        canvas.drawRightString(page_size[0] - doc.rightMargin, 10 * mm, f"Trang {doc.page}")
        canvas.restoreState()

    document.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return output.getvalue()


def pdf_response(request, report):
    response = HttpResponse(render_pdf(report, exported_by=username(request.user)), content_type="application/pdf")
    response["Content-Disposition"] = content_disposition_header(True, report.filename)
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def invalid_filters(context):
    return any(context.get(key) is not None and context[key].is_bound and not context[key].is_valid()
               for key in ("filter_form", "filters"))


class PDFExportMixin:
    """Uses the already permission-checked page context; never performs mutations."""
    pdf_builder = ""

    def render_to_response(self, context, **response_kwargs):
        if self.request.method == "GET" and self.request.GET.get("export") == "pdf":
            if invalid_filters(context):
                return HttpResponse("Bộ lọc không hợp lệ. Vui lòng kiểm tra lại.", status=400, content_type="text/plain; charset=utf-8")
            builder = import_string(self.pdf_builder)
            return pdf_response(self.request, builder(context, self.request))
        return super().render_to_response(context, **response_kwargs)


def render_report(request, template_name, context, builder):
    from django.shortcuts import render
    if request.method == "GET" and request.GET.get("export") == "pdf":
        if invalid_filters(context):
            return HttpResponse("Bộ lọc không hợp lệ. Vui lòng kiểm tra lại.", status=400, content_type="text/plain; charset=utf-8")
        return pdf_response(request, import_string(builder)(context, request))
    return render(request, template_name, context)

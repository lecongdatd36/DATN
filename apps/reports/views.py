import csv
from datetime import datetime, time, timedelta
from django.contrib.auth.mixins import AccessMixin
from django.http import HttpResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views import View
from django.views.generic import TemplateView

from core.pdf import PDFExportMixin

from .forms import ReportFilterForm
from .forecast import get_order_forecast
from .permissions import has_report_permission
from .selectors import REVENUE_LEDGER_HEADERS, revenue_ledger_rows, report_data


class ReportPermissionMixin(AccessMixin):
    def dispatch(self, request, *args, **kwargs):
        if not has_report_permission(request.user):
            return self.handle_no_permission()
        return super().dispatch(request, *args, **kwargs)


@method_decorator(never_cache, name="dispatch")
class AIQualityView(ReportPermissionMixin, PDFExportMixin, TemplateView):
    pdf_builder = "apps.reports.pdf_exports.quality_report"
    template_name = "reports/ai_quality.html"

    def get_context_data(self, **kwargs):
        from django.conf import settings
        from django.db.models.functions import TruncDate
        from apps.orders.models import Order
        from ai_tools.inference import InvalidAprioriModel, load_model
        from ai_tools.quality import assess_model_quality
        try:
            model = load_model(settings.APRIORI_MODEL_PATH)
        except (OSError, InvalidAprioriModel):
            model = {}
        quality = assess_model_quality(model, min_train=settings.APRIORI_MIN_TRAIN_BASKETS,
            min_eligible=settings.APRIORI_MIN_EVALUATION_BASKETS)
        data = Order.objects.filter(status="COMPLETED", split_root__isnull=True,
            invoice__status="PAID", invoice__refunded_amount=0)
        days = data.annotate(day=TruncDate("invoice__closed_at")).values("day").distinct().count()
        return super().get_context_data(model=model, quality=quality, paid_visit_count=data.count(), observed_days=days,
            quality_gate_enabled=settings.APRIORI_QUALITY_GATE_ENABLED, **kwargs)


@method_decorator(never_cache, name="dispatch")
class AITransactionsExportView(ReportPermissionMixin, View):
    def get(self, request):
        if request.GET.get("export") == "pdf":
            from core.pdf import pdf_response
            from .pdf_exports import transactions_report
            return pdf_response(request, transactions_report({}, request))
        from apps.orders.ai_export import transaction_rows
        from ai_tools.schema import TRANSACTION_FIELDS
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="transactions-ai.csv"'
        response["Cache-Control"] = "no-store"
        response.write("\ufeff")
        writer = csv.DictWriter(response, fieldnames=TRANSACTION_FIELDS)
        writer.writeheader()
        for row in transaction_rows(end_at=timezone.now()):
            writer.writerow(row)
        return response


def _period_bounds(date_from, date_to):
    current_tz = timezone.get_current_timezone()
    start_at = timezone.make_aware(datetime.combine(date_from, time.min), current_tz)
    end_at = timezone.make_aware(datetime.combine(date_to + timedelta(days=1), time.min), current_tz)
    return start_at, end_at


def _filter_form(request):
    if any(key != "export" for key in request.GET):
        return ReportFilterForm(request.GET)
    date_from, date_to = ReportFilterForm.default_period()
    return ReportFilterForm(initial={"date_from": date_from, "date_to": date_to})


class ReportDashboardView(ReportPermissionMixin, PDFExportMixin, TemplateView):
    pdf_builder = "apps.reports.pdf_exports.operational_report"
    template_name = "reports/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        form = _filter_form(self.request)
        context["filter_form"] = form
        context["order_forecast"] = get_order_forecast()
        if form.is_bound:
            if not form.is_valid():
                return context
            date_from = form.cleaned_data["date_from"]
            date_to = form.cleaned_data["date_to"]
        else:
            date_from, date_to = ReportFilterForm.default_period()
        start_at, end_at = _period_bounds(date_from, date_to)
        context.update(report_data(start_at, end_at))
        context.update({"report_ready": True, "date_from": date_from, "date_to": date_to})
        return context


@method_decorator(never_cache, name='dispatch')
class OrderForecastView(ReportPermissionMixin, PDFExportMixin, TemplateView):
    pdf_builder = "apps.reports.pdf_exports.forecast_report"
    template_name = 'reports/order_forecast.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        forecast = get_order_forecast()
        context['order_forecast'] = forecast
        if forecast['ready']:
            maximum = max(row['orders'] for row in forecast['rows'])
            context['forecast_chart'] = [dict(row, percent=row['orders']/maximum*100 if maximum else 0) for row in forecast['rows']]
            context['forecast_total'] = sum(row['orders'] for row in forecast['rows'])
        return context


class RevenueExportView(ReportPermissionMixin, View):
    def get(self, request):
        form = ReportFilterForm(request.GET)
        if not form.is_valid():
            response = HttpResponse("Khoảng ngày không hợp lệ.", content_type="text/plain; charset=utf-8", status=400)
            return response
        date_from = form.cleaned_data["date_from"]
        date_to = form.cleaned_data["date_to"]
        start_at, end_at = _period_bounds(date_from, date_to)

        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="doanh-thu-{date_from:%Y%m%d}-{date_to:%Y%m%d}.csv"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(REVENUE_LEDGER_HEADERS)
        writer.writerows(revenue_ledger_rows(start_at, end_at))
        return response

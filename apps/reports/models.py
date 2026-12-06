from django.db import models


class OrderForecastPublication(models.Model):
    """One atomically replaced, validated forecast per independent data source."""

    source = models.CharField(
        max_length=24, primary_key=True,
        choices=(("mo_phong", "Mô phỏng"), ("application_export", "Dữ liệu ứng dụng"),
                 ("bootstrap_live", "Lịch sử ban đầu + ứng dụng")),
    )
    manifest = models.JSONField(default=dict)
    metadata = models.JSONField(default=dict)
    forecast_rows = models.JSONField(default=list)
    payload_sha256 = models.CharField(max_length=64, blank=True)
    last_failure_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        verbose_name = "Kết quả dự báo số đơn"

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("reports", "0001_seed_report_permission")]

    operations = [
        migrations.CreateModel(
            name="OrderForecastPublication",
            fields=[
                ("source", models.CharField(choices=[("mo_phong", "Mô phỏng"), ("application_export", "Dữ liệu ứng dụng")], max_length=24, primary_key=True, serialize=False)),
                ("manifest", models.JSONField(default=dict)),
                ("metadata", models.JSONField(default=dict)),
                ("forecast_rows", models.JSONField(default=list)),
                ("payload_sha256", models.CharField(blank=True, max_length=64)),
                ("last_failure_at", models.DateTimeField(blank=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"verbose_name": "Kết quả dự báo số đơn", "default_permissions": ()},
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("reports", "0002_orderforecastpublication")]

    operations = [
        migrations.AlterField(
            model_name="orderforecastpublication", name="source",
            field=models.CharField(
                max_length=24, primary_key=True, serialize=False,
                choices=[("mo_phong", "Mô phỏng"),
                         ("application_export", "Dữ liệu ứng dụng"),
                         ("bootstrap_live", "Lịch sử ban đầu + ứng dụng")],
            ),
        ),
    ]

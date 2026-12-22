"""Extend the existing restaurant model with the owner's requested second floor."""
from django.db import migrations


def add_second_floor(apps, schema_editor):
    Area = apps.get_model("seating", "Area")
    Table = apps.get_model("seating", "DiningTable")
    areas = Area.objects.using(schema_editor.connection.alias)
    tables = Table.objects.using(schema_editor.connection.alias)
    # Only extend the existing restaurant catalog; don't seed an empty database.
    if not areas.filter(name="Tầng trệt").exists():
        return
    area, _ = areas.get_or_create(name="Lầu 2", defaults={"floor": 2, "window_side": "right", "is_active": True})
    if area.floor != 2:
        raise RuntimeError("Khu vực Lầu 2 đang có cấu hình tầng khác; cần kiểm tra trước khi thêm bàn.")
    for code, capacity, column, row, position in [
        ("L201", 4, 2, 2, "CENTER"), ("L202", 4, 5, 2, "WINDOW"),
        ("L203", 6, 2, 5, "PRIVATE"), ("L204", 8, 5, 5, "WINDOW"),
    ]:
        occupied = tables.filter(area_id=area.pk, is_active=True, map_column=column, map_row=row).exists()
        table, _ = tables.get_or_create(code=code, defaults={"area_id": area.pk, "capacity": capacity,
            "position": position, "map_column": None if occupied else column, "map_row": None if occupied else row,
            "is_active": True, "status": "AVAILABLE"})
        if table.area_id != area.pk:
            raise RuntimeError(f"Mã bàn {code} đã được dùng ở khu vực khác.")


class Migration(migrations.Migration):
    dependencies = [("seating", "0007_design_restaurant_floor_plan")]
    operations = [migrations.RunPython(add_second_floor, migrations.RunPython.noop)]

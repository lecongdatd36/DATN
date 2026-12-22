"""Initial restaurant model requested by the owner; retain custom table layouts."""
from django.db import migrations


def design_restaurant(apps, schema_editor):
    Area = apps.get_model("seating", "Area")
    Table = apps.get_model("seating", "DiningTable")
    alias = schema_editor.connection.alias
    areas = Area.objects.using(alias)
    tables = Table.objects.using(alias)
    layouts = {
        "Tầng trệt": (0, "left", {"T01": (2, 2, "WINDOW"), "T02": (5, 2, "CENTER"), "T03": (2, 5, "WINDOW"), "T04": (5, 5, "ENTRANCE")}),
        "Lầu 1": (1, "right", {"L01": (2, 2, "CENTER"), "L02": (5, 2, "WINDOW"), "L03": (2, 5, "PRIVATE"), "L04": (5, 5, "WINDOW")}),
        "Phòng VIP": (0, "right", {"VIP01": (3, 2, "PRIVATE"), "VIP02": (3, 5, "PRIVATE")}),
    }
    for name, (floor, window, positions) in layouts.items():
        area = areas.filter(name=name).first()
        if not area:
            continue
        if not area.window_side:
            areas.filter(pk=area.pk).update(floor=floor, window_side=window)
        for code, (column, row, position) in positions.items():
            if tables.filter(area_id=area.pk, is_active=True, map_column=column, map_row=row).exists():
                continue
            tables.filter(area_id=area.pk, code=code, map_column__isnull=True, map_row__isnull=True).update(
                map_column=column, map_row=row, position=position)


class Migration(migrations.Migration):
    dependencies = [("seating", "0006_infer_named_floors")]
    operations = [migrations.RunPython(design_restaurant, migrations.RunPython.noop)]

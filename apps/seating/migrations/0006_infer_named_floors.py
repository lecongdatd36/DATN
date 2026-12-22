import re

from django.db import migrations


def infer_named_floors(apps, schema_editor):
    Area = apps.get_model("seating", "Area")
    areas = Area.objects.using(schema_editor.connection.alias)
    for area in areas.filter(floor=0).iterator():
        match = re.fullmatch(r"(?:tầng|lầu)\s+([1-9][0-9]?)", " ".join(area.name.lower().split()))
        if match:
            areas.filter(pk=area.pk, floor=0).update(floor=int(match.group(1)))


class Migration(migrations.Migration):
    dependencies = [("seating", "0005_area_floor_area_window_side_diningtable_map_column_and_more")]
    operations = [migrations.RunPython(infer_named_floors, migrations.RunPython.noop)]

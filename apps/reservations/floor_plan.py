"""Public seating snapshots contain layout and availability, never guest details."""
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.bookings.forms import PublicAvailabilityForm
from apps.bookings.selectors import recommended_tables
from apps.seating.models import DiningTable


@never_cache
@require_GET
def floor_plan(request):
    form = PublicAvailabilityForm(request.GET)
    if not form.is_valid():
        return JsonResponse({"errors": form.errors.get_json_data()}, status=400)
    data = form.cleaned_data
    available = {row.table.pk for row in recommended_tables(
        starts_at=data["starts_at"], ends_at=data["ends_at"], party_size=data["party_size"],
        area_id=data["area"].pk if data.get("area") else None,
    )}
    tables = DiningTable.objects.select_related("area").filter(is_active=True, area__is_active=True)
    if data.get("area"):
        tables = tables.filter(area=data["area"])
    areas = {}
    for table in tables.order_by("area__floor", "area__name", "code", "pk"):
        area = areas.setdefault(table.area_id, {
            "id": table.area_id, "name": table.area.name, "floor": table.area.floor,
            "floor_label": f"Tầng {table.area.floor}" if table.area.floor else "Tầng trệt",
            "window_side": table.area.window_side, "tables": [],
        })
        state = "available" if table.pk in available else "unavailable"
        if table.capacity < data["party_size"]:
            state = "too_small"
        area["tables"].append({
            "id": table.pk, "code": table.code, "capacity": table.capacity,
            "position": table.position, "position_label": table.get_position_display(),
            "column": table.map_column, "row": table.map_row, "state": state,
        })
    return JsonResponse({"areas": list(areas.values()), "ends_at": data["ends_at"].isoformat()})

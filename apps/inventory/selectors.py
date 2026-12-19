from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Cast, Round
from django.utils import timezone

from .models import InventoryTransaction, Stocktake, WasteRecord


def stocktake_shortage_filter():
    return Q(transaction_type=InventoryTransaction.Type.STOCKTAKE, stock_after__lt=F("stock_before"))


def stocktake_shortages():
    """Read the posted stock adjustment; never create another stock deduction."""
    quantity_field = DecimalField(max_digits=20, decimal_places=3)
    money_field = DecimalField(max_digits=20, decimal_places=0)
    return InventoryTransaction.objects.filter(stocktake_shortage_filter()).annotate(
        shortage_quantity=ExpressionWrapper(F("stock_before") - F("stock_after"), output_field=quantity_field),
    ).annotate(
        shortage_cost=Cast(Round(ExpressionWrapper(
            F("shortage_quantity") * F("unit_cost"),
            output_field=DecimalField(max_digits=30, decimal_places=3),
        )), output_field=money_field),
    )


@dataclass
class StocktakeWasteRow:
    pk: int
    waste_code: str
    ingredient: object
    quantity: Decimal
    total_cost: Decimal
    note: str
    recorded_by: object
    created_at: datetime
    stocktake_id: int | None

    def get_reason_display(self):
        return "Thiếu qua kiểm kê"


def inventory_waste_records(*, limit=None):
    """Merge manual losses and stocktake shortages, including historical entries."""
    manual = WasteRecord.objects.select_related("ingredient", "recorded_by").order_by("-created_at", "-pk")
    shortages = stocktake_shortages().select_related("ingredient", "performed_by").order_by("-created_at", "-pk")
    if limit is not None:
        manual, shortages = manual[:limit], shortages[:limit]
    shortages = list(shortages)
    codes = dict(Stocktake.objects.filter(
        pk__in=[entry.source_id for entry in shortages if entry.source_type == "STOCKTAKE"]
    ).values_list("pk", "stocktake_code"))
    rows = list(manual)
    for entry in shortages:
        stocktake_id = entry.source_id if entry.source_type == "STOCKTAKE" and entry.source_id in codes else None
        rows.append(StocktakeWasteRow(
            pk=entry.pk, waste_code=codes.get(stocktake_id) or f"KK-GD{entry.pk}",
            ingredient=entry.ingredient, quantity=entry.shortage_quantity, total_cost=entry.shortage_cost,
            note=entry.note, recorded_by=entry.performed_by, created_at=entry.created_at,
            stocktake_id=stocktake_id,
        ))
    rows.sort(key=lambda row: (row.created_at, row.pk), reverse=True)
    return rows if limit is None else rows[:limit]


def daily_ingredient_usage(*, day=None):
    day = day or timezone.localdate()
    start = timezone.make_aware(datetime.combine(day, time.min))
    end = timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min))
    types = InventoryTransaction.Type
    transactions = InventoryTransaction.objects.filter(
        created_at__gte=start, created_at__lt=end,
    ).filter(Q(transaction_type__in=(types.SALE_USAGE, types.EXPORT, types.SALE_RETURN, types.WASTE))
             | stocktake_shortage_filter())
    quantity_field = DecimalField(max_digits=20, decimal_places=3)
    rows = list(transactions.order_by().values(
        "ingredient_id", "ingredient__code", "ingredient__name", "ingredient__unit",
    ).annotate(
        sale_quantity=Sum("quantity", filter=Q(transaction_type=types.SALE_USAGE), default=0, output_field=quantity_field),
        export_quantity=Sum("quantity", filter=Q(transaction_type=types.EXPORT), default=0, output_field=quantity_field),
        return_quantity=Sum("quantity", filter=Q(transaction_type=types.SALE_RETURN), default=0, output_field=quantity_field),
        waste_quantity=(Sum("quantity", filter=Q(transaction_type=types.WASTE), default=0, output_field=quantity_field)
                        + Sum(F("stock_before") - F("stock_after"), filter=stocktake_shortage_filter(),
                              default=0, output_field=quantity_field)),
        transaction_count=Count("pk"),
    ).order_by("ingredient__name", "ingredient_id"))
    for row in rows:
        row["used_quantity"] = row["sale_quantity"] + row["export_quantity"] - row["return_quantity"]
    return {
        "usage_day": day,
        "usage_rows": rows,
        "used_ingredient_count": sum(row["sale_quantity"] + row["export_quantity"] > Decimal(0) for row in rows),
        "usage_transaction_count": sum(row["transaction_count"] for row in rows),
        "usage_transactions": transactions.select_related("ingredient", "performed_by"),
    }

import re
from decimal import Decimal
from django.db.models import Q
from apps.seating.models import Area
from .models import Invoice, Order, OrderItem


def order_list(*, q="", status=""):
    result = Order.objects.select_related("booking__table", "table", "customer", "employee").prefetch_related("items")
    if q:
        criteria = Q(booking__table__code__icontains=q) | Q(booking__customer_name__icontains=q) | Q(table__code__icontains=q) | Q(customer__full_name__icontains=q)
        match = re.fullmatch(r"DH([0-9]{1,18})", q, re.IGNORECASE)
        if match:
            criteria |= Q(pk=int(match.group(1)))
        result = result.filter(criteria)
    if not status:
        result = result.exclude(status__in=(Order.Status.COMPLETED, Order.Status.CANCELLED))
    elif status != "all":
        result = result.filter(status=status)
    return result


def kitchen_items(*, q="", status=""):
    result = OrderItem.objects.select_related("order__booking__table", "order__table", "dish").filter(order__status__in=(Order.Status.OPEN, Order.Status.IN_PROGRESS),
        status__in=(OrderItem.Status.PENDING, OrderItem.Status.COOKING, OrderItem.Status.READY)).order_by("sent_at", "pk")
    if q:
        criteria = Q(dish_name__icontains=q) | Q(order__booking__table__code__icontains=q) | Q(order__table__code__icontains=q)
        match = re.fullmatch(r"DH([0-9]{1,18})", q, re.IGNORECASE)
        if match:
            criteria |= Q(order_id=int(match.group(1)))
        result = result.filter(criteria)
    if status:
        result = result.filter(status=status)
    return result


def payable_table_orders(*, area_id=None):
    from .services import payment_previews

    queryset = (
        Order.objects.filter(
            status__in=(Order.Status.OPEN, Order.Status.IN_PROGRESS, Order.Status.PAYMENT_REQUESTED),
        )
        .select_related("table__area", "customer", "invoice")
        .prefetch_related("items")
        .order_by("table__area__name", "table__code", "pk")
    )
    if area_id:
        queryset = queryset.filter(table__area_id=area_id)

    ready = []
    for order in queryset:
        items = [item for item in order.items.all() if item.status != OrderItem.Status.CANCELLED]
        if not items or any(item.status != OrderItem.Status.SERVED for item in items):
            continue
        invoice = getattr(order, "invoice", None)
        if invoice and invoice.status != Invoice.Status.UNPAID:
            continue
        ready.append(order)
    previews = payment_previews(ready)
    payable = []
    for order in ready:
        preview = previews[order.pk]
        remaining = preview["due"]
        if remaining <= Decimal("0"):
            continue
        order.payable_amount = remaining
        order.discount_amount_preview = preview["discount"]
        payable.append(order)
    return payable


def payment_areas():
    return Area.objects.filter(is_active=True).order_by("name", "pk")

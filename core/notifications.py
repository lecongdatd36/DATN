"""Live counts of outstanding work, restricted to the current user's menu."""

from datetime import timedelta

from django.db.models import F
from django.urls import reverse
from django.utils import timezone

from core.query_stats import queryset_counts

from apps.bookings.models import Booking, BookingSettings
from apps.inventory.models import Ingredient
from apps.orders.models import (
    Order, OrderItem, PaymentRequest, QRCheckInRequest, QROrderRequest, QRServiceRequest,
)
from apps.seating.models import DiningTable


def pending_booking_requests():
    now = timezone.now()
    grace = BookingSettings.objects.values_list("no_show_grace_minutes", flat=True).get(pk=1)
    return Booking.objects.filter(
        is_walk_in=False, status=Booking.Status.PENDING, ends_at__gt=now,
        starts_at__gt=now - timedelta(minutes=grace),
    )


def notification_snapshot(access, *, mobile=False):
    counts = dict.fromkeys(("bookings", "sales", "tasks", "payments", "kitchen", "inventory", "tables"), 0)
    entries = []
    now = timezone.now()
    active = (Order.Status.OPEN, Order.Status.IN_PROGRESS)
    queries = {}
    if access['can_view_orders'] and access['can_manage_orders']:
        queries["ready"] = OrderItem.objects.filter(order__status__in=active, status=OrderItem.Status.READY)
        queries["checkins"] = QRCheckInRequest.objects.filter(
            status=QRCheckInRequest.Status.WAITING_CONFIRMATION, expires_at__gt=now,
        )
        queries["qr_orders"] = QROrderRequest.objects.filter(
            status=QROrderRequest.Status.WAITING_CONFIRMATION, order__status__in=active,
        )
        queries["service"] = QRServiceRequest.objects.filter(
            status=QRServiceRequest.Status.WAITING, order__status__in=active,
        )
    if access['can_work_kitchen']:
        queries["kitchen"] = OrderItem.objects.filter(order__status__in=active, status=OrderItem.Status.PENDING)
    if access["can_view_orders"] and access["can_collect_payments"]:
        queries["payments"] = PaymentRequest.objects.filter(
            status=PaymentRequest.Status.WAITING, order__status=Order.Status.PAYMENT_REQUESTED,
        )
    if access["can_view_inventory"]:
        queries["inventory"] = Ingredient.objects.filter(
            is_active=True, stock_quantity__lte=F("low_stock_threshold"),
        )
    if access["can_view_tables"] and (access["can_manage_orders"] or access["can_manage_seating"]):
        queries["tables"] = DiningTable.objects.filter(
            is_active=True, area__is_active=True, status=DiningTable.Status.CLEANING,
        )
    if access["can_view_bookings"]:
        grace = BookingSettings.objects.values_list("no_show_grace_minutes", flat=True).get(pk=1)
        cutoff = now - timedelta(minutes=grace)
        queries["bookings"] = Booking.objects.filter(
            is_walk_in=False, status=Booking.Status.PENDING, ends_at__gt=now, starts_at__gt=cutoff,
        )
        if access["can_manage_bookings"]:
            queries["late_arrivals"] = Booking.objects.filter(
                is_walk_in=False, status__in=(Booking.Status.PENDING, Booking.Status.CONFIRMED),
                starts_at__lte=cutoff, ends_at__gt=now,
            )
    totals = queryset_counts(queries)

    def add(key, group, label, count, url):
        if mobile:
            if key == "bookings" and access.get("can_manage_bookings"):
                url = reverse("sales:mobile") + "?page=tasks&bookings=pending#m-bookings"
            elif key == "tables":
                url = reverse("sales:mobile")
        entries.append({"key": key, "label": label, "count": count, "url": url})
        counts[group] += count

    if access["can_view_bookings"]:
        add("bookings", "bookings", "Đặt bàn chờ xác nhận", totals["bookings"], reverse("bookings:list") + "?status=PENDING")
        if access["can_manage_bookings"]:
            add(
                "late_arrivals", "bookings", "Khách quá giờ hẹn — cần gọi xác nhận",
                totals["late_arrivals"], reverse("bookings:list") + "?late_arrival=1",
            )

    if access["can_view_orders"] and access["can_manage_orders"]:
        tasks_url = reverse("sales:mobile") + "?page=tasks"
        add("checkins", "sales", "Khách chờ nhận bàn QR", totals["checkins"], tasks_url + "#m-requests")
        add("qr_orders", "sales", "Gọi món QR chờ duyệt", totals["qr_orders"], tasks_url + "#m-requests")
        add("service", "sales", "Yêu cầu phục vụ", totals["service"], tasks_url + "#m-requests")
        add("ready", "sales", "Món chờ mang ra", totals["ready"], tasks_url + "#m-ready")
    counts["tasks"] = counts["sales"]

    if access["can_view_orders"] and access["can_collect_payments"]:
        add("payments", "payments", "Yêu cầu thanh toán", totals["payments"], reverse("sales:mobile") + "?page=tasks#m-payments")
        counts["sales"] += counts["payments"]

    if access["can_work_kitchen"]:
        add("kitchen", "kitchen", "Món chờ bếp chế biến", totals["kitchen"], reverse("kitchen:workspace") + "#pending")

    if access["can_view_inventory"]:
        add("inventory", "inventory", "Nguyên liệu sắp hết", totals["inventory"], reverse("inventory:workspace") + "?low_stock=on")

    if access["can_view_tables"] and (access["can_manage_orders"] or access["can_manage_seating"]):
        add("tables", "tables", "Bàn cần dọn", totals["tables"], reverse("seating:table_list") + "?status=cleaning")

    counts["total"] = sum(entry["count"] for entry in entries)
    return {"counts": counts, "entries": entries}

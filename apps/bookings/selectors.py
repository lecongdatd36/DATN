import re
from datetime import timedelta
from django.core.exceptions import ValidationError
from django.db.models import Case, DateTimeField, F, Q, When
from django.db.models.functions import Coalesce
from django.utils import timezone
from apps.seating.models import DiningTable
from apps.customers.validators import normalize_phone
from .models import Booking, BookingSettings
from .table_ranking import rank_tables


BLOCKING_STATUSES = (Booking.Status.PENDING, Booking.Status.CONFIRMED, Booking.Status.SEATED)


def default_duration_minutes():
    return BookingSettings.objects.get(pk=1).default_duration_minutes


def no_show_deadline(booking):
    grace = BookingSettings.objects.values_list("no_show_grace_minutes", flat=True).get(pk=1)
    return booking.starts_at + timedelta(minutes=grace)


def late_arrival_cutoff(*, at=None):
    grace = BookingSettings.objects.values_list("no_show_grace_minutes", flat=True).get(pk=1)
    return (at or timezone.now()) - timedelta(minutes=grace)


def next_booking(booking):
    return Booking.objects.filter(
        table_id=booking.table_id, status__in=(Booking.Status.PENDING, Booking.Status.CONFIRMED),
        ends_at__gt=timezone.now(), starts_at__gte=booking.ends_at,
    ).exclude(pk=booking.pk).order_by("starts_at", "pk").first()


def overdue_bookings():
    return Booking.objects.select_related("table").filter(status=Booking.Status.SEATED, ends_at__lte=timezone.now()).order_by("ends_at", "pk")


def overlapping_bookings(*, starts_at, ends_at, table_id=None, exclude_id=None):
    result = Booking.objects.annotate(effective_start=Case(
        When(status=Booking.Status.SEATED, then=Coalesce("seated_at", "starts_at")),
        default=F("starts_at"), output_field=DateTimeField(),
    )).filter(status__in=BLOCKING_STATUSES, effective_start__lt=ends_at, ends_at__gt=starts_at).exclude(
        status="PENDING", online_reservation__status="WAITING", online_reservation__hold_expires_at__lte=timezone.now())
    if table_id is not None:
        result = result.filter(table_id=table_id)
    if exclude_id is not None:
        result = result.exclude(pk=exclude_id)
    return result


def protected_bookings():
    # A seated party still occupies its table even if its planned end has passed.
    return Booking.objects.filter(Q(status=Booking.Status.SEATED) | Q(status__in=(Booking.Status.PENDING, Booking.Status.CONFIRMED), ends_at__gt=timezone.now())).exclude(
        status="PENDING", online_reservation__status="WAITING", online_reservation__hold_expires_at__lte=timezone.now())


def available_tables(*, starts_at, ends_at, party_size, exclude_id=None):
    busy = overlapping_bookings(starts_at=starts_at, ends_at=ends_at, exclude_id=exclude_id).values("table_id")
    result = DiningTable.objects.select_related("area").filter(is_active=True, area__is_active=True, capacity__gte=party_size).exclude(pk__in=busy)
    if starts_at <= timezone.now():
        result = result.exclude(bookings__status=Booking.Status.SEATED)
    return result


def recommended_tables(*, starts_at, ends_at, party_size, area_id=None, exclude_id=None):
    """Read-only snapshot; booking services must recheck while holding the seating lock."""
    if (starts_at is None or ends_at is None or timezone.is_naive(starts_at)
            or timezone.is_naive(ends_at) or starts_at >= ends_at):
        raise ValidationError("Khoảng thời gian tìm bàn không hợp lệ.")
    # An overdue seated visit still occupies its table until staff close it.
    occupied = Booking.objects.filter(status=Booking.Status.SEATED).values("table_id")
    tables = available_tables(starts_at=starts_at, ends_at=ends_at, party_size=party_size, exclude_id=exclude_id).filter(
        status__in=(DiningTable.Status.AVAILABLE, DiningTable.Status.RESERVED),
    ).exclude(pk__in=occupied)
    if area_id is not None:
        tables = tables.filter(area_id=area_id)
    return rank_tables(tables, party_size)


def available_transfer_tables(booking, *, at=None):
    now = at or timezone.now()
    # Khi lượt đã quá giờ dự kiến, giữ một khoảng an toàn ngắn để không chuyển
    # khách vào bàn sắp có lịch ngay lập tức.
    occupancy_end = booking.ends_at if booking.ends_at > now else now + timedelta(minutes=30)
    busy = overlapping_bookings(
        starts_at=now,
        ends_at=occupancy_end,
        exclude_id=booking.pk,
    ).values("table_id")
    occupied = Booking.objects.filter(status=Booking.Status.SEATED).exclude(pk=booking.pk).values("table_id")
    return (
        DiningTable.objects.select_related("area")
        .filter(is_active=True, area__is_active=True, capacity__gte=booking.party_size)
        .exclude(pk=booking.table_id)
        .exclude(pk__in=busy)
        .exclude(pk__in=occupied)
        .order_by("area__name", "code", "pk")
    )


def booking_list(*, q="", visit_type="", date=None, status="", table=None, late_arrival=False):
    result = Booking.objects.select_related("table", "table__area")
    if visit_type != "all":
        result = result.filter(is_walk_in=visit_type == "walk_in")
    if q:
        criteria = Q(customer_name__icontains=q) | Q(customer_phone__icontains=q) | Q(table__code__icontains=q)
        try:
            criteria |= Q(customer_phone=normalize_phone(q))
        except ValidationError:
            pass
        match = re.fullmatch(r"(?:DB|LK)([0-9]{1,18})", q, re.IGNORECASE)
        if match:
            criteria |= Q(pk=int(match.group(1)))
        result = result.filter(criteria)
    if date:
        result = result.filter(starts_at__date=date)
    if status:
        result = result.filter(status=status)
    if table:
        result = result.filter(table=table)
    if late_arrival:
        now = timezone.now()
        result = result.filter(
            status__in=(Booking.Status.PENDING, Booking.Status.CONFIRMED),
            starts_at__lte=late_arrival_cutoff(at=now),
            ends_at__gt=now,
        )
    return result

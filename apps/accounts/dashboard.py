"""Read-only, permission-scoped operational overview; Vietnam calendar boundaries."""
from datetime import datetime, time, timedelta
from decimal import Decimal
from django.db.models import Count, Sum, F, Q, DecimalField, ExpressionWrapper
from django.db.models.functions import TruncDate
from django.utils import timezone
from apps.orders.models import Order, Invoice, InvoiceRefund, OrderItem, OrderActivityLog
from apps.bookings.models import Booking
from apps.seating.models import DiningTable
from apps.inventory.models import Ingredient, InventoryTransaction


def dashboard_data(user, days=7):
    now = timezone.now()
    today = timezone.localdate(now)
    start = timezone.make_aware(datetime.combine(today, time.min))
    end = start + timedelta(days=1)
    since = start-timedelta(days=days-1)
    month = start-timedelta(days=29)
    result = {"days": days, "today": today, "now": now}
    invoices = Invoice.objects.filter(status=Invoice.Status.PAID)
    refunds = InvoiceRefund.objects.filter(status='COMPLETED', invoice__status='PAID')
    revenue_rows = {row['day']:row['total'] for row in invoices.filter(closed_at__gte=since, closed_at__lt=end)
        .annotate(day=TruncDate('closed_at')).values('day').annotate(total=Sum('total'))}
    for row in refunds.filter(completed_at__gte=since, completed_at__lt=end).annotate(day=TruncDate('completed_at')).values('day').annotate(total=Sum('amount')):
        revenue_rows[row['day']] = revenue_rows.get(row['day'], 0) - row['total']
    result['revenue'] = revenue_rows.get(today, 0)
    can_orders = user.has_perm('orders.view_order')
    orders = Order.objects.filter(created_at__gte=start, created_at__lt=end)
    order_rows, today_statuses = {}, {}
    if can_orders:
        # One database round trip supplies both the chart and today's status cards.
        daily_statuses = Order.objects.filter(created_at__gte=since, created_at__lt=end).order_by().annotate(
            day=TruncDate('created_at'),
        ).values('day', 'status').annotate(total=Count('pk'))
        for row in daily_statuses:
            order_rows[row['day']] = order_rows.get(row['day'], 0) + row['total']
            if row['day'] == today:
                today_statuses[row['status']] = row['total']
    result['order_count'] = sum(today_statuses.values()) if can_orders else None
    result['chart'] = {'labels':[], 'revenue':[], 'orders':[], 'show_orders':can_orders}
    for offset in range(days):
        day = today-timedelta(days=days-1-offset)
        result['chart']['labels'].append(day.strftime('%d/%m'))
        result['chart']['revenue'].append(int(revenue_rows.get(day, 0)))
        result['chart']['orders'].append(order_rows.get(day, 0))
    result['distribution'] = [{'label':str(label),'count':today_statuses.get(status, 0)} for status,label in Order.Status.choices] if can_orders else []
    result['recent_orders'] = orders.select_related('customer','table','booking__table').order_by('-created_at','-pk')[:5] if can_orders else []
    if user.has_perm('seating.view_diningtable'):
        tables = DiningTable.objects.filter(is_active=True, area__is_active=True)
        table_counts = tables.aggregate(total=Count('pk'), occupied=Count('pk', filter=Q(status=DiningTable.Status.OCCUPIED)))
        result['table_count'] = table_counts['total']
        result['occupied_count'] = table_counts['occupied']
    if user.has_perm('bookings.view_booking'):
        bookings = Booking.objects.filter(starts_at__gte=start, starts_at__lt=end, is_walk_in=False).exclude(status__in=['CANCELLED','NO_SHOW'])
        result['booking_count'] = bookings.count()
        result['upcoming_bookings'] = Booking.objects.filter(starts_at__gte=now, status__in=['PENDING','CONFIRMED'], is_walk_in=False).select_related('customer','table').order_by('starts_at','pk')[:4]
    result['top_dishes'] = OrderItem.objects.filter(order__invoice__status='PAID',order__invoice__closed_at__gte=month,order__invoice__closed_at__lt=end).exclude(status='CANCELLED').values('dish_name','unit_name').annotate(quantity=Sum('quantity')).order_by('-quantity','dish_name')[:5]
    if user.has_perm('inventory.view_ingredient'):
        result['low_stock'] = Ingredient.objects.filter(is_active=True,stock_quantity__lte=F('low_stock_threshold')).order_by('stock_quantity','name')[:5]
        amount=ExpressionWrapper(F('quantity')*F('unit_cost'),output_field=DecimalField(max_digits=22,decimal_places=3))
        result['top_ingredients'] = InventoryTransaction.objects.filter(created_at__gte=month,created_at__lt=end,
            transaction_type__in=['SALE_USAGE','SALE_RETURN']).values('ingredient__name','ingredient__unit').annotate(
            used=Sum('quantity',filter=Q(transaction_type='SALE_USAGE'),default=Decimal(0))-Sum('quantity',filter=Q(transaction_type='SALE_RETURN'),default=Decimal(0)),
            value=Sum(amount,filter=Q(transaction_type='SALE_USAGE'),default=Decimal(0))-Sum(amount,filter=Q(transaction_type='SALE_RETURN'),default=Decimal(0))
        ).filter(used__gt=0).order_by('-value','ingredient__name')[:5]
    result['recent_logs'] = OrderActivityLog.objects.select_related('order').order_by('-created_at','-pk')[:5] if user.has_perm('orders.view_orderactivitylog') else []
    return result

from decimal import Decimal

from django.db.models import Avg, Count, DecimalField, ExpressionWrapper, F, Prefetch, Q, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from apps.bookings.models import Booking
from apps.customers.models import Customer
from apps.orders.models import Invoice, InvoiceRefund, OrderItem, Payment, PaymentReconciliation, ZaloPayTransaction
from apps.inventory.models import PurchaseReceipt, PurchaseReceiptLine, WasteRecord
from apps.inventory.selectors import stocktake_shortages


MONEY_FIELD = DecimalField(max_digits=14, decimal_places=0)


def _money_sum(field_name):
    return Coalesce(Sum(field_name), Decimal("0"), output_field=MONEY_FIELD)


def report_data(start_at, end_at):
    paid_invoices = Invoice.objects.filter(
        status=Invoice.Status.PAID,
        closed_at__gte=start_at,
        closed_at__lt=end_at,
    )
    invoice_summary = paid_invoices.aggregate(
        revenue=_money_sum("total"),
        invoice_count=Count("pk"),
        average_bill=Coalesce(Avg("total"), Decimal("0"), output_field=MONEY_FIELD),
    )
    completed_refunds = InvoiceRefund.objects.filter(status="COMPLETED", completed_at__gte=start_at, completed_at__lt=end_at)
    invoice_refunded = completed_refunds.aggregate(total=_money_sum("amount"))["total"]
    revenue_refunded = completed_refunds.filter(invoice__status=Invoice.Status.PAID).aggregate(total=_money_sum("amount"))["total"]
    invoice_summary["gross_revenue"] = invoice_summary["revenue"]
    invoice_summary["revenue"] -= revenue_refunded
    cost_of_goods = (
        OrderItem.objects.filter(
            order__invoice__status=Invoice.Status.PAID,
            order__invoice__closed_at__gte=start_at,
            order__invoice__closed_at__lt=end_at,
        )
        .exclude(status=OrderItem.Status.CANCELLED)
        .aggregate(total=_money_sum("total_cost"))["total"]
    )
    gross_profit = invoice_summary["revenue"] - cost_of_goods
    gross_margin = gross_profit / invoice_summary["revenue"] * 100 if invoice_summary["revenue"] else Decimal("0")
    purchase_cost = PurchaseReceiptLine.objects.filter(
        receipt__status=PurchaseReceipt.Status.RECEIVED,
        receipt__received_at__gte=start_at,
        receipt__received_at__lt=end_at,
    ).aggregate(
        total=Coalesce(
            Sum(ExpressionWrapper(F("quantity") * F("unit_cost"), output_field=MONEY_FIELD)),
            Decimal("0"), output_field=MONEY_FIELD,
        )
    )["total"]
    waste_cost = WasteRecord.objects.filter(created_at__gte=start_at, created_at__lt=end_at).aggregate(
        total=_money_sum("total_cost")
    )["total"]
    waste_cost += stocktake_shortages().filter(created_at__gte=start_at, created_at__lt=end_at).aggregate(
        total=_money_sum("shortage_cost")
    )["total"]

    payments = Payment.objects.filter(created_at__gte=start_at, created_at__lt=end_at).exclude(method=Payment.Method.DEPOSIT)
    collected = payments.aggregate(total=_money_sum("amount"))["total"]
    from apps.reservations.models import DepositPayment, DepositRefund, PreorderItem
    deposit_collected = DepositPayment.objects.filter(status__in=("PAID","REVIEW"),paid_at__gte=start_at,paid_at__lt=end_at).aggregate(total=_money_sum("amount"))["total"]
    deposit_refunded = DepositRefund.objects.filter(status="COMPLETED",completed_at__gte=start_at,completed_at__lt=end_at).aggregate(total=_money_sum("amount"))["total"]
    settlement_collected = collected
    review_received = ZaloPayTransaction.objects.filter(order_payment__isnull=False, status="REVIEW", paid_at__gte=start_at, paid_at__lt=end_at).exclude(reconciliation__outcome="MATCHED").aggregate(total=_money_sum("amount"))["total"]
    review_refunded = PaymentReconciliation.objects.filter(outcome="REFUNDED", resolved_at__gte=start_at, resolved_at__lt=end_at).aggregate(total=_money_sum("amount"))["total"]
    collected += deposit_collected - deposit_refunded - invoice_refunded + review_received - review_refunded
    preorder_waste = PreorderItem.objects.filter(status="CANCELLED",cancelled_at__gte=start_at,cancelled_at__lt=end_at,
        inventory_deducted_at__isnull=False,inventory_returned_at__isnull=True).aggregate(total=Coalesce(
            Sum(ExpressionWrapper(F("quantity")*F("unit_cost"),output_field=MONEY_FIELD)),Decimal(0),output_field=MONEY_FIELD))["total"]
    waste_cost += preorder_waste

    remaining_expression = ExpressionWrapper(F("total") - F("paid_amount"), output_field=MONEY_FIELD)
    outstanding = Invoice.objects.filter(status=Invoice.Status.UNPAID).aggregate(
        total=Coalesce(Sum(remaining_expression), Decimal("0"), output_field=MONEY_FIELD),
        count=Count("pk"),
    )

    bookings = Booking.objects.filter(starts_at__gte=start_at, starts_at__lt=end_at)
    booking_summary = bookings.aggregate(
        total=Count("pk"),
        guests=Coalesce(Sum("party_size"), 0),
        served=Count("pk", filter=Q(status__in=[Booking.Status.SEATED, Booking.Status.COMPLETED])),
        completed=Count("pk", filter=Q(status=Booking.Status.COMPLETED)),
        cancelled=Count("pk", filter=Q(status__in=[Booking.Status.CANCELLED, Booking.Status.NO_SHOW])),
        walk_ins=Count("pk", filter=Q(is_walk_in=True)),
    )

    current_tz = timezone.get_current_timezone()
    revenue_by_day = list(
        paid_invoices.annotate(day=TruncDate("closed_at", tzinfo=current_tz))
        .values("day")
        .annotate(total=_money_sum("total"), invoice_count=Count("pk"))
        .order_by("day")
    )
    max_daily_revenue = max((row["total"] for row in revenue_by_day), default=Decimal("0"))
    for row in revenue_by_day:
        row["percent"] = float(row["total"] / max_daily_revenue * 100) if max_daily_revenue else 0

    method_labels = dict(Payment.Method.choices)
    payment_methods = list(
        payments.values("method")
        .annotate(total=_money_sum("amount"), payment_count=Count("pk"))
        .order_by("-total", "method")
    )
    for row in payment_methods:
        row["label"] = method_labels.get(row["method"], row["method"])
        row["percent"] = float(row["total"] / settlement_collected * 100) if settlement_collected else 0

    item_revenue = ExpressionWrapper(F("unit_price") * F("quantity"), output_field=MONEY_FIELD)
    top_dishes = list(
        OrderItem.objects.filter(
            order__invoice__status=Invoice.Status.PAID,
            order__invoice__closed_at__gte=start_at,
            order__invoice__closed_at__lt=end_at,
        )
        .exclude(status=OrderItem.Status.CANCELLED)
        .annotate(line_revenue=item_revenue)
        .values("dish_code", "dish_name", "unit_name")
        .annotate(
            sold_quantity=Sum("quantity"),
            revenue=Sum("line_revenue"),
            cost=Sum("total_cost"),
            order_count=Count("order_id", distinct=True),
        )
        .order_by("-sold_quantity", "-revenue", "dish_name")[:10]
    )
    for row in top_dishes:
        row["profit"] = row["revenue"] - (row["cost"] or Decimal("0"))

    top_tables = list(
        paid_invoices.values("order__table__code", "order__table__area__name")
        .annotate(revenue=_money_sum("total"), invoice_count=Count("pk"))
        .order_by("-revenue", "order__table__code")[:10]
    )

    recent_invoices = paid_invoices.select_related(
        "order__table__area", "order__booking__table__area",
    ).prefetch_related(Prefetch("payments", queryset=Payment.objects.select_related("batch"))).order_by("-closed_at", "-pk")[:10]

    return {
        **invoice_summary,
        "cost_of_goods": cost_of_goods,
        "gross_profit": gross_profit,
        "gross_margin": gross_margin,
        "purchase_cost": purchase_cost,
        "waste_cost": waste_cost,
        "collected": collected,
        "deposit_collected": deposit_collected,
        "deposit_refunded": deposit_refunded,
        "invoice_refunded": invoice_refunded,
        "revenue_refunded": revenue_refunded,
        "review_received": review_received,
        "review_refunded": review_refunded,
        "settlement_collected": settlement_collected,
        "preorder_waste_cost": preorder_waste,
        "outstanding": outstanding,
        "booking_summary": booking_summary,
        "new_customers": Customer.objects.filter(created_at__gte=start_at, created_at__lt=end_at).count(),
        "revenue_by_day": revenue_by_day,
        "payment_methods": payment_methods,
        "top_dishes": top_dishes,
        "top_tables": top_tables,
        "recent_invoices": recent_invoices,
    }


def paid_invoices_for_export(start_at, end_at):
    return (
        Invoice.objects.filter(
            status=Invoice.Status.PAID,
            closed_at__gte=start_at,
            closed_at__lt=end_at,
        )
        .select_related("customer", "order__table__area", "order__booking__table__area")
        .prefetch_related(Prefetch("payments", queryset=Payment.objects.select_related("batch")), "order__items")
        .order_by("closed_at", "pk")
    )


REVENUE_LEDGER_HEADERS = ["Mã hóa đơn", "Mã thanh toán chung", "Mã đơn", "Bàn", "Khu vực", "Khách hàng", "Thời gian ghi nhận", "Doanh thu", "Giá vốn", "Lãi gộp", "Phương thức thanh toán", "Loại bút toán"]


def revenue_ledger_rows(start_at, end_at):
    """Same accounting rows for CSV and PDF, including refunds of older invoices."""
    for invoice in paid_invoices_for_export(start_at, end_at):
        booking = invoice.order.booking
        table = invoice.order.table or (booking.table if booking else None)
        payments = list(invoice.payments.all())
        methods = ", ".join(dict.fromkeys(payment.get_method_display() for payment in payments))
        batch_codes = ", ".join(dict.fromkeys(payment.batch.batch_code for payment in payments if payment.batch_id))
        cost = sum((item.total_cost for item in invoice.order.items.all() if item.status != "CANCELLED"), 0)
        yield [invoice.invoice_code, batch_codes, invoice.order.order_code,
               table.code if table else "", table.area.name if table else "",
               invoice.customer.full_name if invoice.customer_id else (booking.customer_name if booking else "Khách vãng lai"),
               timezone.localtime(invoice.closed_at).strftime("%d/%m/%Y %H:%M"),
               invoice.total, cost, invoice.total - cost, methods or invoice.payment_method, "HOA_DON"]
    refunds = InvoiceRefund.objects.filter(status="COMPLETED", invoice__status="PAID",
        completed_at__gte=start_at, completed_at__lt=end_at).select_related(
            "invoice__order__table__area", "invoice__order__booking__table__area", "invoice__customer")
    for refund in refunds.order_by("completed_at", "pk"):
        invoice = refund.invoice
        booking = invoice.order.booking
        table = invoice.order.table or (booking.table if booking else None)
        yield [invoice.invoice_code, "", invoice.order.order_code, table.code if table else "",
               table.area.name if table else "", invoice.customer.full_name if invoice.customer_id else "Khách vãng lai",
               timezone.localtime(refund.completed_at).strftime("%d/%m/%Y %H:%M"),
               -refund.amount, 0, -refund.amount, refund.get_method_display(), f"HOAN_TIEN HT{refund.pk:06d}"]

from django import template
from apps.orders.bank_transfer import enabled

register = template.Library()
register.simple_tag(enabled, name='bank_transfer_ready')


@register.simple_tag
def pending_bank_transfer(order):
    if not order:
        return None
    from apps.orders.models import BankTransferTransaction
    return BankTransferTransaction.objects.filter(order_payment__order=order,
        status__in=('PENDING', 'EXPIRED', 'REVIEW')).order_by('-created_at').first()


@register.simple_tag
def pending_reservation_transfer(reservation):
    from apps.orders.models import BankTransferTransaction
    return BankTransferTransaction.objects.filter(deposit_payment__reservation=reservation,
        status__in=('PENDING', 'EXPIRED', 'REVIEW')).order_by('-created_at').first()

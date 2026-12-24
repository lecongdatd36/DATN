from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo
import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import bank_transfer, services
from .models import BankTransferReceipt, BankTransferTransaction, Invoice, OnlinePayment, Order, OrderItem, Payment


@transaction.atomic
def create_checkout(*, actor, order_id, promotion_code=None):
    config = bank_transfer.configuration()
    services._lock_actor(actor, 'collect_payment')
    order = Order.objects.select_for_update().get(pk=order_id)
    # Existing checkout is reused; no second recipient or amount can be supplied.
    existing = BankTransferTransaction.objects.select_for_update().filter(
        order_payment__order=order, status='PENDING').first()
    if existing and existing.expires_at > timezone.now():
        return existing
    expire_pending(order)
    services._check_pending_zalopay(order)
    if order.online_payments.filter(status='PENDING').exists():
        raise ValidationError('Đơn đang có giao dịch chờ kết quả. Kiểm tra giao dịch đó trước.')
    if order.status not in ('OPEN', 'IN_PROGRESS', 'PAYMENT_REQUESTED'):
        raise ValidationError('Đơn không còn ở trạng thái có thể thanh toán.')
    items = order.items.select_for_update().exclude(status=OrderItem.Status.CANCELLED)
    if not items.exists() or items.exclude(status=OrderItem.Status.SERVED).exists():
        raise ValidationError('Cần phục vụ xong tất cả món trước khi tạo mã thanh toán.')
    if Invoice.objects.filter(order=order, paid_amount__gt=0).exists():
        raise ValidationError('Hóa đơn đã có khoản thu, cần đối soát trước khi tạo mã mới.')
    quote = services.payment_preview(order, promotion_code=promotion_code)
    amount = bank_transfer.integer_amount(quote['due'])
    services.prepare_quick_payment(actor=actor, order_id=order.pk)
    order.refresh_from_db()
    services._store_promotion(order, quote)
    order.save(update_fields=('promotion_code_snapshot', 'promotion_discount_amount', 'discount_amount', 'total_amount', 'updated_at'))
    reference = 'CQ' + uuid4().hex[:20].upper()
    payment = OnlinePayment.objects.create(order=order, txn_ref=reference, amount=amount,
        deposit_amount=quote['deposit_credit'], subtotal=quote['subtotal'], discount_percent=quote['discount_percent'],
        discount_amount=quote['discount'], membership_discount_amount=quote['membership_discount'],
        promotion_code=quote['promotion_code'], promotion_discount_amount=quote['promotion_discount'], bank_code=config['bank_bin'])
    row = BankTransferTransaction.objects.create(order_payment=payment, reference=reference, amount=amount,
        order_revision=order.revision, expires_at=timezone.now()+timedelta(minutes=15), **config)
    services._log(actor, order, 'Tạo QR chuyển khoản', f'{reference}; chờ ngân hàng xác nhận số tiền {amount} đồng.')
    return row


def expire_pending(order):
    """Stop displaying expired QR codes; expiry never proves no funds arrived."""
    rows = BankTransferTransaction.objects.select_for_update().filter(
        order_payment__order=order, status='PENDING', expires_at__lte=timezone.now())
    for row in rows:
        row.status = 'EXPIRED'
        row.save(update_fields=('status',))


@transaction.atomic
def create_deposit_checkout(*, token, revision):
    from apps.reservations import services as reservations
    from apps.reservations.models import Reservation, DepositPayment
    config = bank_transfer.configuration()
    reservations.locks()
    reservations.expire_holds()
    reservation = Reservation.objects.select_for_update().get(access_token=token)
    if (reservation.status != 'WAITING' or reservation.revision != revision or not reservation.hold_expires_at
            or reservation.hold_expires_at <= timezone.now()):
        raise ValidationError('Lịch đặt bàn đã thay đổi hoặc hết thời gian giữ chỗ. Vui lòng kiểm tra lại.')
    amount = bank_transfer.integer_amount(reservation.deposit_required)
    if reservation.deposits.filter(status__in=('PAID', 'REVIEW')).exists():
        raise ValidationError('Lịch đã có khoản nhận tiền. Kiểm tra khoản đã nhận trước khi trả thêm.')
    pending = reservation.deposits.filter(status='PENDING').first()
    if pending:
        row = BankTransferTransaction.objects.filter(deposit_payment=pending).first()
        if row:
            if row.status == 'REVIEW':
                raise ValidationError('Đã có giao dịch cần đối soát. Không chuyển thêm tiền cho lịch này.')
            return row
        raise ValidationError('Lịch đang có giao dịch khác chờ kết quả. Không tạo thêm khoản thanh toán.')
    reference = 'CQ' + uuid4().hex[:20].upper()
    payment = DepositPayment.objects.create(reservation=reservation, txn_ref=reference,
        amount=amount, revision=reservation.revision)
    row = BankTransferTransaction.objects.create(deposit_payment=payment, reference=reference, amount=amount,
        order_revision=reservation.revision, expires_at=reservation.hold_expires_at, **config)
    reservations.log(reservation, 'Tạo QR thanh toán đặt bàn', f'{reference}; chờ ngân hàng xác nhận {amount} đồng.')
    return row


def _settle_deposit(row, values):
    from apps.reservations import services as reservations
    from apps.reservations.models import DepositPayment
    payment = DepositPayment.objects.select_for_update().get(pk=row.deposit_payment_id)
    receipt = BankTransferReceipt.objects.create(transaction=row, **values)
    matches = (values['account_number'] == row.account_number and values['sub_account'] == row.sub_account
        and values['bank_name'].casefold() == row.bank_name.casefold() and values['amount'] == row.amount
        and row.created_at-timedelta(seconds=60) <= values['transferred_at'] <= row.expires_at
        and row.status == 'PENDING' and payment.status == 'PENDING')
    if matches:
        reservations.expire_holds()
        accepted = reservations.confirm_deposit_payment(payment,
            provider_reference=values['bank_reference'] or values['provider_id'])
        row.status = 'PAID' if accepted else 'REVIEW'
        row.paid_at = payment.paid_at
        receipt.outcome = row.status
    else:
        if row.status != 'PAID':
            row.status = 'REVIEW'
            # Retain the actual received amount in the receipt, rather than
            # pretending the expected deposit was received on a mismatch.
        reservations.log(payment.reservation, 'Chuyển khoản đặt bàn cần đối soát',
            f'{row.reference}; giao dịch {receipt.provider_id}; {receipt.amount} đồng. Chưa xác nhận giữ bàn.')
    row.save(update_fields=('status', 'paid_at'))
    receipt.save(update_fields=('outcome',))
    return receipt


def _receipt_fields(data):
    if not isinstance(data, dict) or type(data.get('id')) is not int or data['id'] <= 0 or len(str(data['id'])) > 40:
        raise ValidationError('Invalid transaction identity')
    if data.get('transferType') != 'in':
        return None
    amount = bank_transfer.integer_amount(data.get('transferAmount'))
    for key, limit in (('accountNumber', 19), ('gateway', 100), ('subAccount', 19), ('referenceCode', 100), ('content', 4000), ('code', 100)):
        if data.get(key) is not None and (not isinstance(data[key], str) or len(data[key]) > limit):
            raise ValidationError('Invalid transaction fields')
    account = data.get('accountNumber') or ''
    if not re.fullmatch(r'[A-Za-z0-9]{1,19}', account):
        raise ValidationError('Invalid recipient')
    # Bank/MoMo narratives concatenate trace numbers and words directly with
    # the fixed-length reference. Separators are not part of the QR contract.
    # Still reject ambiguity when more than one distinct reference is present.
    matches = set(re.findall(r'CQ[A-F0-9]{20}',
        ((data.get('code') or '') + ' ' + (data.get('content') or '')).upper()))
    reference = next(iter(matches)) if len(matches) == 1 else ''
    try:
        transferred = datetime.strptime(data['transactionDate'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=ZoneInfo('Asia/Ho_Chi_Minh'))
    except (KeyError, TypeError, ValueError):
        raise ValidationError('Invalid transaction time') from None
    if transferred > timezone.now()+timedelta(minutes=5):
        raise ValidationError('Future transaction')
    return dict(provider_id=str(data['id']), bank_reference=data.get('referenceCode') or '', amount=amount,
        account_number=account, sub_account=data.get('subAccount') or '', bank_name=data.get('gateway') or '',
        reference=reference, transferred_at=transferred)


@transaction.atomic
def process_receipt(data):
    """Called only after verifying the provider signature; no cashier override."""
    values = _receipt_fields(data)
    if values is None:
        return
    services.lock_seating_schedule()
    services.lock_menu()
    previous = BankTransferReceipt.objects.select_for_update().filter(provider_id=values['provider_id']).first()
    if previous:
        if any(getattr(previous, key) != value for key, value in values.items()):
            raise ValidationError('Conflicting duplicate transaction')
        return previous
    row = BankTransferTransaction.objects.select_for_update().filter(reference=values['reference']).first()
    # Ignore unrelated transactions: don't copy the recipient's other financial data.
    if row is None:
        return
    if row.deposit_payment_id:
        return _settle_deposit(row, values)
    payment = OnlinePayment.objects.select_for_update().get(pk=row.order_payment_id)
    order = Order.objects.select_for_update().get(pk=payment.order_id)
    receipt = BankTransferReceipt.objects.create(transaction=row, **values)
    recipient_matches = (values['account_number'] == row.account_number and values['sub_account'] == row.sub_account
        and values['bank_name'].casefold() == row.bank_name.casefold())
    valid = (recipient_matches and values['amount'] == row.amount and row.status == 'PENDING'
        and row.created_at-timedelta(seconds=60) <= values['transferred_at'] <= row.expires_at
        and payment.status == 'PENDING' and order.status == 'PAYMENT_REQUESTED' and order.revision == row.order_revision)
    if valid:
        try:
            with transaction.atomic():
                services._complete_payment(order=order, subtotal=payment.subtotal, discount_percent=payment.discount_percent,
                    discount_amount=payment.discount_amount, membership_discount_amount=payment.membership_discount_amount,
                    promotion_code=payment.promotion_code, promotion_discount_amount=payment.promotion_discount_amount,
                    total=payment.amount+payment.deposit_amount, expected_deposit=payment.deposit_amount,
                    payment_method=Payment.Method.BANK_TRANSFER, reference=values['bank_reference'] or values['provider_id'],
                    actor_snapshot='SePay / ngân hàng xác nhận')
        except ValidationError:
            valid = False
    if valid:
        row.status, row.paid_at = 'PAID', timezone.now()
        payment.status, payment.paid_at = 'PAID', row.paid_at
        payment.provider_transaction_no = values['provider_id']
        payment.save(update_fields=('status', 'paid_at', 'provider_transaction_no', 'updated_at'))
        receipt.outcome = 'PAID'
    else:
        if row.status != 'PAID':
            row.status = 'REVIEW'
        services._log(None, order, 'Chuyển khoản cần đối soát',
            f'{row.reference}; giao dịch {receipt.provider_id}; {receipt.amount} đồng. Chưa ghi thêm phiếu thu.', actor_snapshot='SePay')
    row.save(update_fields=('status', 'paid_at'))
    receipt.save(update_fields=('outcome',))
    return receipt

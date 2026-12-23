import json
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured, PermissionDenied, ValidationError
from django.db import DatabaseError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.seating.qr import qr_data_uri
from . import bank_transfer, bank_transfer_services
from .models import BankTransferTransaction, Invoice, Order
from .permissions import has_order_permission


def private(response):
    response['Referrer-Policy'] = 'same-origin'
    response['X-Robots-Tag'] = 'noindex, nofollow'
    return response


@login_required
@never_cache
@require_POST
def create(request, order_id):
    if not has_order_permission(request.user, 'collect_payment'):
        raise PermissionDenied
    try:
        row = bank_transfer_services.create_checkout(actor=request.user, order_id=order_id,
            promotion_code=request.POST.get('promotion_code') or None)
    except (ImproperlyConfigured, ValidationError, Order.DoesNotExist) as error:
        messages.error(request, ' '.join(error.messages) if isinstance(error, ValidationError) else str(error))
        return redirect(reverse('sales:workspace') + f'?order={order_id}')
    return private(redirect('bank_transfer:result', token=row.token))


def serialize(row, request):
    expired = row.status == 'EXPIRED' or (row.status == 'PENDING' and row.expires_at <= timezone.now())
    deposit = row.deposit_payment_id is not None
    paid = row.status == 'PAID' and (row.deposit_payment.status == 'PAID' if deposit else
        Invoice.objects.filter(order_id=row.order_payment.order_id, status='PAID').exists())
    destination = ''
    if deposit:
        destination = reverse('online_reservations:detail', args=[row.deposit_payment.reservation.access_token])
    elif paid and has_order_permission(request.user, 'view_order'):
        destination = reverse('sales:workspace') + f'?paid_order={row.order_payment.order_id}'
    return {'status': row.status, 'status_label': row.get_status_display(), 'amount': str(row.amount),
        'reference': row.reference, 'expired': expired, 'paid': paid, 'return_url': destination,
        'message': ('Ngân hàng đã xác nhận tiền vào. Đặt bàn đã được xác nhận giữ chỗ.' if paid and deposit else
            'Ngân hàng đã xác nhận tiền vào. Hóa đơn đã được thanh toán.' if paid else
            'Đã nhận thông báo giao dịch nhưng thông tin chưa khớp. Giữ mã chuyển khoản để đối soát; không trả thêm.' if row.status == 'REVIEW' else
            'Mã đã hết hạn. Không chuyển thêm; nếu đã chuyển, hệ thống vẫn tiếp nhận thông báo ngân hàng để đối soát.' if expired else
            'Đang chờ ngân hàng báo tiền vào. Hệ thống sẽ tự cập nhật; không cần khách hay thu ngân xác nhận.')}


@never_cache
@require_GET
def result(request, token):
    row = get_object_or_404(BankTransferTransaction.objects.select_related('order_payment', 'deposit_payment__reservation'), token=token)
    state = serialize(row, request)
    qr = '' if state['expired'] or row.status != 'PENDING' else qr_data_uri(bank_transfer.qr_payload(
        row.bank_bin, row.sub_account or row.account_number, row.amount, row.reference))
    return private(render(request, 'staff/sales/bank_transfer_result.html', {
        'payment': row, 'payment_state': state, 'bank_qr': qr,
        'payment_base': 'customer/base_customer.html' if row.deposit_payment_id else 'base.html'}))


@never_cache
@require_POST
def deposit_create(request, token):
    from apps.reservations.models import Reservation
    reservation = get_object_or_404(Reservation, access_token=token)
    try:
        if request.POST.get('agree') != 'yes':
            raise ValidationError('Cần đồng ý điều kiện thanh toán và đổi/hủy trước khi mở QR.')
        row = bank_transfer_services.create_deposit_checkout(token=token,
            revision=int(request.POST.get('revision', '0')))
    except (ImproperlyConfigured, ValidationError, ValueError) as error:
        messages.error(request, ' '.join(error.messages) if isinstance(error, ValidationError) else str(error))
        return private(redirect('online_reservations:detail', token=reservation.access_token))
    return private(redirect('bank_transfer:result', token=row.token))


@never_cache
@require_GET
def state(request, token):
    row = get_object_or_404(BankTransferTransaction.objects.select_related('order_payment', 'deposit_payment__reservation'), token=token)
    return private(JsonResponse(serialize(row, request)))


@csrf_exempt
@require_POST
def webhook(request):
    try:
        if len(request.body) > 32768:
            return JsonResponse({'success': False}, status=413)
        if not bank_transfer.verify_delivery(request.body, request.headers.get('X-SePay-Signature', ''),
                request.headers.get('X-SePay-Timestamp', '')):
            return JsonResponse({'success': False}, status=401)
        bank_transfer_services.process_receipt(json.loads(request.body))
    except ImproperlyConfigured:
        return JsonResponse({'success': False}, status=503)
    except (ValueError, ValidationError):
        return JsonResponse({'success': False}, status=400)
    except DatabaseError:
        return JsonResponse({'success': False}, status=503)
    return JsonResponse({'success': True}, status=201)

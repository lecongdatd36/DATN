"""VietQR transfer payloads and authenticated SePay delivery verification."""
from binascii import crc_hqx
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
import re
import time

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError


def configuration():
    values = {key: getattr(settings, 'BANK_TRANSFER_' + key.upper(), '').strip()
        for key in ('bank_bin', 'bank_name', 'account_number', 'account_name', 'sub_account')}
    secret = getattr(settings, 'SEPAY_WEBHOOK_SECRET', '').strip()
    if (not getattr(settings, 'BANK_TRANSFER_ENABLED', False)
            or not re.fullmatch(r'[0-9]{6}', values['bank_bin'])
            or not re.fullmatch(r'[A-Za-z0-9]{1,19}', values['account_number'])
            or not values['account_name'] or not values['bank_name'] or len(secret) < 32):
        raise ImproperlyConfigured('Chưa hoàn tất kết nối nhận tiền tự động. Cần cấu hình tài khoản ngân hàng và webhook SePay.')
    if values['sub_account'] and not re.fullmatch(r'[A-Za-z0-9]{1,19}', values['sub_account']):
        raise ImproperlyConfigured('Số tài khoản phụ nhận tiền chưa hợp lệ.')
    return values


def enabled():
    try:
        configuration()
        return True
    except ImproperlyConfigured:
        return False


def integer_amount(value):
    if isinstance(value, bool) or not isinstance(value, (int, str, Decimal)):
        raise ValidationError('Số tiền không hợp lệ.')
    try:
        amount = Decimal(value)
    except (InvalidOperation, ValueError):
        raise ValidationError('Số tiền không hợp lệ.') from None
    if not amount.is_finite() or amount <= 0 or amount != amount.to_integral_value() or amount >= 500000000:
        raise ValidationError('Số tiền chuyển khoản phải là số nguyên đồng, lớn hơn 0 và dưới 500 triệu.')
    return int(amount)


def qr_payload(bank_bin, account, amount, reference):
    """Encode NAPAS IBFT-to-account TLV locally; no account data leaves this server."""
    if not re.fullmatch(r'[0-9]{6}', bank_bin) or not re.fullmatch(r'[A-Za-z0-9]{1,19}', account):
        raise ValidationError('Thông tin tài khoản nhận tiền không hợp lệ.')
    if not re.fullmatch(r'CQ[A-F0-9]{20}', reference):
        raise ValidationError('Mã thanh toán không hợp lệ.')
    amount = str(integer_amount(amount))

    def field(tag, value):
        return tag + f'{len(value):02d}' + value

    receiver = field('00', bank_bin) + field('01', account)
    merchant = field('00', 'A000000727') + field('01', receiver) + field('02', 'QRIBFTTA')
    raw = (field('00', '01') + field('01', '12') + field('38', merchant)
        + field('53', '704') + field('54', amount) + field('58', 'VN')
        + field('62', field('08', reference)) + '6304')
    return raw + f'{crc_hqx(raw.encode("ascii"), 0xFFFF):04X}'


def verify_delivery(body, signature, timestamp):
    secret = getattr(settings, 'SEPAY_WEBHOOK_SECRET', '').strip()
    if len(secret) < 32:
        raise ImproperlyConfigured('Webhook nhận tiền chưa được cấu hình.')
    if not re.fullmatch(r'[0-9]{10,12}', timestamp or '') or abs(time.time() - int(timestamp)) > 300:
        return False
    if not re.fullmatch(r'sha256=[a-fA-F0-9]{64}', signature or ''):
        return False
    expected = 'sha256=' + hmac.new(secret.encode(), timestamp.encode() + b'.' + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature.lower(), expected)

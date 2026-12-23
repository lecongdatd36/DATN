from uuid import uuid4
from django.db import models


class BankTransferTransaction(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Chờ tiền vào tài khoản'
        PAID = 'PAID', 'Đã nhận tiền'
        REVIEW = 'REVIEW', 'Đã nhận giao dịch, cần đối soát'
        EXPIRED = 'EXPIRED', 'Hết hạn thanh toán'

    token = models.UUIDField(default=uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=22, unique=True)
    order_payment = models.OneToOneField('orders.OnlinePayment', on_delete=models.PROTECT, related_name='bank_transfer', null=True, blank=True)
    deposit_payment = models.OneToOneField('reservations.DepositPayment', on_delete=models.PROTECT, related_name='bank_transfer', null=True, blank=True)
    order_revision = models.PositiveIntegerField()
    bank_bin = models.CharField(max_length=6)
    bank_name = models.CharField(max_length=100)
    account_number = models.CharField(max_length=19)
    account_name = models.CharField(max_length=100)
    sub_account = models.CharField(max_length=19, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    expires_at = models.DateTimeField()
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name='bank_transfer_amount_positive'),
            models.CheckConstraint(condition=(models.Q(order_payment__isnull=False, deposit_payment__isnull=True) |
                models.Q(order_payment__isnull=True, deposit_payment__isnull=False)), name='bank_transfer_one_target')]


class BankTransferReceipt(models.Model):
    provider_id = models.CharField(max_length=40, unique=True)
    bank_reference = models.CharField(max_length=100, blank=True)
    transaction = models.ForeignKey(BankTransferTransaction, null=True, blank=True, on_delete=models.PROTECT, related_name='receipts')
    amount = models.DecimalField(max_digits=12, decimal_places=0)
    account_number = models.CharField(max_length=19)
    sub_account = models.CharField(max_length=19, blank=True)
    bank_name = models.CharField(max_length=100)
    reference = models.CharField(max_length=22, blank=True)
    transferred_at = models.DateTimeField()
    outcome = models.CharField(max_length=20, default='REVIEW')
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name='bank_receipt_amount_positive')]

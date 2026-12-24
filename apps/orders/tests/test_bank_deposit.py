from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.orders import bank_transfer_services
from apps.orders.models import BankTransferTransaction, BankTransferReceipt, Payment, Invoice
from apps.reservations import services as reservations
from apps.reservations.models import DepositPayment, DepositRefund
from apps.reservations.tests import test_reservations as fixtures
from . import test_bank_transfer as bank_tests


@override_settings(**bank_tests.BANK)
class BankDepositTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        fixtures.ReservationTests.setUpTestData.__func__(cls)

    at = fixtures.ReservationTests.at
    create_row = fixtures.ReservationTests.create_row
    deliver = bank_tests.BankTransferTests.deliver

    def create(self):
        self.reservation = self.create_row()
        return bank_transfer_services.create_deposit_checkout(token=self.reservation.access_token,
            revision=self.reservation.revision)

    def data(self, row):
        return {'id':80001, 'gateway':'VPBank', 'accountNumber':bank_tests.BANK['BANK_TRANSFER_ACCOUNT_NUMBER'],
            'subAccount':'', 'code':row.reference, 'content':row.reference, 'transferType':'in',
            'transferAmount':int(row.amount), 'referenceCode':'DEPOSITBANK',
            'transactionDate':self.now.strftime('%Y-%m-%d %H:%M:%S')}

    def test_customer_receipt_confirms_booking_once_without_creating_pos_invoice(self):
        with self.at(self.now):
            row = self.create()
            url = reverse('online_reservations:detail', args=[self.reservation.access_token])
            self.assertContains(self.client.get(url), reverse('bank_transfer:result', args=[row.token]))
            self.assertEqual(bank_transfer_services.create_deposit_checkout(token=self.reservation.access_token,
                revision=self.reservation.revision).pk, row.pk)
            page = self.client.get(reverse('bank_transfer:result', args=[row.token]))
            self.assertContains(page, 'data:image/png;base64,')
            for _ in range(2):
                self.assertEqual(self.deliver(self.data(row)).status_code, 201)
            state = self.client.get(reverse('bank_transfer:state', args=[row.token])).json()
        self.assertTrue(state['paid'])
        self.assertEqual(state['return_url'], url)
        self.reservation.refresh_from_db()
        self.assertEqual(self.reservation.status, 'CONFIRMED')
        self.assertEqual(DepositPayment.objects.filter(status='PAID').count(), 1)
        self.assertEqual(BankTransferReceipt.objects.count(), 1)
        self.assertFalse(Invoice.objects.exists())
        self.assertFalse(Payment.objects.exists())

    def test_payment_requires_consent_current_revision_and_uses_server_amount(self):
        with self.at(self.now):
            reservation = self.create_row()
            detail = reverse('online_reservations:detail', args=[reservation.access_token])
            page = self.client.get(detail)
            self.assertContains(page, 'Thanh toán cọc bằng QR ngân hàng')
            url = reverse('bank_transfer:deposit_create', args=[reservation.access_token])
            for data in ({'revision':reservation.revision}, {'agree':'yes','revision':reservation.revision+1}):
                self.assertRedirects(self.client.post(url,data),detail,fetch_redirect_response=False)
                self.assertFalse(BankTransferTransaction.objects.exists())
            response = self.client.post(detail, {'action':'pay','agree':'yes','revision':reservation.revision,
                'amount':1,'account_number':'9999'})
            row = BankTransferTransaction.objects.get()
        self.assertEqual(response.url, reverse('bank_transfer:result',args=[row.token]))
        self.assertEqual(row.amount, reservation.deposit_required)
        self.assertEqual(row.account_number, bank_tests.BANK['BANK_TRANSFER_ACCOUNT_NUMBER'])

    def test_momo_concatenated_reference_confirms_deposit_once(self):
        with self.at(self.now):
            row = self.create()
            data = self.data(row)
            data.update(code=None, content=f'123456789012{row.reference}C HUYEN TIEN')
            for _ in range(2):
                self.assertEqual(self.deliver(data).status_code, 201)
        row.refresh_from_db()
        self.reservation.refresh_from_db()
        self.assertEqual(row.status, 'PAID')
        self.assertEqual(self.reservation.status, 'CONFIRMED')
        self.assertEqual(DepositPayment.objects.filter(status='PAID').count(), 1)
        self.assertEqual(BankTransferReceipt.objects.count(), 1)
        self.assertFalse(Invoice.objects.exists())

    def test_late_money_does_not_restore_expired_booking(self):
        with self.at(self.now):
            row = self.create()
            data = self.data(row)
            data.update(code=None, content=f'123456789012{row.reference}C HUYEN TIEN')
        with self.at(self.now+timedelta(minutes=20)):
            self.assertEqual(self.deliver(data).status_code,201)
        row.refresh_from_db()
        self.reservation.refresh_from_db()
        self.assertEqual(row.status,'REVIEW')
        self.assertEqual(self.reservation.status,'EXPIRED')
        self.assertEqual(DepositPayment.objects.get().status,'REVIEW')
        self.assertEqual(DepositRefund.objects.count(),1)

    def test_wrong_amount_never_confirms_booking(self):
        with self.at(self.now):
            row = self.create()
            data = self.data(row)
            data['transferAmount'] = 1
            self.assertEqual(self.deliver(data).status_code,201)
            with self.assertRaises(ValidationError):
                bank_transfer_services.create_deposit_checkout(token=self.reservation.access_token,
                    revision=self.reservation.revision)
        self.reservation.refresh_from_db()
        row.refresh_from_db()
        self.assertEqual(row.status,'REVIEW')
        self.assertEqual(self.reservation.status,'WAITING')
        self.assertFalse(DepositPayment.objects.filter(status='PAID').exists())

    def test_prepayment_qr_amount_is_full_food_total(self):
        with self.at(self.now):
            reservation = reservations.create_request(full_name='Khách QR',phone='0912345688',
                starts_at=self.arrival,party_size=4,duration_minutes=120,mode='TABLE',
                items=[{'dish_id':self.dish.pk,'quantity':2}],request_key=uuid4(),
                source_digest=uuid4().hex*2,food_prepayment=True)
            row = bank_transfer_services.create_deposit_checkout(token=reservation.access_token,revision=reservation.revision)
            self.assertEqual(row.amount,reservation.subtotal)
            self.assertContains(self.client.get(reverse('online_reservations:detail',args=[reservation.access_token])),
                'Xem QR / trạng thái thanh toán ngân hàng')

    def test_pending_other_gateway_cannot_be_replaced(self):
        with self.at(self.now):
            reservation = self.create_row()
            DepositPayment.objects.create(reservation=reservation,txn_ref='OTHER',amount=reservation.deposit_required,
                revision=reservation.revision)
            with self.assertRaises(ValidationError):
                bank_transfer_services.create_deposit_checkout(token=reservation.access_token,revision=reservation.revision)
        self.assertFalse(BankTransferTransaction.objects.exists())

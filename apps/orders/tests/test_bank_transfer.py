from binascii import crc_hqx
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import hashlib
import hmac
import json
import time

from django.core.exceptions import ValidationError
from django.db import close_old_connections, connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.orders import bank_transfer, bank_transfer_services, services
from apps.orders.models import BankTransferTransaction, BankTransferReceipt, Invoice, Payment, Order
from . import test_integrated_flow as fixtures

BANK = dict(BANK_TRANSFER_ENABLED=True, BANK_TRANSFER_BANK_BIN='970432', BANK_TRANSFER_BANK_NAME='VPBank',
    BANK_TRANSFER_ACCOUNT_NUMBER='123456789', BANK_TRANSFER_ACCOUNT_NAME='TEST RECIPIENT',
    BANK_TRANSFER_SUB_ACCOUNT='', SEPAY_WEBHOOK_SECRET='test-webhook-secret-at-least-32-characters')


@override_settings(**BANK)
class BankTransferTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        fixtures.IntegratedRestaurantFlowTests.setUpTestData.__func__(cls)

    revision = fixtures.IntegratedRestaurantFlowTests.revision
    ready_order_for_payment = fixtures.IntegratedRestaurantFlowTests.ready_order_for_payment

    def checkout(self):
        self.order = self.ready_order_for_payment()
        return bank_transfer_services.create_checkout(actor=self.users['CASHIER'], order_id=self.order.pk)

    def payload(self, row, **changes):
        return dict(id=98765, gateway='VPBank', accountNumber='123456789', subAccount='',
            code=row.reference, content=f'Thanh toan {row.reference}', transferType='in',
            transferAmount=int(row.amount), referenceCode='BANKREF01',
            transactionDate=timezone.localtime().strftime('%Y-%m-%d %H:%M:%S'), **changes)

    def deliver(self, data, secret=BANK['SEPAY_WEBHOOK_SECRET'], stamp=None):
        stamp = str(stamp or int(time.time()))
        raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
        signature = 'sha256='+hmac.new(secret.encode(), stamp.encode()+b'.'+raw, hashlib.sha256).hexdigest()
        return Client(enforce_csrf_checks=True).post(reverse('bank_transfer:webhook'), raw,
            content_type='application/json', HTTP_X_SEPAY_TIMESTAMP=stamp, HTTP_X_SEPAY_SIGNATURE=signature)

    def test_qr_protocol_and_no_money_before_bank_receipt(self):
        row = self.checkout()
        qr = bank_transfer.qr_payload(row.bank_bin, row.account_number, row.amount, row.reference)
        self.assertEqual(qr[-4:], f'{crc_hqx(qr[:-4].encode(), 0xFFFF):04X}')
        self.assertIn('0010A000000727', qr)
        self.assertIn('0208QRIBFTTA', qr)
        self.assertIn('5303704', qr)
        self.assertIn('540595000', qr)
        self.assertEqual(bank_transfer_services.create_checkout(actor=self.users['CASHIER'], order_id=self.order.pk).pk, row.pk)
        self.assertFalse(Payment.objects.exists())
        page = self.client.get(reverse('bank_transfer:result', args=[row.token]))
        self.assertContains(page, 'TEST RECIPIENT')
        self.assertContains(page, 'data:image/png;base64,')
        self.assertNotContains(page, 'received_transfer')

    def test_authenticated_receipt_settles_once_and_state_announces_success(self):
        row = self.checkout()
        data = self.payload(row)
        for _ in range(2):
            self.assertEqual(self.deliver(data).status_code, 201)
        row.refresh_from_db()
        self.assertEqual(row.status, 'PAID')
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(BankTransferReceipt.objects.count(), 1)
        self.assertEqual(Invoice.objects.get().payment_method, 'BANK_TRANSFER')
        state = self.client.get(reverse('bank_transfer:state', args=[row.token])).json()
        self.assertTrue(state['paid'])
        self.assertIn('Ngân hàng đã xác nhận', state['message'])
        self.assertEqual(state['return_url'], '')

    def test_momo_concatenated_reference_is_matched_and_settles_only_once(self):
        row = self.checkout()
        data = self.payload(row)
        data.update(code=None, content=f'NHAN TU 0000000000000 TRACE 295870 ND 123456789012{row.reference}C HUYEN TIENOQCH000Ro4NVMOMO123456789012MOM O')
        for _ in range(2):
            self.assertEqual(self.deliver(data).status_code, 201)
        row.refresh_from_db()
        self.assertEqual(row.status, 'PAID')
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(BankTransferReceipt.objects.count(), 1)

    def test_momo_content_does_not_bypass_amount_check_or_match_two_references(self):
        row = self.checkout()
        data = self.payload(row)
        data.update(code=None, content=f'163593324434{row.reference}C', transferAmount=1)
        self.assertEqual(self.deliver(data).status_code, 201)
        row.refresh_from_db()
        self.assertEqual(row.status, 'REVIEW')
        self.assertFalse(Payment.objects.exists())
        data.update(id=98766, transferAmount=int(row.amount), content=f'prefix{row.reference}C otherCQ'+('A'*20))
        self.assertEqual(self.deliver(data).status_code, 201)
        self.assertFalse(BankTransferReceipt.objects.filter(provider_id='98766').exists())

    def test_bad_signature_old_timestamp_and_unsigned_body_cannot_mark_paid(self):
        row = self.checkout()
        data = self.payload(row)
        self.assertEqual(self.deliver(data, secret='wrong-secret').status_code, 401)
        self.assertEqual(self.deliver(data, stamp=int(time.time())-301).status_code, 401)
        self.assertEqual(self.client.post(reverse('bank_transfer:webhook'), data, content_type='application/json').status_code, 401)
        row.refresh_from_db()
        self.assertEqual(row.status, 'PENDING')
        self.assertFalse(Payment.objects.exists())

    def test_wrong_money_account_bank_or_va_requires_review(self):
        row = self.checkout()
        for i, changes in enumerate(({'transferAmount':1}, {'accountNumber':'9999'}, {'gateway':'OtherBank'}, {'subAccount':'OTHER'})):
            BankTransferTransaction.objects.filter(pk=row.pk).update(status='PENDING')
            data = self.payload(row)
            data.update(id=200+i, **changes)
            self.assertEqual(self.deliver(data).status_code, 201)
            row.refresh_from_db()
            self.assertEqual(row.status, 'REVIEW')
        self.assertFalse(Payment.objects.exists())

    def test_unknown_reference_outgoing_and_sample_id_zero_do_not_settle(self):
        row = self.checkout()
        data = self.payload(row)
        data.update(id=0)
        self.assertEqual(self.deliver(data).status_code, 400)
        data.update(id=111, transferType='out')
        self.assertEqual(self.deliver(data).status_code, 201)
        data.update(transferType='in', code='CQ'+'A'*20, content='unrelated')
        self.assertEqual(self.deliver(data).status_code, 201)
        self.assertFalse(BankTransferReceipt.objects.exists())
        self.assertFalse(Payment.objects.exists())

    def test_pending_transfer_blocks_manual_collection_and_zalopay(self):
        row = self.checkout()
        for method in ('CASH', 'BANK_TRANSFER'):
            with self.assertRaises(ValidationError):
                services.process_payment(actor=self.users['CASHIER'], order_id=self.order.pk, payment_method=method)
        row.refresh_from_db()
        self.assertEqual(row.status, 'PENDING')
        self.assertFalse(Payment.objects.exists())

    def test_expired_transfer_still_blocks_manual_collection_and_late_money_needs_review(self):
        row = self.checkout()
        BankTransferTransaction.objects.filter(pk=row.pk).update(expires_at=timezone.now()-timedelta(minutes=1))
        with self.assertRaises(ValidationError):
            services.process_payment(actor=self.users['CASHIER'], order_id=self.order.pk, payment_method='CASH')
        with self.assertRaises(ValidationError):
            bank_transfer_services.create_checkout(actor=self.users['CASHIER'], order_id=self.order.pk)
        self.assertEqual(self.deliver(self.payload(row)).status_code, 201)
        row.refresh_from_db()
        self.assertEqual(row.status, 'REVIEW')
        self.assertFalse(Payment.objects.exists())
        self.assertFalse(Invoice.objects.exists())

    def test_second_real_receipt_is_kept_for_review_without_second_invoice(self):
        row = self.checkout()
        data = self.payload(row)
        self.assertEqual(self.deliver(data).status_code, 201)
        data.update(id=123456, referenceCode='SECONDREALTRANSFER')
        self.assertEqual(self.deliver(data).status_code, 201)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(Invoice.objects.count(), 1)
        self.assertEqual(BankTransferReceipt.objects.filter(outcome='REVIEW').count(), 1)

    def test_changed_order_and_conflicting_duplicate_never_collect_twice(self):
        row = self.checkout()
        Order.objects.filter(pk=self.order.pk).update(revision=row.order_revision+1)
        data = self.payload(row)
        self.assertEqual(self.deliver(data).status_code, 201)
        row.refresh_from_db()
        self.assertEqual(row.status, 'REVIEW')
        data['transferAmount'] += 1
        self.assertEqual(self.deliver(data).status_code, 400)
        self.assertFalse(Payment.objects.exists())

    def test_checkout_permission_and_client_cannot_choose_amount_or_recipient(self):
        order = self.ready_order_for_payment()
        url = reverse('bank_transfer:create', args=[order.pk])
        self.client.force_login(self.users['WAITER'])
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.users['CASHIER'])
        self.assertEqual(self.client.post(url, {'amount':1, 'account_number':'9999'}).status_code, 302)
        row = BankTransferTransaction.objects.get()
        self.assertEqual(row.amount, 95000)
        self.assertEqual(row.account_number, '123456789')

    @override_settings(BANK_TRANSFER_ENABLED=False)
    def test_unlinked_feature_stays_disabled(self):
        self.assertFalse(bank_transfer.enabled())


@override_settings(**BANK)
class BankTransferConcurrencyTests(TransactionTestCase):
    serialized_rollback = True
    revision = fixtures.IntegratedRestaurantFlowTests.revision
    ready_order_for_payment = fixtures.IntegratedRestaurantFlowTests.ready_order_for_payment
    payload = BankTransferTests.payload

    def setUp(self):
        fixtures.IntegratedRestaurantFlowTests.setUpTestData.__func__(type(self))
        self.order = self.ready_order_for_payment()

    def race(self, operation):
        barrier = Barrier(2)
        def work():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return operation()
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(work) for _ in range(2)]
            return [f.result(timeout=30) for f in futures]

    def test_concurrent_receipts_finalize_once(self):
        row = bank_transfer_services.create_checkout(actor=self.users['CASHIER'], order_id=self.order.pk)
        data = self.payload(row)
        result = self.race(lambda: bank_transfer_services.process_receipt(data).pk)
        self.assertEqual(result[0], result[1])
        self.assertEqual(BankTransferReceipt.objects.count(), 1)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(Invoice.objects.count(), 1)

    def test_concurrent_checkout_creates_one_reference(self):
        result = self.race(lambda: bank_transfer_services.create_checkout(
            actor=self.users['CASHIER'], order_id=self.order.pk).pk)
        self.assertEqual(result[0], result[1])
        self.assertEqual(BankTransferTransaction.objects.count(), 1)

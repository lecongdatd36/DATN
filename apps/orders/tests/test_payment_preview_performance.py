from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.bookings.models import Booking
from apps.customers.models import Customer, MembershipTier
from apps.menu.models import Category, Dish, Unit
from apps.orders.models import Invoice, Order, OrderItem
from apps.orders.selectors import payable_table_orders
from apps.orders.services import payment_preview, payment_previews
from apps.reservations.models import DepositAllocation, DepositPayment, DepositRefund, Reservation
from apps.seating.models import Area, DiningTable


class PaymentPreviewPerformanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        MembershipTier.objects.update(is_active=False)
        MembershipTier.objects.create(name="Preview base", minimum_spending=0, discount_percent=5)
        cls.tier = MembershipTier.objects.create(name="Preview gold", minimum_spending=100000, discount_percent=10)
        MembershipTier.objects.create(
            name="Preview disabled", minimum_spending=100000, discount_percent=50, is_active=False,
        )
        customer = Customer.objects.create(full_name="Preview customer", phone="0912345678", total_spending=100000)
        area = Area.objects.create(name="Preview area")
        dish = Dish.objects.create(
            code="PREVIEW", name="Preview dish", price=10000,
            category=Category.objects.create(name="Preview category"),
            unit=Unit.objects.create(name="Preview unit"),
        )
        now = timezone.now()
        cls.order_ids = []
        for number in range(10):
            table = DiningTable.objects.create(code=f"PV{number:02d}", area=area, capacity=4)
            booking = Booking.objects.create(
                table=table, customer=customer, customer_name=customer.full_name, party_size=2,
                starts_at=now, ends_at=now + timedelta(hours=2), status="SEATED",
            )
            order = Order.objects.create(
                booking=booking, table=table, customer=customer, status="PAYMENT_REQUESTED",
                promotion_code_snapshot="SAVED", promotion_discount_amount=1000,
            )
            cls.order_ids.append(order.pk)
            OrderItem.objects.create(
                order=order, dish=dish, dish_code=dish.code, dish_name=dish.name,
                unit_name=dish.unit.name, unit_price=10000, quantity=2, status="SERVED",
            )
            reservation = Reservation.objects.create(
                booking=booking, mode="TABLE", status="SEATED", source_digest="p" * 64,
                full_name=customer.full_name, phone=customer.phone, party_size=2, starts_at=now,
            )
            for status, amount in (("PAID", 8000), ("REVIEW", 2000), ("PENDING", 50000), ("FAILED", 50000)):
                DepositPayment.objects.create(
                    reservation=reservation, txn_ref=f"preview-{number}-{status}", amount=amount,
                    status=status, revision=1,
                )
            for status, amount in (("COMPLETED", 1000), ("REQUESTED", 2000), ("APPROVED", 1000), ("REJECTED", 9000)):
                DepositRefund.objects.create(reservation=reservation, amount=amount, reason="Test", status=status)
            invoice = Invoice.objects.create(order=order, invoice_code=f"PREVIEW-{number}")
            DepositAllocation.objects.create(reservation=reservation, invoice=invoice, amount=1000)

    def orders(self):
        return list(Order.objects.filter(pk__in=self.order_ids).select_related("customer").prefetch_related("items"))

    def test_ten_quotes_use_five_reads_and_match_individual_calculation(self):
        orders = self.orders()
        with CaptureQueriesContext(connection) as individual_queries:
            expected = {order.pk: payment_preview(order) for order in orders}
        with self.assertNumQueries(5):
            actual = payment_previews(orders)
        self.assertGreaterEqual(len(individual_queries), 60)
        self.assertEqual(actual, expected)
        for preview in actual.values():
            self.assertEqual(preview["membership_discount"], Decimal(2000))
            self.assertEqual(preview["deposit_credit"], Decimal(5000))
            self.assertEqual(preview["due"], Decimal(12000))

    def test_batches_read_fresh_tiers_and_deposits_each_time(self):
        orders = self.orders()
        self.assertEqual(payment_previews(orders)[orders[0].pk]["due"], Decimal(12000))
        MembershipTier.objects.filter(pk=self.tier.pk).update(discount_percent=20)
        DepositPayment.objects.filter(status="PAID").update(amount=9000)
        for preview in payment_previews(orders).values():
            self.assertEqual(preview["membership_discount"], Decimal(4000))
            self.assertEqual(preview["deposit_credit"], Decimal(6000))
            self.assertEqual(preview["due"], Decimal(9000))

    def test_ineligible_reservation_and_missing_booking_have_no_credit(self):
        Reservation.objects.update(status="CANCELLED")
        Order.objects.filter(pk=self.order_ids[0]).update(booking=None, customer=None)
        orders = self.orders()
        actual = payment_previews(orders)
        self.assertEqual(actual, {order.pk: payment_preview(order) for order in orders})
        self.assertTrue(all(preview["deposit_credit"] == 0 for preview in actual.values()))

    def test_empty_batch_needs_no_queries(self):
        with self.assertNumQueries(0):
            self.assertEqual(payment_previews([]), {})

    def test_bulk_payment_list_stays_at_seven_queries(self):
        with self.assertNumQueries(7):
            orders = payable_table_orders()
        self.assertEqual(len(orders), 10)
        self.assertTrue(all(order.payable_amount == Decimal(12000) for order in orders))

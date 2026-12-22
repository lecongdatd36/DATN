"""Live snapshots stay current while batching independent aggregates."""

import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db.models import Count, Max
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.utils import timezone

from apps.menu.models import Category, Dish, Unit
from apps.orders.kitchen_views import KitchenStateView
from apps.orders.models import Order, OrderItem
from apps.orders.sales_views import SalesStateView
from apps.seating.models import Area, DiningTable
from core.query_stats import queryset_counts, queryset_summaries
from core.middleware import RequestTimingMiddleware


class LiveQueryPerformanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = get_user_model().objects.create_superuser(username="live_query_manager")
        area = Area.objects.create(name="Live query area")
        cls.table = DiningTable.objects.create(code="LQ01", area=area, capacity=4)
        cls.order = Order.objects.create(table=cls.table, status=Order.Status.IN_PROGRESS)
        category = Category.objects.create(name="Live query category")
        unit = Unit.objects.create(name="Live query unit")
        dish = Dish.objects.create(category=category, unit=unit, code="LQ01", name="Live query dish", price=50000)
        cls.item = OrderItem.objects.create(
            order=cls.order, dish=dish, dish_code=dish.code, dish_name=dish.name,
            unit_name=unit.name, unit_price=50000, quantity=1, status=OrderItem.Status.PENDING,
            sent_at=timezone.now(),
        )

    def request(self, **headers):
        request = RequestFactory().get("/", **headers)
        request.user = self.manager
        return request

    def test_batched_counts_match_independent_queries_and_preserve_empty_sources(self):
        sources = {
            "open_orders": Order.objects.filter(status=Order.Status.IN_PROGRESS),
            "pending_items": OrderItem.objects.filter(status=OrderItem.Status.PENDING),
            "no_matches": Order.objects.filter(pk=-1),
            "known_empty": OrderItem.objects.none(),
        }
        expected = {key: queryset.count() for key, queryset in sources.items()}
        with self.assertNumQueries(1):
            self.assertEqual(queryset_counts(sources), expected)

    def test_batched_summaries_match_aggregates_and_observe_changes_immediately(self):
        sources = {
            "orders": (Order.objects.filter(status=Order.Status.IN_PROGRESS), "updated_at"),
            "items": (OrderItem.objects.filter(status=OrderItem.Status.PENDING), "updated_at"),
            "empty": (Order.objects.filter(pk=-1), "updated_at"),
        }
        expected = {
            key: queryset.aggregate(count=Count("pk"), latest=Max(field))
            for key, (queryset, field) in sources.items()
        }
        with self.assertNumQueries(1):
            self.assertEqual(queryset_summaries(sources), expected)
        OrderItem.objects.filter(pk=self.item.pk).update(status=OrderItem.Status.COOKING)
        with self.assertNumQueries(1):
            changed = queryset_summaries(sources)
        self.assertEqual(changed["items"], {"count": 0, "latest": None})

    def test_empty_snapshot_needs_no_database(self):
        with self.assertNumQueries(0):
            self.assertEqual(queryset_counts({}), {})
            self.assertEqual(queryset_summaries({}), {})

    def test_request_timing_reports_sql_queries_and_removes_wrapper(self):
        wrappers_before = list(connection.execute_wrappers)

        def view(request):
            Order.objects.count()
            OrderItem.objects.count()
            return HttpResponse("ok")

        response = RequestTimingMiddleware(view)(self.request())
        timing = response["Server-Timing"]
        self.assertIn("app;dur=", timing)
        self.assertIn("sql;dur=", timing)
        self.assertIn('desc="2 queries"', timing)
        self.assertEqual(connection.execute_wrappers, wrappers_before)

    def test_request_timing_removes_wrapper_after_view_failure(self):
        wrappers_before = list(connection.execute_wrappers)

        def view(request):
            Order.objects.count()
            raise RuntimeError("view failed")

        with self.assertRaisesMessage(RuntimeError, "view failed"):
            RequestTimingMiddleware(view)(self.request())
        self.assertEqual(connection.execute_wrappers, wrappers_before)

    def test_sales_poll_uses_one_snapshot_query_and_etag_tracks_mutations(self):
        with patch("apps.orders.sales_views._run_polling_maintenance"):
            with self.assertNumQueries(1):
                response = SalesStateView.as_view()(self.request())
            first = json.loads(response.content)
            self.assertEqual(first["items"]["count"], 1)
            self.assertEqual(first["qr_service_requests"], {"count": 0, "latest": None})
            unchanged = SalesStateView.as_view()(self.request(HTTP_IF_NONE_MATCH=response["ETag"]))
            self.assertEqual(unchanged.status_code, 304)
            Order.objects.filter(pk=self.order.pk).update(status=Order.Status.COMPLETED, updated_at=timezone.now())
            changed = SalesStateView.as_view()(self.request(HTTP_IF_NONE_MATCH=response["ETag"]))
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(json.loads(changed.content)["items"]["count"], 0)
        self.assertNotEqual(changed["ETag"], response["ETag"])

    def test_kitchen_poll_reads_counts_and_latest_in_one_query(self):
        with self.assertNumQueries(1):
            response = KitchenStateView.as_view()(self.request())
        payload = json.loads(response.content)
        self.assertEqual(payload["counts"], {"PENDING": 1, "COOKING": 0, "READY": 0})
        self.assertEqual(payload["queue"]["count"], 1)
        OrderItem.objects.filter(pk=self.item.pk).update(status=OrderItem.Status.SERVED, updated_at=timezone.now())
        with self.assertNumQueries(1):
            response = KitchenStateView.as_view()(self.request())
        payload = json.loads(response.content)
        self.assertEqual(payload["counts"], {"PENDING": 0, "COOKING": 0, "READY": 0})
        self.assertEqual(payload["queue"], {"count": 0, "latest": None})

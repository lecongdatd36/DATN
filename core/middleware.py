import logging
from contextlib import ExitStack
from time import perf_counter

from django.conf import settings
from django.db import connections


performance_logger = logging.getLogger("qlnh.performance")


class DatabaseTiming:
    """Measure SQL execution without logging SQL text or parameter values."""

    def __init__(self):
        self.query_count = 0
        self.duration_ms = 0.0

    def __call__(self, execute, sql, params, many, context):
        started_at = perf_counter()
        try:
            return execute(sql, params, many, context)
        finally:
            self.query_count += 1
            self.duration_ms += (perf_counter() - started_at) * 1000


class RequestTimingMiddleware:
    """Expose server duration and log requests that exceed the operating SLA."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started_at = perf_counter()
        database = DatabaseTiming()
        with ExitStack() as stack:
            for connection in connections.all():
                stack.enter_context(connection.execute_wrapper(database))
            response = self.get_response(request)
        duration_ms = (perf_counter() - started_at) * 1000
        response["Server-Timing"] = (
            f'app;dur={duration_ms:.1f}, sql;dur={database.duration_ms:.1f};desc="{database.query_count} queries"'
        )

        threshold_ms = settings.SLOW_REQUEST_THRESHOLD_MS
        if duration_ms >= threshold_ms:
            performance_logger.warning(
                "slow_request method=%s path=%s status=%s duration_ms=%.1f sql_ms=%.1f queries=%s threshold_ms=%s",
                request.method,
                request.path,
                response.status_code,
                duration_ms,
                database.duration_ms,
                database.query_count,
                threshold_ms,
            )
        return response

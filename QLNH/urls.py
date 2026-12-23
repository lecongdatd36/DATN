"""Trang công khai, tài khoản nội bộ và Django Admin."""

from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path
from django.views.i18n import JavaScriptCatalog
from django.views.decorators.cache import never_cache
from apps.customer_portal.views import CustomerHomeView

from apps.accounts.admin import admin_site
from core.notification_views import notification_state

urlpatterns = [
    path("i18n/", include("django.conf.urls.i18n")),
    path("jsi18n/", never_cache(JavaScriptCatalog.as_view()), name="javascript-catalog"),
    path("payments/zalopay/", include("apps.orders.zalopay_urls")),
    path('payments/bank-transfer/', include('apps.orders.bank_transfer_urls')),
    path("notifications/state/", notification_state, name="notification_state"),
    path("", CustomerHomeView.as_view(), name="home"),
    path("menu/", include("apps.customer_portal.urls")),
    path("reservations/", include("apps.customer_portal.reservation_urls")),
    path("reservations/online/", include("apps.reservations.urls")),
    path("tai-khoan/", include("apps.accounts.urls")),
    path("nhan-vien/", include("apps.employees.urls")),
    path("cham-cong/", include("apps.workforce.urls")),
    path("khach-hang/", include("apps.customers.urls")),
    path("ban/", include("apps.seating.urls")),
    path("dat-ban/", include("apps.bookings.urls")),
    path("thuc-don/", include("apps.menu.urls")),
    path("don-hang/", include("apps.orders.urls")),
    path("sales/", include("apps.orders.sales_urls")),
    path("staff/kitchen/", include("apps.orders.kitchen_urls")),
    path("staff/inventory/", include("apps.inventory.urls")),
    path("bao-cao/", include("apps.reports.urls")),
    path("admin/", admin_site.urls),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

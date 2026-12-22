from django.core.management.base import BaseCommand

from apps.bookings.services import expire_overdue_bookings


class Command(BaseCommand):
    help = "Giải phóng giữ chỗ hết hạn và đồng bộ bàn; đặt bàn trễ cần quản lý xác nhận."

    def handle(self, *args, **options):
        expired_holds = expire_overdue_bookings()
        self.stdout.write(self.style.SUCCESS(
            f"Đã giải phóng {expired_holds} yêu cầu giữ chỗ hết hạn; khách đến trễ cần quản lý xác nhận."
        ))

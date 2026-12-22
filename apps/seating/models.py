from uuid import uuid4

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models.functions import Lower


class Area(models.Model):
    name = models.CharField("Tên khu vực", max_length=100)
    floor = models.PositiveSmallIntegerField("Tầng", default=0, validators=[MaxValueValidator(99)], help_text="0 là tầng trệt; 1, 2… là các tầng phía trên.")
    window_side = models.CharField("Phía có cửa sổ trên sơ đồ", max_length=6, blank=True, choices=[("", "Chưa cấu hình"), ("left", "Bên trái"), ("right", "Bên phải"), ("top", "Phía trên")])
    is_active = models.BooleanField("Đang sử dụng", default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "khu vực"
        verbose_name_plural = "khu vực"
        ordering = ("name", "pk")
        constraints = [
            models.UniqueConstraint(Lower("name"), name="seating_area_name_unique", violation_error_message="Tên khu vực đã tồn tại."),
            models.CheckConstraint(condition=models.Q(name__regex=r"\S"), name="seating_area_name_not_blank"),
        ]

    def __str__(self):
        return self.name


class DiningTable(models.Model):
    class Position(models.TextChoices):
        UNSPECIFIED = "UNSPECIFIED", "Chưa mô tả vị trí"
        WINDOW = "WINDOW", "Cạnh cửa sổ"
        CENTER = "CENTER", "Trung tâm"
        WALL = "WALL", "Sát tường"
        ENTRANCE = "ENTRANCE", "Gần lối vào"
        PRIVATE = "PRIVATE", "Góc riêng tư"
        OUTDOOR = "OUTDOOR", "Ngoài trời"

    class Status(models.TextChoices):
        AVAILABLE = "AVAILABLE", "Trống"
        RESERVED = "RESERVED", "Đã đặt"
        OCCUPIED = "OCCUPIED", "Đang phục vụ"
        CLEANING = "CLEANING", "Cần dọn"

    code = models.CharField(
        "Mã bàn", max_length=20, unique=True,
        validators=[RegexValidator(r"\A[A-Z0-9][A-Z0-9_-]{0,19}\Z", "Mã bàn chỉ gồm chữ A–Z, số, dấu gạch ngang hoặc gạch dưới; bắt đầu bằng chữ hoặc số.")],
        error_messages={"unique": "Mã bàn đã tồn tại."},
    )
    area = models.ForeignKey(Area, on_delete=models.PROTECT, related_name="tables", verbose_name="Khu vực")
    name = models.CharField("Tên bàn", max_length=100, blank=True)
    capacity = models.PositiveSmallIntegerField("Số chỗ ngồi", validators=[MinValueValidator(1), MaxValueValidator(100)])
    position = models.CharField("Vị trí bàn", max_length=12, choices=Position.choices, default=Position.UNSPECIFIED)
    map_column = models.PositiveSmallIntegerField("Cột trên sơ đồ", null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(6)])
    map_row = models.PositiveSmallIntegerField("Hàng trên sơ đồ", null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(12)])
    status = models.CharField("Trạng thái", max_length=12, choices=Status.choices, default=Status.AVAILABLE, db_index=True)
    is_active = models.BooleanField("Đang sử dụng", default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "bàn"
        verbose_name_plural = "bàn"
        ordering = ("area__name", "code", "pk")
        permissions = [("manage_seating", "Quản lý khu vực và bàn")]
        constraints = [
            models.CheckConstraint(condition=models.Q(map_column__isnull=True, map_row__isnull=True) | models.Q(map_column__isnull=False, map_row__isnull=False, map_column__gte=1, map_column__lte=6, map_row__gte=1, map_row__lte=12), name="seating_map_coordinates_valid"),
            models.CheckConstraint(condition=models.Q(capacity__gte=1, capacity__lte=100), name="seating_capacity_range"),
            models.CheckConstraint(condition=models.Q(code__regex=r"^[A-Z0-9][A-Z0-9_-]{0,19}$"), name="seating_code_canonical"),
            models.CheckConstraint(condition=models.Q(status__in=["AVAILABLE", "RESERVED", "OCCUPIED", "CLEANING"]), name="seating_table_valid_status"),
        ]

    @property
    def table_code(self):
        return self.code

    @property
    def location_label(self):
        floor = f"Tầng {self.area.floor}" if self.area.floor else "Tầng trệt"
        return f"{floor} · {self.area.name} · {self.get_position_display()}"

    def clean(self):
        super().clean()
        from django.core.exceptions import ValidationError
        if (self.map_column is None) != (self.map_row is None):
            raise ValidationError("Nhập cả hàng và cột để xác định vị trí bàn trên sơ đồ.")
        if self.map_column is not None and self.area_id and self.is_active and DiningTable.objects.filter(
                area_id=self.area_id, map_column=self.map_column, map_row=self.map_row, is_active=True).exclude(pk=self.pk).exists():
            raise ValidationError("Vị trí này đã có bàn trong khu vực. Chọn hàng hoặc cột khác.")

    @property
    def is_available(self):
        """Bàn còn được cấu hình sử dụng; trạng thái vận hành kiểm tra riêng."""
        return self.is_active and self.area.is_active

    def __str__(self):
        return self.code


class DiningTableQRToken(models.Model):
    table = models.OneToOneField(DiningTable, on_delete=models.CASCADE, related_name="qr_token")
    token = models.UUIDField(default=uuid4, unique=True, editable=False, db_index=True)
    is_active = models.BooleanField(default=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    rotated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "mã QR bàn"
        verbose_name_plural = "mã QR bàn"
        ordering = ("table__code", "pk")

    @property
    def is_valid(self):
        from django.utils import timezone
        return self.is_active and self.table.is_active and self.table.area.is_active and (
            self.expires_at is None or self.expires_at > timezone.now()
        )

    def __str__(self):
        return f"QR {self.table.code}"


class SeatingActivityLog(models.Model):
    class Action(models.TextChoices):
        CREATE = "CREATE", "Thêm mới"
        UPDATE = "UPDATE", "Cập nhật"

    class Entity(models.TextChoices):
        AREA = "AREA", "Khu vực"
        TABLE = "TABLE", "Bàn"

    entity = models.CharField("Loại", max_length=10, choices=Entity.choices)
    object_id = models.PositiveBigIntegerField("ID đối tượng")
    label_snapshot = models.CharField("Tên / mã tại thời điểm thao tác", max_length=100)
    action = models.CharField("Hành động", max_length=10, choices=Action.choices)
    description = models.TextField("Nội dung")
    performed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    actor_snapshot = models.CharField("Người thực hiện", max_length=150)
    created_at = models.DateTimeField("Thời gian", auto_now_add=True)

    class Meta:
        verbose_name = "nhật ký khu vực và bàn"
        verbose_name_plural = "nhật ký khu vực và bàn"
        ordering = ("-created_at", "-pk")

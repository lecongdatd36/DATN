"""One deposit calculation shared by public, staff and payment previews."""
from decimal import Decimal, ROUND_HALF_UP
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

SEATING_NEEDS = (
    ("STANDARD", _("Bàn thông thường")),
    ("MULTIPLE", _("Cần ghép nhiều bàn")),
    ("PRIVATE", _("Phòng riêng")),
)

DEPOSIT_RULES = (
    ("SMALL_GROUP", _("Nhóm nhỏ, không yêu cầu cọc giữ bàn")),
    ("GROUP", _("Cọc giữ chỗ cho nhóm đông khách")),
    ("MULTIPLE", _("Cọc cho yêu cầu ghép nhiều bàn")),
    ("PRIVATE", _("Cọc cho yêu cầu phòng riêng")),
    ("READY", _("Cọc món yêu cầu chuẩn bị trước")),
    ("READY_FULL", _("Thanh toán toàn bộ tiền món chuẩn bị trước")),
    ("FOOD_HALF", _("Cọc 50% tiền món chế biến khi khách đến")),
    ("FOOD_PREPAY", _("Thanh toán trước toàn bộ tiền món")),
    ("LEGACY", _("Chính sách đã chốt trước khi cập nhật")),
)


def deposit_quote(*, policy, party_size, mode="TABLE", subtotal=0, seating_need="STANDARD", food_prepayment=False):
    if type(party_size) is not int or not 1 <= party_size <= 100 or seating_need not in dict(SEATING_NEEDS):
        raise ValidationError(_("Số khách hoặc nhu cầu bố trí bàn không hợp lệ."))
    if food_prepayment:
        if mode != "TABLE" or Decimal(subtotal) <= 0:
            raise ValidationError(_("Thanh toán trước toàn bộ tiền món chỉ áp dụng cho đơn chế biến khi khách đến có món đã chọn."))
        amount, rule = Decimal(subtotal), "FOOD_PREPAY"
    elif mode == "READY":
        if policy.get("deposit_policy_version", 1) < 3:
            ready_percent = Decimal(policy.get("ready_percent", 50))
            amount = (Decimal(subtotal) * ready_percent / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
            rule = "READY"
        else:
            amount, rule = Decimal(subtotal), "READY_FULL"
    elif mode != "TABLE":
        raise ValidationError(_("Cách chuẩn bị món không hợp lệ."))
    elif Decimal(subtotal) > 0 and policy.get("deposit_policy_version", 1) >= 3:
        amount = (Decimal(subtotal) / 2).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        rule = "FOOD_HALF"
    elif policy.get("deposit_policy_version", 1) < 2:
        amount, rule = Decimal(policy["table_deposit"]), "LEGACY"
    else:
        if seating_need == "PRIVATE" and policy.get("require_private_room_deposit", True):
            rule = "PRIVATE"
        elif seating_need == "MULTIPLE" and policy.get("require_multiple_tables_deposit", True):
            rule = "MULTIPLE"
        elif policy.get("require_group_deposit", True) and party_size >= policy.get("deposit_min_guests", 6):
            rule = "GROUP"
        else:
            rule = "SMALL_GROUP"
        amount = Decimal(0) if rule == "SMALL_GROUP" else Decimal(policy["table_deposit"])
    return {"amount": amount, "rule": rule, "label": dict(DEPOSIT_RULES)[rule],
        "needs_review": mode == "READY" or seating_need != "STANDARD"}

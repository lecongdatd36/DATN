from django import forms
from django.db.models import Q

from apps.accounts.forms import BootstrapFormMixin
from .models import Area, DiningTable


class AreaForm(BootstrapFormMixin, forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["floor"].required = False
        self.fields["is_active"].widget.attrs["class"] = "form-check-input ms-2"

    class Meta:
        model = Area
        fields = ("name", "floor", "window_side", "is_active")
        help_texts = {"is_active": "Khi ngừng khu vực, tất cả bàn thuộc khu vực tạm thời không sử dụng được. Mở lại khu vực sẽ cho phép dùng các bàn còn được bật."}

    def clean_name(self):
        return " ".join(self.cleaned_data["name"].split())

    def clean_floor(self):
        return self.cleaned_data.get("floor") if self.cleaned_data.get("floor") is not None else self.instance.floor


class DiningTableForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = DiningTable
        fields = ("code", "area", "capacity", "position", "map_column", "map_row", "is_active")
        widgets = {"capacity": forms.NumberInput(attrs={"min": 1, "max": 100})}
        help_texts = {"code": "Mã bàn duy nhất trong nhà hàng, ví dụ B01 hoặc T2-B01.", "is_active": "Bỏ chọn khi bàn cần bảo trì hoặc ngừng sử dụng.", "map_column": "Từ 1 đến 6, tính từ trái sang phải. Để trống cả hàng và cột nếu chưa có vị trí thực tế.", "map_row": "Từ 1 đến 12, tính từ trên xuống dưới."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["position"].required = False
        self.fields["is_active"].widget.attrs["class"] = "form-check-input ms-2"
        self.fields["area"].queryset = Area.objects.filter(Q(is_active=True) | Q(pk=self.instance.area_id))

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()

    def clean_position(self):
        return self.cleaned_data.get("position") or self.instance.position


class AreaFilterForm(BootstrapFormMixin, forms.Form):
    q = forms.CharField(label="Tìm khu vực", required=False, max_length=100)
    status = forms.ChoiceField(label="Trạng thái", required=False, choices=[("", "Tất cả trạng thái"), ("active", "Đang sử dụng"), ("inactive", "Ngừng sử dụng")])


class TableFilterForm(AreaFilterForm):
    q = forms.CharField(label="Tìm mã bàn / khu vực", required=False, max_length=100)
    area = forms.ModelChoiceField(label="Khu vực", queryset=Area.objects.all(), required=False, empty_label="Tất cả khu vực")
    status = forms.ChoiceField(label="Trạng thái bàn", required=False, choices=[
        ("", "Tất cả trạng thái"), ("empty", "Trống hiện tại"),
        ("occupied", "Đang phục vụ"), ("reserved", "Đang giữ chỗ"),
        ("cleaning", "Cần dọn"),
        ("inactive", "Ngừng sử dụng"), ("active", "Đang mở (mọi trạng thái)"),
    ])

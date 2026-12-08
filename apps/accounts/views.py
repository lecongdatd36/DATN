"""Xử lý request/response; nghiệp vụ quản lý tài khoản nằm trong services."""

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator
from django.utils.functional import cached_property
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.generic import DetailView, FormView, ListView, TemplateView, UpdateView

from core.mixins import ManagerRequiredMixin
from core.forms import add_service_errors, filter_query_string
from core.pdf import PDFExportMixin

from .forms import (
    AccountCreateForm,
    AccountFilterForm,
    AccountUpdateForm,
    EmployeePasswordResetForm,
    LoginForm,
    PasswordChangeForm,
)
from .permissions import can_manage_target, can_view_account
from .selectors import account_list
from .services import (
    change_own_password,
    create_account_with_profile,
    delete_account,
    reset_employee_password,
    set_account_active,
    update_employee_account,
)

User = get_user_model()


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def get_success_url(self):
        from core.devices import device_login_redirect, is_mobile_request

        explicit = self.get_redirect_url()
        if explicit:
            return device_login_redirect(self.request, explicit)
        groups = set(self.request.user.groups.values_list("name", flat=True))
        if "MANAGER" in groups or self.request.user.is_superuser:
            return str(reverse_lazy("accounts:workspace"))
        if "KITCHEN" in groups:
            return str(reverse_lazy("kitchen:workspace"))
        if "INVENTORY" in groups:
            return str(reverse_lazy("inventory:workspace"))
        if groups.intersection({"WAITER", "CASHIER"}):
            if is_mobile_request(self.request):
                return str(reverse_lazy("sales:mobile"))
            return str(reverse_lazy("sales:workspace"))
        return str(reverse_lazy("accounts:workspace"))


class LogoutView(auth_views.LogoutView):
    """Django 5.2 chỉ cho đăng xuất bằng POST có CSRF."""

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.success(request, "Bạn đã đăng xuất.")
        return response


@method_decorator(never_cache, name="dispatch")
class WorkspaceView(LoginRequiredMixin, PDFExportMixin, TemplateView):
    pdf_builder = "apps.reports.pdf_exports.dashboard_report"
    template_name = "accounts/workspace.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from apps.reports.permissions import has_report_permission
        if has_report_permission(self.request.user):
            from .dashboard import dashboard_data
            days = self.request.GET.get('days', '7')
            context['dashboard'] = dashboard_data(self.request.user, int(days) if days in ('7','14','30') else 7)
            from apps.reports.forecast import get_order_forecast
            context['order_forecast'] = get_order_forecast()
        return context


class PasswordChangeView(auth_views.PasswordChangeView):
    http_method_names = ["get", "post", "head", "options"]
    form_class = PasswordChangeForm
    template_name = "accounts/password_change_form.html"
    success_url = reverse_lazy("accounts:password_change_done")

    def form_valid(self, form):
        try:
            user = change_own_password(
                actor=self.request.user,
                old_password=form.cleaned_data["old_password"],
                new_password=form.cleaned_data["new_password1"],
            )
        except ValidationError as error:
            add_service_errors(form, error)
            return self.form_invalid(form)
        update_session_auth_hash(self.request, user)
        messages.success(self.request, "Đổi mật khẩu thành công.")
        return HttpResponseRedirect(self.get_success_url())


class PasswordChangeDoneView(auth_views.PasswordChangeDoneView):
    template_name = "accounts/password_change_done.html"


@method_decorator(never_cache, name="dispatch")
class AccountListView(ManagerRequiredMixin, ListView):
    template_name = "accounts/account_list.html"
    paginate_by = 20

    def get_queryset(self):
        self.filter_form = AccountFilterForm(self.request.GET)
        if not self.filter_form.is_valid():
            return User.objects.none()
        filters = self.filter_form.cleaned_data
        return account_list(query=filters["q"], status=filters["status"], account_type=filters["account_type"], position=filters["position"])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        for account in context["page_obj"]:
            account.can_manage = can_manage_target(self.request.user, account)
        context["filter_form"] = self.filter_form
        context["query_string"] = filter_query_string(self.request.GET)
        return context


@method_decorator(never_cache, name="dispatch")
@method_decorator(sensitive_post_parameters("password1", "password2"), name="dispatch")
class AccountCreateView(ManagerRequiredMixin, FormView):
    template_name = "accounts/account_create.html"
    form_class = AccountCreateForm
    success_url = reverse_lazy("accounts:account_list")

    def get_initial(self):
        initial = super().get_initial()
        if self.request.GET.get("type") == "EMPLOYEE":
            initial["account_type"] = "EMPLOYEE"
        return initial

    def form_valid(self, form):
        position = form.cleaned_data["job_position"]
        try:
            employee = create_account_with_profile(
                actor=self.request.user,
                account_data={
                    "username": form.cleaned_data["username"],
                    "email": form.cleaned_data["email"],
                    "is_staff": position.code == "MANAGER",
                    "is_superuser": False,
                },
                profile_data={
                    name: form.cleaned_data[name]
                    for name in ("employee_code", "full_name", "phone", "address", "date_of_birth", "gender", "join_date", "employment_status", "resignation_date", "avatar", "note")
                },
                password=form.cleaned_data["password1"],
                position_code=position.code,
            )
        except ValidationError as error:
            add_service_errors(form, error)
            return self.form_invalid(form)
        messages.success(self.request, f"Đã tạo tài khoản và hồ sơ {employee.full_name}.")
        return HttpResponseRedirect(self.get_success_url())


class EmployeeTargetMixin:
    """Kiểm tra đối tượng cả lúc mở form lẫn lúc gửi thay đổi."""

    @cached_property
    def target_user(self):
        target = get_object_or_404(User, pk=self.kwargs["pk"])
        if not can_manage_target(self.request.user, target):
            raise PermissionDenied("Bạn không được quản lý tài khoản này.")
        return target

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["target_user"] = self.target_user
        return context


@method_decorator(never_cache, name="dispatch")
class AccountDetailView(ManagerRequiredMixin, DetailView):
    model = User
    template_name = "accounts/account_detail.html"
    context_object_name = "account"

    def get_object(self, queryset=None):
        target = get_object_or_404(User, pk=self.kwargs["pk"])
        if not can_view_account(self.request.user, target):
            raise PermissionDenied("Bạn không được xem tài khoản này.")
        return target

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_edit_account"] = can_manage_target(self.request.user, self.object)
        return context


@method_decorator(never_cache, name="dispatch")
class AccountDeleteView(ManagerRequiredMixin, EmployeeTargetMixin, FormView):
    http_method_names = ["get", "post", "head", "options"]
    template_name = "accounts/account_delete.html"
    form_class = forms.Form
    success_url = reverse_lazy("accounts:account_list")

    def form_valid(self, form):
        try:
            username = delete_account(actor=self.request.user, target_id=self.target_user.pk)
        except User.DoesNotExist as error:
            raise Http404("Tài khoản không còn tồn tại.") from error
        except ValidationError as error:
            add_service_errors(form, error)
            return self.form_invalid(form)
        messages.success(self.request, f"Đã xóa tài khoản {username} và hồ sơ liên kết nếu có.")
        return super().form_valid(form)


@method_decorator(never_cache, name="dispatch")
class AccountUpdateView(ManagerRequiredMixin, EmployeeTargetMixin, UpdateView):
    template_name = "accounts/account_form.html"
    form_class = AccountUpdateForm
    success_url = reverse_lazy("accounts:account_list")

    def get_object(self, queryset=None):
        return self.target_user

    def form_valid(self, form):
        try:
            account = update_employee_account(
                actor=self.request.user,
                target_id=self.target_user.pk,
                data={name: form.cleaned_data[name] for name in ("username", "email", "first_name", "last_name", "is_active")},
            )
        except User.DoesNotExist as error:
            raise Http404("Tài khoản không còn tồn tại.") from error
        except ValidationError as error:
            add_service_errors(form, error)
            return self.form_invalid(form)
        self.object = account
        messages.success(self.request, f"Đã cập nhật tài khoản {account.username}.")
        return HttpResponseRedirect(self.get_success_url())


@method_decorator(never_cache, name="dispatch")
class AccountStatusView(ManagerRequiredMixin, EmployeeTargetMixin, FormView):
    http_method_names = ["get", "post", "head", "options"]
    template_name = "accounts/account_confirm_status.html"
    form_class = forms.Form
    success_url = reverse_lazy("accounts:account_list")
    activate = False

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["action"] = "unlock" if self.activate else "lock"
        return context

    def form_valid(self, form):
        try:
            target = set_account_active(
                actor=self.request.user,
                target_id=self.target_user.pk,
                is_active=self.activate,
            )
        except User.DoesNotExist as error:
            raise Http404("Tài khoản không còn tồn tại.") from error
        except ValidationError as error:
            add_service_errors(form, error)
            return self.form_invalid(form)
        verb = "mở khóa" if self.activate else "khóa"
        messages.success(self.request, f"Đã {verb} tài khoản {target.username}.")
        return super().form_valid(form)


@method_decorator(never_cache, name="dispatch")
@method_decorator(sensitive_post_parameters("new_password1", "new_password2"), name="dispatch")
class EmployeePasswordResetView(ManagerRequiredMixin, EmployeeTargetMixin, FormView):
    http_method_names = ["get", "post", "head", "options"]
    template_name = "accounts/account_password_reset.html"
    form_class = EmployeePasswordResetForm
    success_url = reverse_lazy("accounts:account_list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.target_user
        return kwargs

    def form_valid(self, form):
        try:
            target = reset_employee_password(
                actor=self.request.user,
                target_id=self.target_user.pk,
                password=form.cleaned_data["new_password1"],
            )
        except User.DoesNotExist as error:
            raise Http404("Tài khoản không còn tồn tại.") from error
        except ValidationError as error:
            add_service_errors(form, error)
            return self.form_invalid(form)
        messages.success(self.request, f"Đã đặt lại mật khẩu cho {target.username}.")
        return super().form_valid(form)

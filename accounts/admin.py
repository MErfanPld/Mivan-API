"""Only native superusers may administer credentials through Django admin."""
from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AdminPasswordChangeForm, BaseUserCreationForm, UserChangeForm
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.db.models import F
from django.utils import timezone

from .models import Account, Role, GRANTS, validate_grants
from .services import SecurityConflict, security_transaction
from .throttling import LoginThrottle


class RateLimitedAdminLoginForm(AdminAuthenticationForm):
    def clean(self):
        if self.request is not None and not LoginThrottle().allow_credentials(
            self.request, self.cleaned_data.get("username")
        ):
            raise forms.ValidationError("Too many sign-in attempts. Try again shortly.")
        return super().clean()


admin.site.login_form = RateLimitedAdminLoginForm


class NativeSuperuserOnly:
    def _allowed(self, request):
        return request.user.is_active and request.user.is_staff and request.user.is_superuser

    def has_module_permission(self, request):
        return self._allowed(request)

    def has_view_permission(self, request, obj=None):
        return self._allowed(request)

    def has_add_permission(self, request):
        return self._allowed(request)

    def has_change_permission(self, request, obj=None):
        return self._allowed(request)

    def has_delete_permission(self, request, obj=None):
        return self._allowed(request)

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions

    def _safe_admin_mutation(self, request, method, *args, **kwargs):
        if request.method != "POST":
            return method(request, *args, **kwargs)
        try:
            with security_transaction():
                return method(request, *args, **kwargs)
        except SecurityConflict as exc:
            return HttpResponse(str(exc), content_type="text/plain", status=409)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        return self._safe_admin_mutation(request, super().changeform_view, object_id, form_url, extra_context)

    def delete_view(self, request, object_id, extra_context=None):
        return self._safe_admin_mutation(request, super().delete_view, object_id, extra_context)


class AccountAddForm(BaseUserCreationForm):
    class Meta:
        model = Account
        fields = ("email", "name_en", "name_ar", "name_fr", "name_ru", "roles", "is_active")

    def clean_roles(self):
        roles = self.cleaned_data["roles"]
        if not roles:
            raise forms.ValidationError("Assign at least one role.")
        return roles


class AccountChangeForm(UserChangeForm):
    class Meta:
        model = Account
        fields = ("email", "name_en", "name_ar", "name_fr", "name_ru", "roles", "is_active", "password")

    def clean_roles(self):
        roles = self.cleaned_data["roles"]
        if not roles and not self.instance.is_superuser:
            raise forms.ValidationError("Assign at least one role.")
        return roles


class SafePasswordChangeForm(AdminPasswordChangeForm):
    def clean(self):
        data = super().clean()
        if not self.cleaned_data.get("set_usable_password", True):
            raise forms.ValidationError("Use guarded account deactivation rather than disabling password authentication.")
        return data


@admin.register(Account)
class AccountAdmin(NativeSuperuserOnly, UserAdmin):
    form = AccountChangeForm
    add_form = AccountAddForm
    change_password_form = SafePasswordChangeForm
    ordering = ("email",)
    list_display = ("email", "name_en", "is_active", "is_superuser", "last_login")
    search_fields = ("email","name_en","name_ar","name_fr","name_ru")
    list_filter = ("is_active", "is_superuser", "roles")
    filter_horizontal = ("roles",)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Account", {"fields": ("name_en", "name_ar", "name_fr", "name_ru", "roles", "is_active")}),
        ("Native administration", {"fields": ("is_staff", "is_superuser", "last_login", "updated_at")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "password1", "password2", "name_en", "name_ar", "name_fr", "name_ru", "roles", "is_active")}),
    )
    readonly_fields = ("is_staff", "is_superuser", "last_login", "updated_at")

    def get_readonly_fields(self, request, obj=None):
        fields = tuple(super().get_readonly_fields(request, obj))
        if obj and obj.pk == request.user.pk:
            return fields + ("email", "roles", "is_active")
        return fields

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and (obj is None or obj.pk != request.user.pk)

    def delete_model(self, request, obj):
        if obj.pk == request.user.pk:
            raise PermissionDenied
        return super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        raise PermissionDenied

    def save_model(self, request, obj, form, change):
        if change:
            obj.version += 1
        return super().save_model(request, obj, form, change)

    def user_change_password(self, request, id, form_url=""):
        return self._safe_admin_mutation(request, super().user_change_password, id, form_url)


class RoleAdminForm(forms.ModelForm):
    permissions = forms.MultipleChoiceField(
        choices=[(grant, grant) for grant in GRANTS],
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    class Meta:
        model = Role
        fields = ("name", "name_ar", "name_fr", "name_ru", "permissions")

    def clean_permissions(self):
        value = self.cleaned_data["permissions"]
        validate_grants(value)
        return value


@admin.register(Role)
class RoleAdmin(NativeSuperuserOnly, admin.ModelAdmin):
    form = RoleAdminForm
    list_display = ("name", "name_ar", "is_builtin", "updated_at")
    search_fields = ("name","name_ar","name_fr","name_ru")
    fields = ("name", "name_ar", "name_fr", "name_ru", "permissions", "is_builtin", "updated_at")
    readonly_fields = ("is_builtin", "updated_at")

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and not (obj and obj.is_builtin)

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and not (obj and (obj.is_builtin or obj.accounts.exists()))

    def delete_queryset(self, request, queryset):
        raise PermissionDenied

    def delete_model(self, request, obj):
        if obj.is_builtin or obj.accounts.exists():
            raise PermissionDenied
        return super().delete_model(request, obj)

    def save_model(self, request, obj, form, change):
        if change:
            if obj.is_builtin:
                raise PermissionDenied
            obj.version += 1
        super().save_model(request, obj, form, change)
        if change and "permissions" in form.changed_data:
            obj.accounts.update(version=F("version") + 1, updated_at=timezone.now())

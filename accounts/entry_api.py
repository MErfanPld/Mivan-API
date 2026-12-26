"""Private Users/Roles projections over real accounts, never editorial entries."""
import uuid

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import IntegrityError
from django.db.models import F, Q
from django.utils import timezone
from django.db.models.deletion import ProtectedError
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from .models import Account, Role, GRANTS, normalize_email, validate_grants
from .permissions import granted_permissions, has_grant
from .services import SecurityConflict, security_transaction

MODULES = {"Users", "Roles"}


class Conflict(APIException):
    status_code = 409
    default_detail = "Conflict with current account data."


def invalid(field, message):
    raise ValidationError({"detail": "Invalid fields.", "fields": {field: [message]}})


def require_manager(user):
    if not has_grant(user, "accounts.manage"):
        raise PermissionDenied("Account administration permission is required.")


def _uuid(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def account_entry_exists(pk):
    pk = _uuid(pk)
    return bool(pk and (Account.objects.filter(pk=pk).exists() or Role.objects.filter(pk=pk).exists()))


def _lookup(pk):
    pk = _uuid(pk)
    if pk:
        account = Account.objects.prefetch_related("roles").filter(pk=pk).first()
        if account:
            return account, "Users"
        role = Role.objects.filter(pk=pk).first()
        if role:
            return role, "Roles"
    raise NotFound()


def projection(obj, module):
    if module == "Users":
        roles = list(obj.roles.all())
        fields = {
            "email": obj.email,
            "roles": [str(role.pk) for role in roles],
            "active": obj.is_active,
        }
        en, ar = obj.name_en or obj.email, obj.name_ar or obj.email
    else:
        fields = {
            "name": obj.name,
            "permissions": [grant for grant in GRANTS if grant in obj.permissions],
        }
        en, ar = obj.name, obj.name_ar
    return {
        "id": str(obj.pk),
        "module": module,
        "en": en,
        "ar": ar,
        "fr": obj.name_fr,
        "ru": obj.name_ru,
        "fields": fields,
        "asset": "",
        # Generic Entry response has a status field. Accounts and roles are
        # operational records, not publishable content; this value is fixed.
        "status": "published",
        "version": obj.version,
        "updatedAt": obj.updated_at.isoformat(),
    }


def _positive_number(params, key, default, maximum=None):
    raw = params.get(key, str(default))
    try:
        value = int(raw)
    except (TypeError, ValueError):
        invalid(key, "Enter a positive integer.")
    if value < 1 or (maximum and value > maximum):
        invalid(key, f"Must be between 1 and {maximum}." if maximum else "Must be at least 1.")
    return value


def list_entries(request):
    require_manager(request.user)
    params = request.query_params
    module = params.get("module")
    if module not in MODULES:
        invalid("module", "Choose Users or Roles.")
    page = _positive_number(params, "page", 1)
    size = _positive_number(params, "page_size", 8, 100)
    status = params.get("status")
    if status is not None and status not in {"draft", "published"}:
        invalid("status", "Choose draft or published.")
    ordering = params.get("ordering", "-updatedAt")
    if ordering not in {"en","-en","ar","-ar","fr","-fr","ru","-ru","-updatedAt"}:
        invalid("ordering","Choose a locale, its descending order or -updatedAt.")
    if status == "draft":
        return Response({"count": 0, "results": []})
    search = params.get("search", "").strip()
    if len(search) > 254:
        invalid("search", "Search is limited to 254 characters.")
    if module == "Users":
        qs = Account.objects.prefetch_related("roles")
        if search:
            qs = qs.filter(Q(name_en__icontains=search) | Q(name_ar__icontains=search) | Q(name_fr__icontains=search) | Q(name_ru__icontains=search) | Q(email__icontains=search))
        from django.db.models.functions import Coalesce, NullIf
        from django.db.models import CharField, Value
        qs = qs.annotate(display_en=Coalesce(NullIf("name_en", Value("")), "email", output_field=CharField()))
        order_field = "display_en"
    else:
        qs = Role.objects.all()
        if search:
            qs = qs.filter(Q(name__icontains=search) | Q(name_ar__icontains=search) | Q(name_fr__icontains=search) | Q(name_ru__icontains=search))
        order_field = "name"
    if ordering=="-updatedAt":
        ordering_field="-updated_at"
    else:
        lang=ordering.lstrip("-")
        ordering_field=("-" if ordering.startswith("-") else "")+(order_field if lang=="en" else "name_"+lang)
    count = qs.count()
    if (page - 1) * size >= count:
        rows = []
    else:
        rows = qs.order_by(ordering_field, "pk")[(page - 1) * size:page * size]
    return Response({"count": count, "results": [projection(obj, module) for obj in rows]})


def _trim(value, field, max_length, *, blank=False):
    if (not isinstance(value,str) or (not blank and not value.strip()) or len(value.strip())>max_length
        or any(ord(char)<32 or ord(char)==127 for char in value)):
        invalid(field,f"Enter valid {'optional' if blank else 'nonempty'} text (maximum {max_length} characters).")
    return value.strip()


def _parse(request, module, obj=None):
    data = request.data
    if not isinstance(data, dict):
        invalid("body", "Expected an object.")
    if "status" in data:
        invalid("status", "Accounts and roles do not use publishing status.")
    if "id" in data:
        if obj is None or _uuid(data["id"]) != obj.pk:
            invalid("id", "The identifier cannot change.")
    if "module" in data and data["module"] != module:
        invalid("module", "The module cannot change.")
    allowed = {"module", "id", "en", "ar", "fr", "ru", "asset", "fields", "version"}
    if set(data) - allowed:
        invalid("body", "Unsupported account administration properties.")
    if obj is None:
        for field in ("en", "ar", "fields", "asset"):
            if field not in data:
                invalid(field, "This field is required.")
        if "version" in data:
            invalid("version", "The server sets the initial version.")
    elif "version" in data:
        if type(data["version"]) is not int:
            invalid("version", "Enter an integer.")
        if obj.version != data["version"]:
            raise Conflict("The record has changed; reload it before saving.")
    if data.get("asset", "") != "":
        invalid("asset", "Accounts and roles may not have editorial assets.")
    fields = data.get("fields", {})
    if not isinstance(fields, dict):
        invalid("fields", "Expected an object.")
    return data, fields


def _get_email(value):
    value = _trim(value, "fields.email", 254)
    try:
        validate_email(value)
    except DjangoValidationError:
        invalid("fields.email", "Enter a valid email address.")
    email = normalize_email(value)
    if len(email) > 254:
        invalid("fields.email", "Email address is too long.")
    return email


def _roles(fields, current=None, creating=False):
    if "roles" in fields and "role" in fields:
        invalid("fields.roles", "Supply roles, not both roles and role.")
    if "roles" in fields:
        raw = fields["roles"]
        if not isinstance(raw, list) or not raw or len(raw) > 30:
            invalid("fields.roles", "Supply one or more role IDs.")
        identifiers = [_uuid(value) for value in raw]
        if None in identifiers or len(set(identifiers)) != len(identifiers):
            invalid("fields.roles", "Supply unique, valid role IDs.")
        roles = list(Role.objects.filter(pk__in=identifiers))
        if len(roles) != len(identifiers):
            invalid("fields.roles", "One or more role IDs are unknown.")
        return roles
    if "role" in fields:  # compatibility with the first Studio role selector.
        raw = fields["role"]
        if not isinstance(raw, str) or not raw.strip() or len(raw) > 100:
            invalid("fields.role", "Supply a role name or ID.")
        identifier = _uuid(raw)
        role = Role.objects.filter(pk=identifier).first() if identifier else Role.objects.filter(name=raw.strip()).first()
        if role is None:
            invalid("fields.role", "Unknown role.")
        return [role]
    if creating:
        invalid("fields.roles", "At least one role is required.")
    return list(current.roles.all())


def _role_permission_union(roles):
    return {grant for role in roles for grant in role.permissions if grant in GRANTS}


def _target_account_permission(actor, target):
    if not actor.is_superuser and (target.is_superuser or target.is_staff):
        raise PermissionDenied("Only the native superuser may change a staff or superuser account.")
    target_grants = set(GRANTS) if target.is_superuser else _role_permission_union(list(target.roles.all()))
    if not target_grants.issubset(granted_permissions(actor)):
        raise PermissionDenied("You cannot change an account with permissions you do not hold.")


def _save_user(actor, data, fields, obj=None):
    creating = obj is None
    if set(fields) - {"email", "roles", "role", "active"}:
        invalid("fields", "Only email, role IDs and active status are supported. Provision passwords using Django administration.")
    if creating and "email" not in fields:
        invalid("fields.email", "Email is required.")
    email = _get_email(fields["email"]) if "email" in fields else obj.email
    roles = _roles(fields, obj, creating)
    actor_grants = granted_permissions(actor)
    if not _role_permission_union(roles).issubset(actor_grants):
        raise PermissionDenied("You cannot assign permission codenames you do not hold.")
    active = fields.get("active", True if creating else obj.is_active)
    if type(active) is not bool:
        invalid("fields.active", "Enter a boolean.")
    if obj is not None:
        _target_account_permission(actor, obj)
        if obj.pk == actor.pk and (
            email != obj.email or active != obj.is_active or
            {role.pk for role in roles} != set(obj.roles.values_list("pk", flat=True))
        ):
            raise PermissionDenied("You cannot change your own email, status, or role grants.")
    name_en = _trim(data["en"], "en", 160) if "en" in data else obj.name_en
    name_ar = _trim(data["ar"], "ar", 160) if "ar" in data else obj.name_ar
    name_fr = _trim(data["fr"],"fr",160,blank=True) if "fr" in data else "" if creating else obj.name_fr
    name_ru = _trim(data["ru"],"ru",160,blank=True) if "ru" in data else "" if creating else obj.name_ru
    if creating:
        obj = Account(email=email, name_en=name_en, name_ar=name_ar, name_fr=name_fr,name_ru=name_ru,is_active=active)
        obj.set_unusable_password()
        obj.full_clean(exclude=["roles", "groups", "user_permissions"])
        obj.save()
    else:
        obj.email, obj.name_en, obj.name_ar, obj.name_fr, obj.name_ru, obj.is_active = email, name_en, name_ar, name_fr, name_ru, active
        obj.version += 1
        obj.full_clean(exclude=["roles", "groups", "user_permissions"])
        obj.save()
    obj.roles.set(roles)
    return projection(obj, "Users")


def _save_role(actor, data, fields, obj=None):
    creating = obj is None
    if set(fields) - {"name", "permissions"}:
        invalid("fields", "Roles require a name and explicit permission codenames.")
    if creating and "permissions" not in fields:
        invalid("fields.permissions", "Supply a list of permission codenames.")
    if obj is not None and obj.is_builtin:
        raise Conflict("Built-in Admin, Editor, and Viewer role definitions are fixed.")
    en = _trim(data["en"], "en", 100) if "en" in data else obj.name
    ar = _trim(data["ar"], "ar", 100) if "ar" in data else obj.name_ar
    fr = _trim(data["fr"],"fr",100,blank=True) if "fr" in data else "" if creating else obj.name_fr
    ru = _trim(data["ru"],"ru",100,blank=True) if "ru" in data else "" if creating else obj.name_ru
    name = _trim(fields["name"], "fields.name", 100) if "name" in fields else en
    if "en" in data and name != en:
        invalid("fields.name", "The name must match the English display label.")
    permissions = fields.get("permissions", [] if creating else obj.permissions)
    try:
        validate_grants(permissions)
    except DjangoValidationError as exc:
        invalid("fields.permissions", "; ".join(exc.messages))
    actor_grants = granted_permissions(actor)
    if not set(permissions).issubset(actor_grants) or (obj and not set(obj.permissions).issubset(actor_grants)):
        raise PermissionDenied("You cannot change permission codenames you do not hold.")
    if obj is not None and actor.roles.filter(pk=obj.pk).exists() and set(permissions) != set(obj.permissions):
        raise PermissionDenied("You cannot change the permissions of your own role.")
    changed_grants = False
    if creating:
        obj = Role(name=name, name_ar=ar,name_fr=fr,name_ru=ru,permissions=permissions)
    else:
        changed_grants = set(permissions) != set(obj.permissions)
        obj.name,obj.name_ar,obj.name_fr,obj.name_ru,obj.permissions = name,ar,fr,ru,permissions
        obj.version += 1
    obj.full_clean()
    obj.save()
    if changed_grants:
        obj.accounts.update(version=F("version") + 1, updated_at=timezone.now())
    return projection(obj, "Roles")


def _write_error(exc):
    if isinstance(exc, SecurityConflict):
        raise Conflict(str(exc))
    if isinstance(exc, (IntegrityError, ProtectedError)):
        raise Conflict("Conflict with an existing or referenced record.")
    if isinstance(exc, DjangoValidationError):
        fields = exc.message_dict if hasattr(exc, "message_dict") else {"body": exc.messages}
        raise ValidationError({"detail": "Invalid fields.", "fields": fields})
    raise exc


def create_entry(request):
    require_manager(request.user)
    if (not isinstance(request.data, dict) or not isinstance(request.data.get("module"), str)
            or request.data["module"] not in MODULES):
        invalid("module", "Choose Users or Roles.")
    module = request.data["module"]
    try:
        with security_transaction():
            actor = Account.objects.get(pk=request.user.pk)
            require_manager(actor)
            data, fields = _parse(request, module)
            result = _save_user(actor, data, fields) if module == "Users" else _save_role(actor, data, fields)
        return Response(result, status=201)
    except (SecurityConflict, IntegrityError, ProtectedError, DjangoValidationError) as exc:
        _write_error(exc)


def detail_entry(request, pk):
    require_manager(request.user)
    if request.method == "GET":
        obj, module = _lookup(pk)
        return Response(projection(obj, module))
    try:
        with security_transaction():
            actor = Account.objects.get(pk=request.user.pk)
            require_manager(actor)
            obj, module = _lookup(pk)
            if request.method == "PATCH":
                data, fields = _parse(request, module, obj)
                result = _save_user(actor, data, fields, obj) if module == "Users" else _save_role(actor, data, fields, obj)
                return Response(result)
            if request.method == "DELETE":
                if module == "Users":
                    _target_account_permission(actor, obj)
                    if obj.pk == actor.pk:
                        raise PermissionDenied("You cannot delete your own account.")
                else:
                    if obj.is_builtin:
                        raise Conflict("Built-in roles cannot be deleted.")
                    if not set(obj.permissions).issubset(granted_permissions(actor)):
                        raise PermissionDenied("You cannot delete a role with permissions you do not hold.")
                    if obj.accounts.exists():
                        raise Conflict("This role is assigned to an account; reassign its users first.")
                obj.delete()
                return Response(status=204)
            invalid("method", "Unsupported account operation.")
    except (SecurityConflict, IntegrityError, ProtectedError, DjangoValidationError) as exc:
        _write_error(exc)

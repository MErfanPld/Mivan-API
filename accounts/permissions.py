from .models import GRANTS

ROLE_SUPER_ADMIN = "Super Admin"
ROLE_SITE_MANAGER = "Site Manager"
ROLE_EMPLOYEE = "Employee"
ROLE_ORDER = (ROLE_SUPER_ADMIN, ROLE_SITE_MANAGER, ROLE_EMPLOYEE)
EDITORIAL_ACTIONS = ("read", "create", "update", "delete", "publish")
CRUD_ACTIONS = ("read", "create", "update", "delete")
PRODUCT_MODULES = (
    "Products", "Categories", "Flavors", "Packaging", "Specifications",
    "CatalogGroups", "CatalogSubgroups", "CatalogBrands", "CatalogProducts",
    "CatalogSKUs", "CatalogFields", "CatalogDocuments",
)
LEGACY_ROLE_NAMES = {"Admin": ROLE_SUPER_ADMIN, "Editor": ROLE_SITE_MANAGER, "Viewer": ROLE_EMPLOYEE}


def effective_role(user):
    if user is None or not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return None
    if getattr(user, "is_superuser", False):
        return ROLE_SUPER_ADMIN
    names = {LEGACY_ROLE_NAMES.get(name, name) for name in user.roles.filter(is_builtin=True).values_list("name", flat=True)}
    return next((name for name in ROLE_ORDER if name in names), None)


def module_permissions(user):
    """Server-authoritative fixed role policy. Legacy custom roles remain
    stored but do not confer access until explicitly assigned a built-in role.
    Existing multi-role records use the most privileged *built-in* role."""
    role = effective_role(user)
    if role is None:
        return {}
    if role == ROLE_SUPER_ADMIN:
        from content.models import PUBLIC_MODULES
        result = {module: EDITORIAL_ACTIONS for module in PUBLIC_MODULES}
        result.update(Users=CRUD_ACTIONS, Roles=("read",), Inquiries=CRUD_ACTIONS, Analytics=("read",), RestrictedCatalog=("read",))
        return result
    result = {module: EDITORIAL_ACTIONS for module in ("Articles", *PRODUCT_MODULES)}
    result["Inquiries"] = CRUD_ACTIONS
    if role == ROLE_SITE_MANAGER:
        result.update(Users=CRUD_ACTIONS, Roles=("read",), Media=EDITORIAL_ACTIONS, Settings=EDITORIAL_ACTIONS)
    return result


def can_access(user, module, action="read"):
    return action in module_permissions(user).get(module, ())


def granted_permissions(user):
    """Compatibility capability labels; module_permissions is authoritative."""
    role = effective_role(user)
    if role == ROLE_SUPER_ADMIN:
        return set(GRANTS)
    if role in (ROLE_SITE_MANAGER, ROLE_EMPLOYEE):
        grants = {"content.read", "content.write", "content.publish", "inquiries.manage"}
        if role == ROLE_SITE_MANAGER:
            grants.update({"accounts.manage", "media.upload"})
        return grants
    return set()


def has_grant(user, grant):
    return grant in granted_permissions(user)

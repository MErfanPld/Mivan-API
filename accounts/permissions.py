from .models import GRANTS


def granted_permissions(user):
    """Effective Studio grants; client data, Django groups and role names
    cannot confer privileges. Only persisted role grants or superuser status do.
    """
    if user is None or not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return set()
    if getattr(user, "is_superuser", False):
        return set(GRANTS)
    result = set()
    for grants in user.roles.values_list("permissions", flat=True):
        if isinstance(grants, list):
            result.update(grant for grant in grants if isinstance(grant, str) and grant in GRANTS)
    return result


def has_grant(user, grant):
    return grant in granted_permissions(user)

from contextlib import contextmanager

from django.db import transaction
from .models import Account, GRANTS, SecurityState
from .permissions import granted_permissions


class SecurityConflict(Exception):
    pass


def has_active_administrator():
    # An admin profile without a valid local password is not a functioning
    # administrator. Full grants are required so a limited delegated custom
    # role cannot be the only remaining administrator.
    for account in Account.objects.filter(is_active=True).prefetch_related("roles"):
        if account.has_usable_password() and set(GRANTS).issubset(granted_permissions(account)):
            return True
    return False


@contextmanager
def security_transaction():
    with transaction.atomic():
        SecurityState.objects.get_or_create(pk=1)
        SecurityState.objects.select_for_update().get(pk=1)
        previously_had_admin = has_active_administrator()
        yield
        if previously_had_admin and not has_active_administrator():
            raise SecurityConflict("At least one active administrator with a usable password must remain.")

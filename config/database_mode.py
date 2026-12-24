"""Ensure an explicitly isolated synthetic QA database never serves production."""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connection


def assert_database_mode(*, before_migrate=False):
    if not (settings.PRODUCTION or getattr(settings,"QA_MODE",False)):
        return
    from content.models import QAEnvironment, Entry, PublishedEntry
    from accounts.models import Account
    from inquiries.models import Inquiry, InquiryNotice
    from mediafiles.models import SecureMedia

    qa = getattr(settings,"QA_MODE",False)
    tables = set(connection.introspection.table_names())
    marker_exists = QAEnvironment._meta.db_table in tables
    marked = marker_exists and QAEnvironment.objects.filter(pk=1).exists()
    if settings.PRODUCTION:
        if marked:
            raise ImproperlyConfigured("QA database may not serve production.")
        if not marker_exists and not before_migrate:
            raise ImproperlyConfigured("Run database migrations before starting production.")
        return
    if marked:
        return
    if not before_migrate:
        raise ImproperlyConfigured("Initialize the dedicated QA database before serving.")
    # Allow a pristine migrated schema if a first startup was interrupted;
    # reject any nonempty unmarked application database before doing writes.
    for model in (Account,Entry,PublishedEntry,Inquiry,InquiryNotice,SecureMedia):
        if model._meta.db_table in tables and model.objects.exists():
            raise ImproperlyConfigured("Refusing to initialize an unmarked database containing existing application data.")

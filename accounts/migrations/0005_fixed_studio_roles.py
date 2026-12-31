"""Rename built-in roles in place, preserve all existing role links and users."""
from django.db import migrations
from django.db.models import F
from django.utils import timezone

DEFINITIONS = [
    ("Admin", "Super Admin", "المدير العام", "Super administrateur", "Суперадминистратор",
     ["content.read", "content.write", "content.publish", "accounts.manage", "inquiries.manage", "media.upload", "catalog.restricted"]),
    ("Editor", "Site Manager", "مدير الموقع", "Gestionnaire du site", "Менеджер сайта",
     ["content.read", "content.write", "content.publish", "accounts.manage", "inquiries.manage", "media.upload"]),
    ("Viewer", "Employee", "موظف", "Employé", "Сотрудник",
     ["content.read", "content.write", "content.publish", "inquiries.manage"]),
]

def forwards(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    Account = apps.get_model("accounts", "Account")
    alias = schema_editor.connection.alias
    roles = Role.objects.using(alias)
    for old, new, ar, fr, ru, permissions in DEFINITIONS:
        role = roles.filter(is_builtin=True, name=old).first()
        collision = roles.filter(name__iexact=new).first()
        if not role and collision and collision.is_builtin:
            role = collision
        if collision and collision != role:
            # Keep the preexisting custom role and every linked account.
            collision.name = f"Legacy {new} {collision.pk}"
            collision.save(using=alias, update_fields=["name"])
        if role is None:
            role = Role(is_builtin=True, name=new)
        role.name, role.name_ar, role.name_fr, role.name_ru = new, ar, fr, ru
        role.permissions = permissions
        role.version += 1
        role.save(using=alias)
    # The permission model changed for every account; revoke prior sessions.
    Account.objects.using(alias).update(version=F("version") + 1, updated_at=timezone.now())

class Migration(migrations.Migration):
    dependencies = [("accounts", "0004_catalog_restricted_grant")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]

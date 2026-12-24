from django.db import migrations

ROLE_GRANTS = {
    "Admin": ("مدير", [
        "content.read", "content.write", "content.publish", "accounts.manage",
        "inquiries.manage", "media.upload",
    ]),
    "Editor": ("محرر", ["content.read", "content.write", "media.upload"]),
    "Viewer": ("قارئ", ["content.read"]),
}


def seed_roles(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    SecurityState = apps.get_model("accounts", "SecurityState")
    alias = schema_editor.connection.alias
    for name, (ar, grants) in ROLE_GRANTS.items():
        Role.objects.using(alias).update_or_create(
            name=name, defaults={"name_ar": ar, "permissions": grants, "is_builtin": True}
        )
    SecurityState.objects.using(alias).get_or_create(pk=1)


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_initial")]
    operations = [migrations.RunPython(seed_roles, migrations.RunPython.noop)]

from django.db import migrations

def forwards(apps,schema_editor):
    Role=apps.get_model("accounts","Role")
    for role in Role.objects.filter(is_builtin=True,name="Admin"):
        if "catalog.restricted" not in role.permissions:
            role.permissions=[*role.permissions,"catalog.restricted"]
            role.save(update_fields=["permissions"])
def backwards(apps,schema_editor):
    Role=apps.get_model("accounts","Role")
    for role in Role.objects.all():
        if "catalog.restricted" in role.permissions:
            role.permissions=[p for p in role.permissions if p!="catalog.restricted"]
            role.save(update_fields=["permissions"])
class Migration(migrations.Migration):
    dependencies=[("accounts","0003_account_name_fr_account_name_ru_role_name_fr_and_more")]
    operations=[migrations.RunPython(forwards,backwards)]

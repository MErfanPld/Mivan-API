from django.db import migrations

def seed_generation(apps,schema_editor):
    apps.get_model("content","ContentGeneration").objects.get_or_create(pk=1,defaults={"version":1})

class Migration(migrations.Migration):
    dependencies=[("content","0001_initial")]
    operations=[migrations.RunPython(seed_generation,migrations.RunPython.noop)]

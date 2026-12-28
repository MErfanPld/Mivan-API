from django.db import migrations,models

class Migration(migrations.Migration):
    dependencies=[("content","0004_catalog_modules")]
    operations=[migrations.AlterField(model_name="entry",name="status",field=models.CharField(choices=[("draft","draft"),("published","published"),("archived","archived")],default="draft",max_length=10))]

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("inquiries", "0002_remove_inquiry_inquiry_valid_language_and_more")]
    operations = [migrations.AddField(
        model_name="inquiry", name="trade_details",
        field=models.JSONField(default=dict, blank=True),
    )]

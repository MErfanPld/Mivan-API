from zoneinfo import ZoneInfo

from django.db import migrations, models
from django.utils import timezone


def start_tracking(apps, schema_editor):
    day = timezone.now().astimezone(ZoneInfo("Asia/Muscat")).date()
    apps.get_model("content", "DailyPageViews").objects.using(schema_editor.connection.alias).get_or_create(day=day)


class Migration(migrations.Migration):
    dependencies = [("content", "0005_archived_samples")]
    operations = [
        migrations.CreateModel(
            name="DailyPageViews",
            fields=[
                ("day", models.DateField(primary_key=True, serialize=False)),
                ("views", models.PositiveBigIntegerField(default=0)),
            ],
            options={"ordering": ["day"]},
        ),
        migrations.RunPython(start_tracking, migrations.RunPython.noop),
    ]

from django.core.management.base import BaseCommand
from django.utils import timezone
from rest_framework.exceptions import APIException
from editorial.models import ArticleEditorial
from editorial.services import publish_due,audit

class Command(BaseCommand):
    help="Publish only due and still-authorized editorial article revisions."
    def handle(self,*args,**options):
        ids=list(ArticleEditorial.objects.filter(scheduled_at__lte=timezone.now()).values_list("pk",flat=True)[:100])
        count=0
        for pk in ids:
            try: count+=int(publish_due(pk))
            except APIException:
                # A missing dependency or invalid approval cannot expose draft data; retry after correction.
                self.stderr.write(f"Blocked editorial article {pk}")
        self.stdout.write(f"Published {count} of {len(ids)} due news articles.")

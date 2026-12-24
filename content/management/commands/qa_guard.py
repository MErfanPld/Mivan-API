from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ImproperlyConfigured
from config.database_mode import assert_database_mode


class Command(BaseCommand):
    help = "Check that the dedicated QA database is empty or previously marked, before migration."
    def handle(self,*args,**options):
        if not settings.QA_MODE or settings.PRODUCTION:
            raise CommandError("This command is only for explicit synthetic QA mode.")
        try:
            assert_database_mode(before_migrate=True)
        except ImproperlyConfigured as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write("Dedicated QA database guard passed.")

from datetime import timedelta
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone
from inquiries.models import InquiryNotice


class Command(BaseCommand):
    help = "Deliver due inquiry receipt notifications from the transactional outbox."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)

    def handle(self, *args, **options):
        limit = options["limit"]
        if not 1 <= limit <= 1000:
            raise CommandError("--limit must be between 1 and 1000.")
        recipients = list(getattr(settings, "MIVAN_INQUIRY_RECIPIENTS", []))
        trade_recipients = list(getattr(settings, "MIVAN_TRADE_INQUIRY_RECIPIENTS", []))
        if not recipients and not trade_recipients:
            self.stdout.write("No notification recipients configured; queued notices remain pending.")
            return
        delivered = failed = 0
        for _ in range(limit):
            with transaction.atomic():
                records = InquiryNotice.objects.filter(
                    delivered_at__isnull=True, next_attempt_at__lte=timezone.now(),
                ).order_by("next_attempt_at", "pk")
                # Do not reroute a trade inquiry to a general inbox when sales
                # is unconfigured; retain pending notices for later configuration.
                if not recipients:
                    records = records.exclude(inquiry__trade_details={})
                if not trade_recipients:
                    records = records.filter(inquiry__trade_details={})
                if connection.features.has_select_for_update_skip_locked:
                    records = records.select_for_update(skip_locked=True)
                else:
                    records = records.select_for_update()
                notice = records.first()
                if not notice:
                    break
                notice.attempts += 1
                try:
                    # No name, email or message leaves the database in a notification.
                    count = send_mail(
                        "New MIVAN inquiry",
                        f"A new inquiry is available in the private inbox. Receipt: {notice.inquiry_id}",
                        settings.DEFAULT_FROM_EMAIL, trade_recipients if notice.inquiry.trade_details else recipients, fail_silently=False,
                    )
                    if count != 1:
                        raise RuntimeError("Not delivered.")
                except Exception:
                    notice.next_attempt_at = timezone.now() + timedelta(
                        minutes=min(24*60, 2 ** min(notice.attempts, 11)),
                    )
                    failed += 1
                else:
                    notice.delivered_at = timezone.now()
                    delivered += 1
                notice.save(update_fields=["attempts", "next_attempt_at", "delivered_at"])
        # Avoid logging exception contents, recipient addresses or inquiry details.
        self.stdout.write(f"Delivered: {delivered}; deferred: {failed}.")

"""Install the client's 29 December 2026 final navigation, without touching content.

Dry-run by default; use --apply once for the approved structure. Editorial
activation is independent: News remains hidden until approved content is live.
"""
from copy import deepcopy
from uuid import uuid5

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import APIException

from content.models import Entry
from content.services import create_entry, update_entry, publish_entry, _mutation_lock
from .apply_mivan_final_navigation import NS, MENUS, label, guard


class Command(BaseCommand):
    help = "Apply the client-approved main, About Us, Manufacturing and legal footer menus; dry-run by default."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        changed = 0
        try:
            with transaction.atomic():
                _mutation_lock()
                for name, location, links in MENUS:
                    ident = uuid5(NS, name)
                    row = Entry.objects.filter(pk=ident).first()
                    if row:
                        if row.module != "Menus":
                            raise CommandError("Conflicting stable menu ID; nothing committed.")
                        guard(row)
                        fields = {**deepcopy(row.fields), "location": location, "links": deepcopy(links)}
                        if fields == row.fields:
                            continue
                        row = update_entry(row.pk, {"version": row.version, "fields": fields})
                    else:
                        row = create_entry(
                            {"module": "Menus", **label(name, name, name, name),
                             "fields": {"location": location, "position": 1, "links": deepcopy(links)},
                             "asset": ""}, entry_id=ident,
                        )
                    publish_entry(row.pk, row.version)
                    changed += 1
                if not options["apply"]:
                    transaction.set_rollback(True)
        except APIException as exc:
            raise CommandError(f"Nothing committed: {exc.detail}") from exc
        self.stdout.write(f"{'APPLIED' if options['apply'] else 'DRY RUN (rolled back)'}: {changed} menus updated; "
                          "content, media, catalog and editorial settings unchanged.")

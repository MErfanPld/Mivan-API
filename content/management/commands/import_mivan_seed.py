"""Import the existing, bilingual frontend copy as drafts, never as live content."""

import json
from pathlib import Path
from uuid import UUID, uuid5

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import APIException, ValidationError as APIValidationError

from content.models import Entry
from content.services import create_entry, update_entry

# Fixed namespace: imported source keys keep stable IDs across environments/times.
SEED_NAMESPACE = UUID("44918771-1566-4f2d-8883-415c4b054f66")
DEFAULT_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "mivan-seed.json"
EDITORIAL_MODULES = frozenset({
    "Pages", "Categories", "Products", "Flavors", "Packaging", "Specifications",
    "Sections", "Articles", "Videos", "Menus", "Settings", "Factory", "Production",
    "SEO", "Banners", "Sliders",
})


def entry_id(key):
    return uuid5(SEED_NAMESPACE, key)


def read_fixture(path):
    try:
        # Keep accidental binary dumps and unreasonably large fixtures out of this importer.
        if path.stat().st_size > 5 * 1024 * 1024:
            raise CommandError("Fixture exceeds 5 MiB.")
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CommandError(f"Unable to read seed fixture: {exc}") from exc
    if not isinstance(document, dict) or document.get("format") != 1:
        raise CommandError("Unsupported seed fixture format.")
    if not isinstance(document.get("entries"), list):
        raise CommandError("Fixture entries must be an array.")
    seen = set()
    for item in document["entries"]:
        if not isinstance(item, dict):
            raise CommandError("Fixture entry must be an object.")
        if set(item) != {"key", "module", "en", "ar", "fields", "asset"}:
            raise CommandError("Unexpected seed entry fields; only content drafts are allowed.")
        module, key = item["module"], item["key"]
        if not isinstance(module, str) or module not in EDITORIAL_MODULES or not isinstance(key, str) or not key.startswith(module + ":"):
            raise CommandError("Invalid editorial seed module or key.")
        if len(key) > 400 or key in seen:
            raise CommandError("Duplicate or too-long source key.")
        seen.add(key)
        if not isinstance(item["fields"], dict) or not isinstance(item["asset"], str):
            raise CommandError(f"Invalid fields or asset in {key}.")
        if any(not isinstance(item[l], str) or not item[l].strip() for l in ("en", "ar")):
            raise CommandError(f"Missing bilingual labels in {key}.")
        if module == "Pages" and item["fields"].get("sections", []) != []:
            raise CommandError("Page section IDs are resolved by the importer.")
    return document["entries"]


class Command(BaseCommand):
    help = (
        "Import the existing frontend seed into stable UUID drafts. Repeated runs "
        "skip existing records and never overwrite editor changes or publish content."
    )

    def add_arguments(self, parser):
        parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
        parser.add_argument("--dry-run", action="store_true", help="Validate and roll back all writes.")

    def handle(self, *args, **options):
        entries = read_fixture(Path(options["fixture"]))
        created = 0
        skipped = 0
        item_key = ""
        # Pass one creates content records in dependency order. Pass two connects
        # new pages to ordered sections without altering records that already exist.
        new_pages = {}
        section_lists = {}
        try:
            with transaction.atomic():
                for item in entries:
                    item_key = item["key"]
                    ident = entry_id(item_key)
                    if item["module"] == "Sections":
                        path = item["fields"]["path"]
                        position = item["fields"]["position"]
                        section_lists.setdefault(path, []).append((position, str(ident)))
                    old = Entry.objects.filter(pk=ident).select_for_update().first()
                    if old is not None:
                        if old.module != item["module"]:
                            raise CommandError(f"Existing seed id has a different module: {item_key}.")
                        skipped += 1
                        continue
                    data = {field: item[field] for field in ("module", "en", "ar", "fields", "asset")}
                    obj = create_entry(data, actor=None, entry_id=ident)
                    if item["module"] == "Pages":
                        new_pages[item["fields"]["path"]] = obj
                    created += 1

                for path, obj in new_pages.items():
                    refs = [pk for _, pk in sorted(section_lists.get(path, []))]
                    if refs:
                        item_key = f"Pages:{path}:sections"
                        update_entry(obj.pk, {"fields": {"path": path, "sections": refs}}, actor=None)

                if options["dry_run"]:
                    transaction.set_rollback(True)
        except (DjangoValidationError, APIValidationError, APIException, IntegrityError, TypeError, KeyError) as exc:
            detail = getattr(exc, "detail", None) or getattr(exc, "messages", None) or str(exc)
            raise CommandError(f"Seed import aborted at {item_key}: {detail}") from exc

        if options["dry_run"]:
            self.stdout.write(self.style.SUCCESS(
                f"Dry-run OK: {created} would be created, {skipped} unchanged. No writes committed."
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"Imported {created} drafts; {skipped} existing entries unchanged. No content published."
            ))

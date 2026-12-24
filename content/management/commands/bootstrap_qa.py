"""Idempotent first boot for a dedicated, synthetic QA database."""
import os
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ImproperlyConfigured,ValidationError
from django.db import transaction, IntegrityError
from django.contrib.auth import get_user_model
from django.core.validators import validate_email
from accounts.models import normalize_email
from accounts.permissions import has_grant
from config.database_mode import assert_database_mode
from content.models import Entry, ContentGeneration, QAEnvironment
from content.services import publish_entry, update_entry
from content.qa_seed import QA_PAGE_PATHS, QA_PRODUCTS, QA_VIDEOS, QA_BLOCKED_SECTION_PATHS
from .import_mivan_seed import entry_id, read_fixture, DEFAULT_FIXTURE


def publish_approved_seed():
    fixture=read_fixture(DEFAULT_FIXTURE)
    all_pages={entry["fields"]["path"]:entry for entry in fixture if entry["module"]=="Pages"}
    if set(all_pages)!=QA_PAGE_PATHS:
        raise CommandError("The seed page set changed; review the explicit QA allowlist.")
    # Break structural cycles safely within one transaction: publish path shells
    # (all have noindex and no section content) first, then approved sections and
    # finally attach their stable IDs. Public callers never see interim shells.
    for path in sorted(QA_PAGE_PATHS):
        row=Entry.objects.get(pk=entry_id("Pages:"+path))
        row=update_entry(row.pk,{"fields":{"path":path,"sections":[],"indexable":False}})
        publish_entry(row.pk,row.version)
    keys=[
        "Categories:malt","Categories:sparkling",
        *("Products:"+slug for slug in sorted(QA_PRODUCTS)),
        *("Flavors:"+slug for slug in sorted(QA_PRODUCTS)),
        *("Packaging:"+slug for slug in sorted(QA_PRODUCTS)),
        *("Videos:"+slug for slug in sorted(QA_VIDEOS)),
        "Menus:header","Menus:footer","Settings:site",
    ]
    for key in keys:
        row=Entry.objects.get(pk=entry_id(key))
        publish_entry(row.pk,row.version)
    # Explicit section route + block inventory; trusted original text only. Never
    # publish legal copy, unapproved certificates, nutrition or factory facts.
    expected_slots={path:([1,2,3] if path=="" else [1,2] if path.startswith("drinks/") and path.count("/")==2 else [1])
                    for path in QA_PAGE_PATHS if path not in QA_BLOCKED_SECTION_PATHS and path not in {"sitemap","articles"}}
    for path,slots in sorted(expected_slots.items()):
        selected=[]
        for position in slots:
            row=Entry.objects.get(pk=entry_id(f"Sections:{path}:{position}"))
            publish_entry(row.pk,row.version)
            selected.append(str(row.pk))
        page=Entry.objects.get(pk=entry_id("Pages:"+path))
        page=update_entry(page.pk,{"fields":{"path":path,"sections":selected,"indexable":False}})
        publish_entry(page.pk,page.version)


class Command(BaseCommand):
    help="Initialize a new dedicated QA DB with an admin from secret env and optionally approved seed snapshots."
    def add_arguments(self,parser):
        parser.add_argument("--publish-seed",action="store_true",help="Explicitly publish the fixed test-only source facts on first boot.")
    @transaction.atomic
    def handle(self,*args,**options):
        if not settings.QA_MODE or settings.PRODUCTION:
            raise CommandError("QA bootstrap is forbidden outside QA.")
        try:
            assert_database_mode(before_migrate=True)
            ContentGeneration.objects.select_for_update().get(pk=1)
            # Guard again after the common mutation lock, covering concurrent first boot.
            assert_database_mode(before_migrate=True)
            if QAEnvironment.objects.filter(pk=1).exists():
                self.stdout.write("Existing QA database left unchanged.")
                return
            email=normalize_email(os.getenv("MIVAN_QA_ADMIN_EMAIL",""))
            password=os.getenv("MIVAN_QA_ADMIN_PASSWORD","")
            if not email.endswith("@example.test") or len(password)<16:
                raise CommandError("Supply a synthetic @example.test QA admin and a strong 16+ character password as environment secrets.")
            validate_email(email)
            get_user_model().objects.create_superuser(
                email=email,password=password,name_en="QA Administrator",name_ar="مدير الاختبار")
            call_command("import_mivan_seed",stdout=self.stdout)
            if options["publish_seed"]:
                publish_approved_seed()
            QAEnvironment.objects.create(pk=1)
        except (ValidationError,ImproperlyConfigured,IntegrityError) as exc:
            # Never include secrets in errors.
            raise CommandError("QA initialization failed. Check isolated DB, credentials and settings.") from None
        self.stdout.write("Synthetic QA environment initialized; no real contact, uploaded media or email.")

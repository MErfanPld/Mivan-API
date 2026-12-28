"""Reversibly archive original, unedited seed drafts; no delete or unpublish."""
from collections import Counter
from django.core.management.base import BaseCommand
from django.db import transaction
from content.models import Entry,PublishedEntry,EntryReference
from content.services import _mutation_lock
from .import_mivan_seed import read_fixture,DEFAULT_FIXTURE,entry_id,LOCALES

# Page records are useful content slots; keep them. Preserve settings, uploads,
# and all subsequently edited, published or client-supplied records.
MODULES={"Sections","SEO","Products","Categories","Flavors","Packaging","Specifications","Articles","Videos","Banners","Sliders","Factory","Production","Menus"}
class Command(BaseCommand):
    help="Archive original sample drafts only. Default is dry run. Recover via Archive filter > Restore as draft."
    def add_arguments(self,parser):parser.add_argument("--apply",action="store_true")
    def handle(self,*args,**opt):
        sample={entry_id(item["key"]):item for item in read_fixture(DEFAULT_FIXTURE) if item["module"] in MODULES}
        counts=Counter()
        with transaction.atomic():
            _mutation_lock()
            for row in Entry.objects.select_for_update().filter(pk__in=sample,status="draft",version=1):
                item=sample[row.pk]
                if row.module!=item["module"] or any(getattr(row,l)!=item.get(l,"") for l in LOCALES):continue
                if PublishedEntry.objects.filter(entry=row).exists() or EntryReference.objects.filter(target=row,kind="published").exists():continue
                row.status="archived";row.version+=1;row.save(update_fields=["status","version","updated_at"])
                counts[row.module]+=1
            if not opt["apply"]:transaction.set_rollback(True)
        self.stdout.write(f"{'APPLIED' if opt['apply'] else 'DRY RUN (rolled back)'}: {sum(counts.values())} sample drafts archived; no content deleted, no publication removed.")
        for module,count in sorted(counts.items()):self.stdout.write(f"  {module}: {count}")

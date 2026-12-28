"""Non-destructive seed of employer's Dec 28 product-design brief, not actual stock."""
import json
from pathlib import Path
from uuid import UUID,uuid5
from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from content.models import Entry,PublishedEntry
from content.services import create_entry,publish_entry,update_entry,_mutation_lock

NS=UUID("c2975e19-f976-4522-a6a2-fac820cfb7fe")
TAXONOMY={"CatalogGroups","CatalogSubgroups"}
def ident(module,slug):return uuid5(NS,f"{module}:{slug}")

class Command(BaseCommand):
    help="Import catalog structure as drafts (dry-run by default); optionally publish approved category names only."
    def add_arguments(self,p):
        p.add_argument("--apply",action="store_true")
        p.add_argument("--publish-taxonomy",action="store_true")
    @transaction.atomic
    def handle(self,*args,**opt):
        _mutation_lock()
        data=json.loads((Path(__file__).resolve().parents[2]/"fixtures/catalog-brief.json").read_text())
        created=published=0
        for item in data:
            module=item["module"];fields=item["fields"].copy();key=fields["slug"]
            row=Entry.objects.filter(module=module,slug=key).first()
            # Resolve references using existing stable slug identities; never overwrite existing draft content.
            for field,target in fields.pop("_refs",{}).items():
                refmodule,refslug=target
                ref=Entry.objects.get(module=refmodule,slug=refslug)
                fields[field]=str(ref.pk)
            if row is None:
                fields["approved"]=False
                row=create_entry({"module":module,**{l:item[l] for l in ("en","ar","fr","ru")},"fields":fields,"asset":""},entry_id=ident(module,key))
                created+=1
                new=True
            else:new=False
            if opt["publish_taxonomy"] and module in TAXONOMY and not PublishedEntry.objects.filter(entry=row,is_live=True).exists():
                # Do not publish unrelated/manual modifications or drafts with unapproved metadata.
                if not new and (row.asset or any(getattr(row,l)!=item[l] for l in ("en","ar","fr","ru")) or any(row.fields.get(k)!=v for k,v in fields.items() if k!="approved") or set(row.fields)-set(fields)-{"approved","enabled","display"}):
                    raise CommandError(f"Existing taxonomy draft has editor changes: {key}")
                row=update_entry(row.pk,{"fields":{**row.fields,"approved":True},"version":row.version})
                publish_entry(row.pk,row.version);published+=1
        if not opt["apply"]:transaction.set_rollback(True)
        self.stdout.write(f"{'APPLIED' if opt['apply'] else 'DRY RUN (rolled back)'}: {created} created, {published} taxonomy published. Product, SKU and other drafts not published.")

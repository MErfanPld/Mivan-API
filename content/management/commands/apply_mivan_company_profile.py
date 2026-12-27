"""Install employer-provided company profile, exclusively for the five About Us pages.

Default is a transactional dry run. Existing unrelated CMS rows are not changed.
The original sections are retained; the Page points to new approved sections.
"""
import copy
import json
from pathlib import Path
from uuid import UUID, uuid5

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import APIException
from content.models import Entry, PublishedEntry
from content.services import create_entry, update_entry, publish_entry, _mutation_lock
from content.validation import Conflict

LOCALES=("en","ar","fr","ru")
FIXTURE=Path(__file__).resolve().parents[2]/"fixtures"/"company-profile.json"
NAMESPACE=UUID("3ea0b3e3-1b9c-48af-a1e9-c9f12d285d5c")
PATHS=("story","company-profile","careers","business-partnerships","contact")


def identifier(module,key):
    return uuid5(NAMESPACE,f"{module}:{key}")


def translations(pair):
    return {l:pair[l] for l in LOCALES}


class Command(BaseCommand):
    help="Install approved MIVAN About Us copy. Default dry run; --apply commits. Email links require --confirm-contact-emails."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--confirm-contact-emails", action="store_true")

    def handle(self, *args, **opts):
        self.data=json.loads(FIXTURE.read_text(encoding="utf-8"))
        if tuple(self.data["pages"])!=PATHS:
            raise CommandError("Unexpected About Us fixture paths.")
        self.changed=0
        self.published=0
        self.confirm=opts["confirm_contact_emails"]
        try:
            with transaction.atomic():
                _mutation_lock()
                for path,content in self.data["pages"].items():
                    self.install_page(path,content)
                for location in ("header","footer"):
                    self.install_menu(location)
                self.install_contact_channels()
                if not opts["apply"]:
                    transaction.set_rollback(True)
        except APIException as exc:
            raise CommandError(f"Nothing committed: {exc.detail}") from exc
        self.stdout.write(self.style.SUCCESS(
            f"{'APPLIED' if opts['apply'] else 'DRY RUN (rolled back)'}: "
            f"{self.changed} changed, {self.published} published; original sections retained."
        ))

    def check_pending(self,row):
        if not row:
            return
        live=PublishedEntry.objects.filter(entry=row,is_live=True).first()
        # Never publish an editor's pending changes along with this import.
        if live and row.status=="draft" and (
            row.fields!=live.fields or row.asset!=live.asset or any(getattr(row,l)!=getattr(live,l) for l in LOCALES)
        ):
            if row.module=="Settings" and row.asset==live.asset and all(getattr(row,l)==getattr(live,l) for l in LOCALES):
                provided={c["url"]:c for c in self.data["contacts"]}
                def untouched(fields):
                    result=copy.deepcopy(fields)
                    result["contacts"]=[c for c in result.get("contacts",[]) if c.get("url") not in provided]
                    return result
                staged=[c for c in row.fields.get("contacts",[]) if c.get("url") in provided]
                if len(staged)==len(provided) and untouched(row.fields)==untouched(live.fields) and all(
                    {k:v for k,v in c.items() if k!="approved"}==provided[c["url"]] and c.get("approved") in (False,True)
                    for c in staged
                ):
                    return
            raise CommandError(f"Pending editor changes to {row.module} {row.path or row.slug}; review them first.")

    def upsert(self, module, key, title, fields, row=None, asset=""):
        self.check_pending(row)
        values={**translations(title),"fields":fields,"asset":asset}
        if row is None:
            row=create_entry({"module":module,**values},entry_id=identifier(module,key))
            self.changed+=1
        elif any(getattr(row,k)!=v for k,v in values.items()):
            row=update_entry(row.pk,{**values,"version":row.version})
            self.changed+=1
        return row

    def publish(self,row,required=True):
        if row.status=="published" and PublishedEntry.objects.filter(entry=row,is_live=True,version=row.version).exists():
            return row
        try:
            row=publish_entry(row.pk,row.version)
        except Conflict:
            if required:
                raise
            self.stdout.write(f"Left {row.module} {row.path or row.slug} draft: a referenced entry is not yet approved.")
            return row
        self.published+=1
        return row

    def find(self,module,path):
        return Entry.objects.filter(module=module,path=path).first()

    def install_page(self,path,content):
        page=self.find("Pages",path)
        self.check_pending(page)
        if page is None:
            page=self.upsert("Pages",path,content["title"],{"path":path,"heading":content["title"],"sections":[],"indexable":True})
        ids=[]
        for i,block in enumerate(content["sections"],1):
            key=f"{path}:{i}"
            row=Entry.objects.filter(pk=identifier("Sections",key)).first()
            # Preserve media added by an editor on a previous run.
            fields=copy.deepcopy(row.fields) if row else {}
            fields.update(path=path,page=str(page.pk),position=i,blockType="company-profile",heading=block["heading"],body=block["body"])
            row=self.upsert("Sections",key,block["heading"],fields,row,asset=row.asset if row else "")
            row=self.publish(row)
            ids.append(str(row.pk))
        fields={**page.fields,"path":path,"heading":content["title"],"sections":ids,"indexable":True}
        page=self.upsert("Pages",path,content["title"],fields,page,page.asset)
        self.publish(page)
        seo=self.find("SEO",path)
        self.check_pending(seo)
        sf=copy.deepcopy(seo.fields) if seo else {}
        sf.update(path=path,title={l:content["title"][l]+" | MIVAN" for l in LOCALES},description=content["description"],canonicalPath=path,indexable=True)
        # Old static image placeholders are not public API media. The frontend
        # retains the existing bundled social image without publishing a fake file.
        if isinstance(sf.get("socialImage"),str) and sf["socialImage"].startswith("/media/"):
            sf.pop("socialImage")
        seo_asset=seo.asset if seo else ""
        if seo_asset.startswith("/media/"):
            seo_asset=""
        row=self.upsert("SEO",path,{l:content["title"][l]+" | MIVAN" for l in LOCALES},sf,seo,seo_asset)
        self.publish(row)
        self.stdout.write(f"Page {path}: {len(ids)} ordered company sections.")

    def install_menu(self,location):
        roots=[r for r in Entry.objects.filter(module="Menus",slug=location) if not r.fields.get("parent")]
        if len(roots)>1:
            raise CommandError(f"Multiple {location} menu roots; review before applying.")
        if not roots:
            self.stdout.write(f"No existing {location} menu; frontend uses its approved navigation fallback.")
            return
        menu=roots[0]
        self.check_pending(menu)
        fields=copy.deepcopy(menu.fields)
        links=fields.get("links",[])
        def path_of(item):
            if isinstance(item,str):
                return item
            if "path" in item:
                return item["path"]
            p=Entry.objects.filter(pk=item.get("page") or item.get("product")).first()
            return p.path if p else None
        ordered=[]
        inserted=False
        for item in links:
            if path_of(item) in PATHS:
                if not inserted:
                    ordered.extend({"path":p,"label":self.data["pages"][p]["title"]} for p in PATHS)
                    inserted=True
            else:
                ordered.append(item)
        if not inserted:
            ordered.extend({"path":p,"label":self.data["pages"][p]["title"]} for p in PATHS)
        fields["links"]=ordered
        row=self.upsert("Menus",location,{l:getattr(menu,l) for l in LOCALES},fields,menu,menu.asset)
        # Only publish if all existing destinations have already been approved.
        # Do not publish unrelated draft pages merely to expose the new menu.
        self.publish(row,required=False)

    def install_contact_channels(self):
        row=Entry.objects.filter(module="Settings",slug="site").first()
        if row:
            self.check_pending(row)
        fields=copy.deepcopy(row.fields) if row else {}
        contacts=fields.get("contacts",[])
        urls={x["url"] for x in self.data["contacts"]}
        existing={x.get("url"):x for x in contacts}
        contacts=[x for x in contacts if x.get("url") not in urls]
        for c in self.data["contacts"]:
            old=existing.get(c["url"],{})
            contacts.append({**c,"approved":self.confirm or old.get("approved",False)})
        fields["contacts"]=contacts
        # The old seed points to a bundled /media logo rather than verified
        # CMS media. On publication the frontend uses that same bundled logo.
        if self.confirm and isinstance(fields.get("logo"),str) and fields["logo"].startswith("/media/"):
            fields.pop("logo")
        title=({l:getattr(row,l) for l in LOCALES} if row else {l:"Golden Wave Food Industries LLC" for l in LOCALES})
        row=self.upsert("Settings","site",title,fields,row,row.asset if row else "")
        if self.confirm and all(c.get("approved") is True for key in ("links","social","contacts") for c in fields.get(key,[])):
            self.publish(row,required=False)
        else:
            self.stdout.write("Department emails saved for review. No unapproved address or contact link published.")

"""Install the approved navigation structure and homepage label only.
Default dry-run. Existing unrelated menus, content, media and routes are preserved.
"""
from copy import deepcopy
from uuid import UUID, uuid5
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import APIException
from content.models import Entry, PublishedEntry
from content.services import create_entry, update_entry, publish_entry, _mutation_lock

LOCALES=("en","ar","fr","ru")
NS=UUID("0d005a83-3be5-4bab-9f8c-046862f30f28")
def label(en,ar,fr,ru): return dict(zip(LOCALES,(en,ar,fr,ru)))
def link(path,pos,en,ar,fr,ru): return {"path":path,"position":pos,"enabled":True,"label":label(en,ar,fr,ru)}
MENUS=(
("MIVAN Final Main Navigation","header",[
link("",1,"Home","الرئيسية","Accueil","Главная"),link("story",2,"About Us","من نحن","À propos","О компании"),link("products",3,"Products","المنتجات","Produits","Продукция"),link("manufacturing-technology",4,"Manufacturing","التصنيع","Fabrication","Производство"),link("news",5,"News & Insights","الأخبار والرؤى","Actualités et perspectives","Новости и аналитика")]),
("MIVAN Final About Us Navigation","header",[
link("story",1,"Our Story","قصتنا","Notre histoire","Наша история"),link("company-profile",2,"Company Profile","نبذة عن الشركة","Présentation de l’entreprise","О компании"),link("business-partnerships",3,"Business Partnerships","الشراكات التجارية","Partenariats commerciaux","Деловые партнёрства"),link("careers",4,"Careers","الفرص الوظيفية","Carrières","Карьера"),link("contact",5,"Contact Us","تواصل معنا","Contactez-nous","Контакты")]),
("MIVAN Final Manufacturing Navigation","header",[
link("manufacturing-technology",1,"Manufacturing & Technology","التصنيع والتكنولوجيا","Fabrication et technologie","Производство и технологии"),link("quality-certifications",2,"Quality & Certifications","الجودة والشهادات","Qualité et certifications","Качество и сертификаты")]),
("MIVAN Final Legal Footer","footer",[
link("privacy",1,"Privacy Policy","سياسة الخصوصية","Politique de confidentialité","Политика конфиденциальности"),link("terms",2,"Terms & Conditions","الشروط والأحكام","Conditions générales","Условия использования"),link("cookies",3,"Cookie Policy","سياسة ملفات تعريف الارتباط","Politique de cookies","Политика cookie"),link("cookie-settings",4,"Cookie Settings","إعدادات ملفات تعريف الارتباط","Paramètres des cookies","Настройки cookie")]),
)
OLD_BODY=label("OUR DRINKS","مشروباتنا","NOS BOISSONS","НАШИ НАПИТКИ")
NEW_BODY=label("Products","المنتجات","Produits","Продукция")
OLD_CTA=label("EXPLORE OUR DRINKS","اكتشف مشروباتنا","DÉCOUVRIR NOS BOISSONS","ОТКРЫТЬ НАШИ НАПИТКИ")
NEW_CTA=label("EXPLORE PRODUCTS","استكشف المنتجات","DÉCOUVRIR LES PRODUITS","ПОСМОТРЕТЬ ПРОДУКЦИЮ")

def live(row): return PublishedEntry.objects.filter(entry=row,is_live=True).first()

def guard(row):
    snap=live(row)
    if not snap or row.status!="published" or any(getattr(row,k)!=getattr(snap,k) for k in (*LOCALES,"asset","fields")):
        raise CommandError(f"Existing draft/unreviewed changes: {row.module} {row.pk}. Nothing committed.")
    return snap

class Command(BaseCommand):
    help="Install final header/footer and rename homepage scene 2. Dry run by default."
    def add_arguments(self,p): p.add_argument("--apply",action="store_true")
    def handle(self,*args,**opt):
        created=updated=published=0
        try:
            with transaction.atomic():
                _mutation_lock()
                page=Entry.objects.filter(module="Pages",path="").first()
                if not page: raise CommandError("Publish the already approved homepage content first.")
                guard(page)
                sections=page.fields.get("sections",[])
                found=[r for r in Entry.objects.filter(module="Sections",path="",pk__in=sections) if r.fields.get("position")==2]
                if len(found)!=1: raise CommandError("Exactly one attached scene 2 required.")
                scene=found[0]; guard(scene)
                fields=deepcopy(scene.fields)
                if fields.get("body")==OLD_BODY and fields.get("cta")==OLD_CTA:
                    fields.update(body=NEW_BODY,cta=NEW_CTA)
                    # Product landing is a safe fixed route; retain any existing
                    # approved path until the frontend canonical redirect changes it.
                    scene=update_entry(scene.pk,{"fields":fields,"version":scene.version})
                    publish_entry(scene.pk,scene.version);updated+=1;published+=1
                elif fields.get("body")!=NEW_BODY or fields.get("cta")!=NEW_CTA:
                    raise CommandError("Scene 2 has different editor text. Review manually; not overwritten.")
                for name,location,links in MENUS:
                    ident=uuid5(NS,name)
                    row=Entry.objects.filter(pk=ident).first()
                    if row:
                        if row.module!="Menus": raise CommandError("Conflicting stable menu ID.")
                        # Re-running the importer never restores intentionally disabled
                        # or reordered links after an editor changes them.
                        continue
                    row=create_entry({"module":"Menus",**label(name,name,name,name),"fields":{"location":location,"position":1,"links":links},"asset":""},entry_id=ident)
                    created+=1;publish_entry(row.pk,row.version);published+=1
                if not opt["apply"]:transaction.set_rollback(True)
        except APIException as exc:raise CommandError(f"Nothing committed: {exc.detail}") from exc
        self.stdout.write(f"{'APPLIED' if opt['apply'] else 'DRY RUN (rolled back)'}: {created} menus created; {updated} scene updated; {published} published. All other data intact.")

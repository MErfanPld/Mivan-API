"""Install the five-link navigation confirmed by the site owner."""
from uuid import uuid5
from copy import deepcopy
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from content.models import Entry
from content.services import create_entry, update_entry, publish_entry, _mutation_lock
from .apply_mivan_final_navigation import NS, MENUS, label, link, guard

MAIN=(
    link("",1,"Home","الرئيسية","Accueil","Главная"),
    link("products",2,"Products","المنتجات","Produits","Продукция"),
    link("news",3,"Articles","المقالات","Articles","Статьи"),
    link("story",4,"About Us","من نحن","À propos","О компании"),
    link("contact",5,"Contact Us","تواصل معنا","Contactez-nous","Контакты"),
)
ABOUT=tuple({**x,"position":i+1} for i,x in enumerate([*MENUS[1][2][:-1],*MENUS[2][2]]))

class Command(BaseCommand):
    help="Update the main and About Us navigation; dry run by default."
    def add_arguments(self,p):p.add_argument("--apply",action="store_true")
    def handle(self,*args,**opt):
        changed=0
        with transaction.atomic():
            _mutation_lock()
            for name,links in [(MENUS[0][0],MAIN),(MENUS[1][0],ABOUT)]:
                ident=uuid5(NS,name)
                row=Entry.objects.filter(pk=ident).first()
                if row:
                    if row.module!="Menus":raise CommandError("Conflicting menu ID")
                    guard(row)
                    if row.fields.get("links")==list(links):continue
                    row=update_entry(row.pk,{"version":row.version,"fields":{**deepcopy(row.fields),"links":list(links)}})
                else:
                    row=create_entry({"module":"Menus",**label(name,name,name,name),"fields":{"location":"header","position":1,"links":list(links)},"asset":""},entry_id=ident)
                publish_entry(row.pk,row.version);changed+=1
            if not opt["apply"]:transaction.set_rollback(True)
        self.stdout.write(f"{'APPLIED' if opt['apply'] else 'DRY RUN (rolled back)'}: {changed} menus updated; page content and media unchanged.")

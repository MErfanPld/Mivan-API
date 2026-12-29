import copy,re,uuid
from urllib.parse import urlsplit
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError,NotFound
from content.models import Entry,PublishedEntry
from accounts.permissions import has_grant
from content.services import _mutation_lock, publish_entry, update_entry
from .models import EditorialSettings,ArticleEditorial,EditorialAudit

LANGS=("en","ar","fr","ru")
CATEGORIES=[
("company-news","Company News","أخبار الشركة","Actualités de l’entreprise","Новости компании"),
("product-innovations","Product Innovations","ابتكارات المنتجات","Innovations produits","Продуктовые инновации"),
("health-nutrition","Health & Nutrition","الصحة والتغذية","Santé et nutrition","Здоровье и питание"),
("beverage-trends","Beverage Trends","اتجاهات صناعة المشروبات","Tendances des boissons","Тренды напитков"),
("events-exhibitions","Events & Exhibitions","الفعاليات والمعارض","Événements et salons","Мероприятия и выставки"),
]
PLATFORMS={"instagram":("instagram.com",),"tiktok":("tiktok.com",),"snapchat":("snapchat.com",),"facebook":("facebook.com",),"x":("x.com","twitter.com")}
MODULES=("category","dates","cover","summary","media","sources","relatedArticles","relatedProducts","share","tags")
def defaults():
    return [{"slug":s,"labels":dict(zip(LANGS,labels)),"position":i+1,"active":True} for i,(s,*labels) in enumerate(CATEGORIES)]
def default_links():
    return [{"platform":p,"url":"","position":i+1,"active":False} for i,p in enumerate(PLATFORMS)]
def audit(actor,action,target="",**details):
    EditorialAudit.objects.create(actor=str(actor)[:100],action=action,target=str(target),detail=details)
def settings_record(lock=False):
    EditorialSettings.objects.get_or_create(pk=1,defaults={"categories":defaults(),"links":default_links()})
    return (EditorialSettings.objects.select_for_update() if lock else EditorialSettings.objects).get(pk=1)
def fail(field,message):
    raise ValidationError({field:message})
def text(v,field,maxlen=5000,blank=True):
    if not isinstance(v,str) or len(v)>maxlen or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]",v) or not blank and not v.strip():
        fail(field,"Invalid text.")
    return v.strip()
def locales(v,field,maxlen=5000,required=False):
    if not isinstance(v,dict) or set(v)-set(LANGS):fail(field,"Expected locale map.")
    return {l:text(v.get(l,""),field,maxlen,not(required and l in ("en","ar"))) for l in LANGS}
def boolean(v,field):
    if type(v) is not bool:fail(field,"Expected boolean.")
    return v
def position(v):
    if type(v) is not int or not 1<=v<=1000:fail("position","Expected integer from 1 to 1000.")
    return v
def slug(v):
    if not isinstance(v,str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*",v) or len(v)>80:fail("slug","Invalid slug.")
    return v
def https(v,field,hosts=None,blank=False):
    v=text(v,field,2048,blank)
    if not v and blank:return v
    try:
        p=urlsplit(v); host=p.hostname; port=p.port
        if p.scheme!="https" or not host or p.username or p.password or port not in (443,None) or not re.fullmatch(r"[a-zA-Z0-9.-]+",host) or "\\" in v or any(x.isspace() for x in v):raise ValueError()
        if hosts and not any(host==h or host.endswith("."+h) for h in hosts):raise ValueError()
        if hosts and (not p.path.strip("/") or p.query or p.fragment):raise ValueError()
    except (ValueError,TypeError):fail(field,"Enter a valid HTTPS profile or source URL.")
    return v
def validate_links(v):
    if not isinstance(v,list) or len(v)>len(PLATFORMS):fail("links","Expected list of supported networks.")
    out=[]; seen=set()
    for item in v:
        if not isinstance(item,dict) or set(item)!={"platform","url","position","active"}:fail("links","Invalid link.")
        p=item["platform"]
        if not isinstance(p,str) or p not in PLATFORMS or p in seen:fail("platform","Unsupported or duplicate.")
        seen.add(p);active=boolean(item["active"],"active")
        out.append({"platform":p,"url":https(item["url"],"url",PLATFORMS[p],blank=not active),"position":position(item["position"]),"active":active})
    return sorted(out,key=lambda a:(a["position"],a["platform"]))
def validate_categories(v):
    if not isinstance(v,list) or len(v)>100:fail("categories","Invalid categories.")
    out=[];seen=set()
    for item in v:
        if not isinstance(item,dict) or set(item)!={"slug","labels","position","active"}:fail("categories","Invalid category.")
        s=slug(item["slug"])
        if s in seen:fail("slug","Duplicate category.")
        seen.add(s);out.append({"slug":s,"labels":locales(item["labels"],"labels",120,True),"position":position(item["position"]),"active":boolean(item["active"],"active")})
    return sorted(out,key=lambda a:(a["position"],a["slug"]))
def refs(values,module,field,own=None):
    if not isinstance(values,list) or len(values)>50:fail(field,"Invalid references.")
    try: ids=[uuid.UUID(str(x)) for x in values]
    except (ValueError,TypeError,AttributeError):fail(field,"Invalid UUID.")
    if len(set(ids))!=len(ids) or own in ids or Entry.objects.filter(pk__in=ids,module__in=("Products","CatalogProducts") if module=="Products" else (module,)).count()!=len(ids):fail(field,"Invalid references.")
    return [str(x) for x in ids]
def validate_tags(v):
    if not isinstance(v,list) or len(v)>20:
        fail("tags","Use at most 20 tags.")
    out=[]; seen_en=set(); seen_ar=set()
    for item in v:
        tag=locales(item,"tags",80,True)
        en,ar=tag["en"].casefold(),tag["ar"].casefold()
        if en in seen_en or ar in seen_ar:
            fail("tags","Duplicate tag.")
        seen_en.add(en);seen_ar.add(ar);out.append(tag)
    return out

def validate_metadata(data,own):
    keys={"category","summary","relatedArticles","relatedProducts","media","sources","modules","seoTitle","seoDescription","tags"}
    if not isinstance(data,dict) or set(data)-keys:fail("editorial","Unexpected properties.")
    cat=slug(data.get("category",""))
    if cat not in {x["slug"] for x in settings_record().categories}:fail("category","Unknown category.")
    modules=data.get("modules",{})
    if not isinstance(modules,dict) or set(modules)-set(MODULES):fail("modules","Invalid module flags.")
    sources=data.get("sources",[])
    if not isinstance(sources,list) or len(sources)>50:fail("sources","Invalid sources.")
    checked=[]
    for src in sources:
        if not isinstance(src,dict) or set(src)!={"label","url"}:fail("sources","Invalid source.")
        checked.append({"label":text(src["label"],"label",300,False),"url":https(src["url"],"url")})
    return {"category":cat,"tags":validate_tags(data.get("tags",[])),"summary":locales(data.get("summary",{}),"summary",3000),
        "relatedArticles":refs(data.get("relatedArticles",[]),"Articles","relatedArticles",own),
        "relatedProducts":refs(data.get("relatedProducts",[]),"Products","relatedProducts"),
        "media":refs(data.get("media",[]),"Media","media"),"sources":checked,
        "modules":{k:boolean(modules.get(k,True),k) for k in MODULES},
        "seoTitle":locales(data.get("seoTitle",{}),"seoTitle",200),
        "seoDescription":locales(data.get("seoDescription",{}),"seoDescription",350)}
def metadata_response(row):
    return {**row.metadata,"revision":row.revision,"approvedVersion":row.approved_version,"scheduledAt":row.scheduled_at,"publishedAt":row.published_at,"updatedAt":row.updated_at}
def safe_public_metadata(row,snapshot):
    f=copy.deepcopy(row.published_metadata)
    for k,module in (("relatedArticles","Articles"),("relatedProducts","Products"),("media","Media")):
        live=set(str(r) for r in PublishedEntry.objects.filter(module=module,is_live=True,entry_id__in=f.get(k,[])).values_list("entry_id",flat=True))
        if module=="Products" and Entry.objects.filter(module="CatalogProducts",pk__in=f.get(k,[])).exists():
            from content.catalog import visible_catalog_ids
            live.update(visible_catalog_ids())
        f[k]=[r for r in f.get(k,[]) if r in live]
    return {**f,"tags":f.get("tags",[]),"publishedAt":row.published_at,"updatedAt":snapshot.updated_at}
def lock_row(pk,create=False):
    _mutation_lock()
    try: e=Entry.objects.select_for_update().get(pk=pk,module="Articles")
    except Entry.DoesNotExist:raise NotFound("Article not found.")
    if create: ArticleEditorial.objects.get_or_create(entry=e)
    try: row=ArticleEditorial.objects.select_for_update().get(entry=e)
    except ArticleEditorial.DoesNotExist:raise NotFound("Editorial metadata not found.")
    return e,row
def approval_requirements(e,row):
    if not e.asset and not e.fields.get("image"):fail("image","An approved cover image is required.")
    if not row.metadata.get("category"):fail("category","Assign article category first.")
    if not any(x["slug"]==row.metadata["category"] and x["active"] for x in settings_record().categories):fail("category","An active category is required.")
    # Existing Article publishing validation remains authoritative; explicit metadata is additionally checked.
    for l in ("en","ar"):
        if not row.metadata.get("summary",{}).get(l) or not row.metadata.get("seoTitle",{}).get(l) or not row.metadata.get("seoDescription",{}).get(l):fail(l,"Summary, SEO title and description are required.")
def valid_version(value,expected):
    if type(value) is not int or value!=expected:fail("version","Refresh the article version.")
def publish_due(pk,actor="scheduler"):
    with transaction.atomic():
        e,row=lock_row(pk)
        if not row.scheduled_at or row.scheduled_at>timezone.now():return False
        if e.version!=row.approved_version or row.approved_revision!=row.revision or not has_grant(row.approved_by,"content.publish"):
            row.scheduled_at=None;row.approved_version=None;row.approved_revision=None;row.save()
            audit(actor,"schedule_cancelled_stale",pk);return False
        approval_requirements(e,row)
        fields=copy.deepcopy(e.fields)
        fields["publicationDate"]=(row.published_at or timezone.now()).date().isoformat()
        if "publishedAt" in fields:fields["publishedAt"]=fields["publicationDate"]
        if fields!=e.fields:e=update_entry(e.pk,{"version":e.version,"fields":fields})
        result=publish_entry(e.pk,e.version)
        row.published_version=result.version
        if row.published_at is None:
            row.published_at=PublishedEntry.objects.get(entry=e,version=result.version).updated_at
        row.published_metadata=copy.deepcopy(row.metadata)
        row.scheduled_at=None;row.approved_version=None;row.approved_revision=None;row.save()
        audit(actor,"published",pk,version=result.version);return True

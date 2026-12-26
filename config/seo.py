"""Public SEO handoff feeds. Only explicitly published pages enter the manifest."""
from datetime import timezone
from xml.etree import ElementTree as ET
from hashlib import sha256
from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse, HttpResponseNotModified
from django.views.decorators.http import require_safe
from django.utils.http import parse_etags
import json
from content.locales import LOCALES, LEGACY_LOCALES, EXTRA_LOCALES, is_translation_map

SITEMAP_NS="http://www.sitemaps.org/schemas/sitemap/0.9"
XHTML_NS="http://www.w3.org/1999/xhtml"
ET.register_namespace("",SITEMAP_NS)
ET.register_namespace("xhtml",XHTML_NS)

def route(l,path):
    return f"{settings.SITE_URL}/{l}/"+(path.strip("/")+"/" if path.strip("/") else "")

def localized(value,lang,fallback=""):
    if isinstance(value,dict):
        x=value.get(lang)
        return x if isinstance(x,str) and x.strip() else fallback
    return value if isinstance(value,str) else fallback

def _translated(value, lang):
    """Do not list an English fallback as a French/Russian search result."""
    if isinstance(value,dict):
        if is_translation_map(value):
            if isinstance(value["en"],str):
                return not (value["en"] or value["ar"]) or bool(isinstance(value.get(lang),str) and value[lang].strip())
            # Other structured locale content has its own completeness checks.
        return all(_translated(v,lang) for v in value.values())
    if isinstance(value,list):
        return all(_translated(v,lang) for v in value)
    return True


def _entry_translated(entry,lang):
    fields=entry.fields
    if not getattr(entry,lang).strip() or not _translated(fields,lang):
        return False
    if entry.module=="Videos" and "en" in fields:
        values=fields.get(lang)
        return bool(isinstance(values,list) and len(values)==3 and all(isinstance(v,str) and v.strip() for v in values))
    if entry.module=="Articles" and "en" in fields:
        values=fields.get(lang,{})
        return bool(isinstance(values,dict) and all(values.get(k) for k in ("topic","title","intro","sections"))
                    and all(isinstance(pair,list) and len(pair)==2 and all(isinstance(v,str) and v.strip() for v in pair) for pair in values["sections"]))
    return True


def manifest():
    from content.models import PublishedEntry
    from content.services import public_generation
    generation=public_generation()
    sitekey=sha256(settings.SITE_URL.encode()).hexdigest()[:10]
    key=f"seo-manifest-v2:{generation}:{sitekey}"
    result=cache.get(key)
    if result is not None:
        return result
    localized_modules={"Sections","Products","Categories","Articles","Videos","Banners","Sliders","Factory","Production"}
    snapshots=list(PublishedEntry.objects.filter(is_live=True,module__in={"Pages","SEO","Media"}|localized_modules).order_by("module","path","entry_id"))
    pages={x.path:x for x in snapshots if x.module=="Pages"}
    meta={x.path:x for x in snapshots if x.module=="SEO"}
    media_urls={str(x.entry_id):x.asset for x in snapshots if x.module=="Media"}
    by_path={}
    for entry in snapshots:
        if entry.module in localized_modules:
            by_path.setdefault(entry.path,[]).append(entry)
    available={}
    for path,p in pages.items():
        s=meta.get(path)
        langset=set(LEGACY_LOCALES)
        for lang in EXTRA_LOCALES:
            if _entry_translated(p,lang) and (not s or _entry_translated(s,lang)) and all(_entry_translated(e,lang) for e in by_path.get(path,[])):
                langset.add(lang)
        available[path]=langset
    result=[]
    for path,p in sorted(pages.items()):
        s=meta.get(path)
        fields=s.fields if s else {}
        pf=p.fields
        indexable=path!="trade/thank-you" and pf.get("indexable",True) is not False and fields.get("indexable",True) is not False and fields.get("robots",{}).get("index", True) is not False
        canonical=fields.get("canonicalPath",fields.get("canonical",path))
        canonical=canonical if isinstance(canonical,str) and canonical in pages else path
        # A noncanonical alias is not itself a sitemap entry.
        if canonical!=path:
            indexable=False
        lastmod=max(p.updated_at,s.updated_at) if s else p.updated_at
        modified=lastmod.astimezone(timezone.utc).isoformat().replace("+00:00","Z")
        entries={}
        canonical_langs=available.get(canonical,set(LEGACY_LOCALES))
        for lang in LOCALES:
            translated=lang in available[path] and lang in canonical_langs
            display_lang=lang if translated else "en"
            title=localized(fields.get("title"),display_lang,getattr(s,display_lang) if s else getattr(p,display_lang))
            description=localized(fields.get("description"),display_lang,localized(pf.get("description"),display_lang))
            image=fields.get("socialImage") or (s.asset if s else "") or p.asset or ""
            if isinstance(image,str) and image in media_urls: image=media_urls[image]
            image=settings.API_BASE_URL+image if isinstance(image,str) and image.startswith("/api/v1/media/") else ""
            entries[lang]={"url":route(lang,path),"canonical":route(lang if translated else "en",canonical),"title":title,
                "description":description,"socialImage":image,"translated":translated,
                "fallbackLanguage":None if translated else "en","indexable":bool(indexable and translated)}
        alternates={lang:route(lang,canonical) for lang in LOCALES if lang in canonical_langs}
        alternates["x-default"]=route("en",canonical)
        result.append({"path":path,"indexable":indexable,"lastModified":modified,
            "alternates":alternates,
            "robots":{"index":indexable,"follow":fields.get("robots",{}).get("follow",True)},"languages":entries})
    value={"site":settings.SITE_URL,"generation":generation,"pages":result}
    cache.set(key,value,900)
    return value

def cached_response(request,body,content_type):
    if isinstance(body,str): body=body.encode("utf-8")
    etag='"'+sha256(body).hexdigest()+'"'
    tags=parse_etags(request.headers.get("If-None-Match",""))
    if etag in tags or "*" in tags:
        resp=HttpResponseNotModified()
    else:
        resp=HttpResponse(body,content_type=content_type)
    resp["ETag"]=etag
    # Short public cache; the internal key is invalidated transactionally.
    resp["Cache-Control"]="public, max-age=0, must-revalidate"
    return resp

@require_safe
def seo_manifest(request):
    data=json.dumps(manifest(),ensure_ascii=False,separators=(",",":"))
    return cached_response(request,data,"application/json; charset=utf-8")

@require_safe
def seo_sitemap(request):
    root=ET.Element(f"{{{SITEMAP_NS}}}urlset")
    for page in manifest()["pages"]:
        if not page["indexable"]:
            continue
        for lang in LOCALES:
            if not page["languages"][lang]["indexable"]:
                continue
            node=ET.SubElement(root,f"{{{SITEMAP_NS}}}url")
            ET.SubElement(node,f"{{{SITEMAP_NS}}}loc").text=page["languages"][lang]["url"]
            ET.SubElement(node,f"{{{SITEMAP_NS}}}lastmod").text=page["lastModified"]
            for alt,href in page["alternates"].items():
                ET.SubElement(node,f"{{{XHTML_NS}}}link",{"rel":"alternate","hreflang":alt,"href":href})
    return cached_response(request,ET.tostring(root,encoding="utf-8",xml_declaration=True),"application/xml; charset=utf-8")

@require_safe
def frontend_robots(request):
    # Feed to be used by the frontend. Does not publish the site by itself.
    if not any(p["indexable"] for p in manifest()["pages"]):
        return cached_response(request,"User-agent: *\nDisallow: /\n","text/plain; charset=utf-8")
    text="User-agent: *\nAllow: /\nDisallow: /dashboard/\nDisallow: /admin/\nDisallow: /api/\nSitemap: "+settings.SITE_URL+"/sitemap.xml\n"
    return cached_response(request,text,"text/plain; charset=utf-8")

@require_safe
def api_robots(request):
    return HttpResponse("User-agent: *\nDisallow: /\n",content_type="text/plain")

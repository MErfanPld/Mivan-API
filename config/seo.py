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

SITEMAP_NS="http://www.sitemaps.org/schemas/sitemap/0.9"
XHTML_NS="http://www.w3.org/1999/xhtml"
ET.register_namespace("",SITEMAP_NS)
ET.register_namespace("xhtml",XHTML_NS)

def route(l,path):
    return f"{settings.SITE_URL}/{l}/"+(path.strip("/")+"/" if path.strip("/") else "")

def localized(value,lang,fallback=""):
    if isinstance(value,dict):
        x=value.get(lang)
        return x if isinstance(x,str) else fallback
    return value if isinstance(value,str) else fallback

def manifest():
    from content.models import PublishedEntry
    from content.services import public_generation
    generation=public_generation()
    sitekey=sha256(settings.SITE_URL.encode()).hexdigest()[:10]
    qa=getattr(settings,"QA_MODE",False)
    key=f"seo-manifest:{generation}:{sitekey}:{int(qa)}"
    result=cache.get(key)
    if result is not None:
        return result
    snapshots=list(PublishedEntry.objects.filter(is_live=True,module__in=["Pages","SEO","Media"]).order_by("module","path","entry_id"))
    pages={x.path:x for x in snapshots if x.module=="Pages"}
    meta={x.path:x for x in snapshots if x.module=="SEO"}
    media_urls={str(x.entry_id):x.asset for x in snapshots if x.module=="Media"}
    result=[]
    for path,p in sorted(pages.items()):
        s=meta.get(path)
        fields=s.fields if s else {}
        pf=p.fields
        indexable=not qa and path!="trade/thank-you" and pf.get("indexable",True) is not False and fields.get("indexable",True) is not False and fields.get("robots",{}).get("index", True) is not False
        canonical=fields.get("canonicalPath",fields.get("canonical",path))
        canonical=canonical if isinstance(canonical,str) and canonical in pages else path
        # A noncanonical alias is not itself a sitemap entry.
        if canonical!=path:
            indexable=False
        lastmod=max(p.updated_at,s.updated_at) if s else p.updated_at
        modified=lastmod.astimezone(timezone.utc).isoformat().replace("+00:00","Z")
        entries={}
        for lang in ("en","ar"):
            title=localized(fields.get("title"),lang,getattr(s,lang) if s else getattr(p,lang))
            description=localized(fields.get("description"),lang,localized(pf.get("description"),lang))
            image=fields.get("socialImage") or (s.asset if s else "") or p.asset or ""
            if isinstance(image,str) and image in media_urls: image=media_urls[image]
            image=settings.API_BASE_URL+image if isinstance(image,str) and image.startswith("/api/v1/media/") else ""
            entries[lang]={"url":route(lang,path),"canonical":route(lang,canonical),"title":title,
                "description":description,"socialImage":image}
        result.append({"path":path,"indexable":indexable,"lastModified":modified,
            "alternates":{"en":route("en",canonical),"ar":route("ar",canonical),"x-default":route("en",canonical)},
            "robots":{"index":indexable,"follow":not qa and fields.get("robots",{}).get("follow",True)},"languages":entries})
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
        for lang in ("en","ar"):
            node=ET.SubElement(root,f"{{{SITEMAP_NS}}}url")
            ET.SubElement(node,f"{{{SITEMAP_NS}}}loc").text=page["languages"][lang]["url"]
            ET.SubElement(node,f"{{{SITEMAP_NS}}}lastmod").text=page["lastModified"]
            for alt,href in page["alternates"].items():
                ET.SubElement(node,f"{{{XHTML_NS}}}link",{"rel":"alternate","hreflang":alt,"href":href})
    return cached_response(request,ET.tostring(root,encoding="utf-8",xml_declaration=True),"application/xml; charset=utf-8")

@require_safe
def frontend_robots(request):
    # Feed to be used by the frontend. Does not publish the site by itself.
    if getattr(settings,"QA_MODE",False) or not any(p["indexable"] for p in manifest()["pages"]):
        return cached_response(request,"User-agent: *\nDisallow: /\n","text/plain; charset=utf-8")
    text="User-agent: *\nAllow: /\nDisallow: /dashboard/\nDisallow: /admin/\nDisallow: /api/\nSitemap: "+settings.SITE_URL+"/sitemap.xml\n"
    return cached_response(request,text,"text/plain; charset=utf-8")

@require_safe
def api_robots(request):
    return HttpResponse("User-agent: *\nDisallow: /\n",content_type="text/plain")

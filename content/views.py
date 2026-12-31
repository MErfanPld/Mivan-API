"""Stable contract projections with permission checks, pagination and conditional GETs."""
import hashlib
import json
import uuid
import re
from django.core.cache import cache
from django.db.models import Q, Exists, OuterRef
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from inquiries.throttle import AtomicWindowThrottle
from rest_framework.exceptions import PermissionDenied,NotFound
from accounts.permissions import has_grant, can_access, module_permissions
from .models import Entry, PublishedEntry, PUBLIC_MODULES
from .services import create_entry,update_entry,delete_entry,publish_entry,unpublish_entry,project,public_generation
from .validation import Invalid,path_value,slug
from .locales import LOCALES
from .catalog import CATALOG_MODULES,visible_catalog_ids,public_catalog_projection


ACCOUNT_MODULES={"Users","Roles"}
PATH_MODULES={"Pages","Sections","Banners","Sliders","Videos","Categories","Products","Factory","Production","Articles","SEO"}
def require(request,grant):
    if not request.user or not request.user.is_authenticated:
        return Response({"detail":"Sign in required."},status=401,headers={"Cache-Control":"no-store"})
    if not has_grant(request.user,grant):
        raise PermissionDenied("Permission denied.")
    return None

def require_module(request,module,action="read"):
    denied=protect_admin(request)
    if denied:return denied
    if not can_access(request.user,module,action):
        raise PermissionDenied("You do not have permission to perform this action in this section.")
    return None


def protect_admin(request):
    if not request.user or not request.user.is_authenticated:
        return Response({"detail":"Sign in required."},status=401,headers={"Cache-Control":"no-store"})
    return None


def query(request,*,public):
    allowed={"page","page_size","search","ordering","module"} | ({"path","slug","group","language"} if public else {"status"})
    params=request.query_params
    if unknown:=set(params)-allowed:
        raise Invalid(sorted(unknown)[0],"Unsupported query parameter.")
    if any(len(params.getlist(k)) != 1 for k in params):
        raise Invalid("query","Repeated parameters are not supported.")
    def integer(name,default,maximum=None):
        value=params.get(name,str(default))
        try:
            if not value.isascii() or not value.isdigit() or len(value)>12:raise ValueError()
            value=int(value)
            if value<1 or (maximum and value>maximum):raise ValueError()
        except ValueError:
            raise Invalid(name,"Out-of-range page or page size.") from None
        return value
    q={"page":integer("page",1),"page_size":integer("page_size",8,100),"ordering":params.get("ordering","-updatedAt")}
    if q["ordering"] not in {"-updatedAt",*[l for l in LOCALES],*["-"+l for l in LOCALES]}:
        raise Invalid("ordering","Expected a locale (en, ar, fr, ru), its descending form or -updatedAt.")
    if "module" in params:
        q["module"]=params["module"]
        if q["module"] not in set(PUBLIC_MODULES)|(set() if public else ACCOUNT_MODULES):
            raise Invalid("module","Unsupported module.")
    if "search" in params:
        value=params["search"].strip()
        if not value or len(value)>200 or re.search(r"[\x00-\x1f\x7f]",params["search"]):
            raise Invalid("search","Search must contain 1–200 characters.")
        q["search"]=value
    if public:
        q["language"]=params.get("language","en")
        if q["language"] not in LOCALES:
            raise Invalid("language","Expected en, ar, fr or ru.")
        if "path" in params:q["path"]=path_value(params["path"],"path")
        if "slug" in params:q["slug"]=slug(params["slug"],"slug")
        if "group" in params:
            val=params["group"]
            try:q["group"]=str(uuid.UUID(val))
            except (ValueError,TypeError):q["group"]=slug(val,"group")
    elif "status" in params:
        if params["status"] not in ("draft","published","archived"):
            raise Invalid("status","Expected draft, published or archived.")
        q["status"]=params["status"]
    return q


def restricted_entries():
    """Protect private document drafts and media even from normal catalog editors."""
    docs=Entry.objects.filter(module="CatalogDocuments",fields__access="restricted")
    snapshots=PublishedEntry.objects.filter(module="CatalogDocuments",is_live=True,fields__access="restricted")
    media_ids={value for value in docs.values_list("fields__document",flat=True) if value}
    media_ids.update(value for value in snapshots.values_list("fields__document",flat=True) if value)
    valid_ids=[]
    for value in media_ids:
        try:valid_ids.append(uuid.UUID(str(value)))
        except (ValueError, TypeError):pass
    return Q(pk__in=docs.values("pk"))|Q(pk__in=snapshots.values("entry_id"))|Q(pk__in=valid_ids)


def require_entry(request,entry,action):
    require_module(request,entry.module,action)
    if not can_access(request.user,"RestrictedCatalog","read") and Entry.objects.filter(restricted_entries(),pk=entry.pk).exists():
        raise PermissionDenied("This restricted record is available to Super Admin only.")


def require_document_payload(request,module,data):
    fields=data.get("fields",{}) if isinstance(data,dict) else {}
    if module=="CatalogDocuments" and isinstance(fields,dict) and fields.get("access")=="restricted" and not can_access(request.user,"RestrictedCatalog","read"):
        raise PermissionDenied("Only Super Admin may administer restricted commercial documents.")


def result_list(q,*,public,include_settings=True,allowed_modules=None,include_restricted=True):
    qs=PublishedEntry.objects.filter(is_live=True) if public else Entry.objects.all()
    visible=None
    if public:
        visible=visible_catalog_ids()
        qs=qs.filter(~Q(module__in=CATALOG_MODULES)|Q(entry_id__in=visible))
        # A Section can be staged before its owning Page, but it does not enter
        # the public feed until the Page itself is explicitly published.
        live_parent=PublishedEntry.objects.filter(is_live=True,module="Pages",path=OuterRef("path"))
        qs=qs.alias(has_live_parent=Exists(live_parent)).filter(~Q(module="Sections")|Q(has_live_parent=True))
    else:
        if q.get("status") is None:qs=qs.exclude(status="archived")
        if not include_settings:qs=qs.exclude(module="Settings")
        if allowed_modules is not None:qs=qs.filter(module__in=allowed_modules)
        if not include_restricted:qs=qs.exclude(restricted_entries())
    for k in ("module","path","slug","status"):
        if k in q:qs=qs.filter(**{k:q[k]})
    if public and "path" in q:
        qs=qs.filter(module__in=PATH_MODULES|set(CATALOG_MODULES))
    if "group" in q:
        group=q["group"]
        try:
            parsed=uuid.UUID(group)
            group=PublishedEntry.objects.filter(is_live=True,module__in=("Categories","CatalogGroups"),entry_id=parsed).values_list("slug",flat=True).first()
            if group is None:qs=qs.none()
        except ValueError:
            pass
        qs=qs.filter(group=group) if group is not None else qs
    if "search" in q:
        value=q["search"]
        qs=qs.filter(Q(en__icontains=value)|Q(ar__icontains=value)|Q(fr__icontains=value)|Q(ru__icontains=value))
    order="-updated_at" if q["ordering"]=="-updatedAt" else q["ordering"]
    qs=qs.order_by(order,"entry_id" if public else "id")
    count=qs.count()
    start=(q["page"]-1)*q["page_size"]
    if start>=count:return {"count":count,"results":[]}
    results=[project(row) for row in qs[start:start+q["page_size"]]]
    if public:
        cert_ids={x for row in results if row["module"] in ("CatalogProducts","CatalogSKUs") for x in row["fields"].get("certificates",[])}
        approved_certs=set(str(x) for x in PublishedEntry.objects.filter(module="Certificates",is_live=True,entry_id__in=cert_ids,fields__approved=True).values_list("entry_id",flat=True)) if cert_ids else set()
        for row in results:public_catalog_projection(row["fields"],row["module"],visible,approved_certs)
    return {"count":count,"results":results}


class PublicContentThrottle(AtomicWindowThrottle):
    """High-capacity read-only feed for server-rendered frontends. Never key
    on a client-supplied forwarding header. Keep all write limits unchanged."""
    scope="public_content"
    namespace="mivan-public-content"

    def identifier(self,request):
        return request.META.get("REMOTE_ADDR","unknown")


class PublicContent(APIView):
    permission_classes=[AllowAny]
    authentication_classes=[]
    throttle_classes=[PublicContentThrottle]
    def get(self,request):
        q=query(request,public=True)
        # Shared DB generation changes atomically with the live snapshot. Cached old
        # generations cannot be used after publish/unpublish, even across workers.
        generation=public_generation()
        digest=hashlib.sha256(json.dumps(q,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        key=f"content-public-v2:{generation}:{digest}"
        tag=f'"v2-{generation}-{digest}"'
        headers={"ETag":tag,"Cache-Control":"public, max-age=0, must-revalidate"}
        validators=[x.strip().removeprefix("W/") for x in request.headers.get("If-None-Match","").split(",")]
        if tag in validators or "*" in validators:
            return Response(status=304,headers=headers)
        result=cache.get(key)
        if result is None:
            result=result_list(q,public=True)
            cache.set(key,result,timeout=300)
        return Response(result,headers=headers)


class AdminView(APIView):
    # Explicit 401 response for anonymous, while SessionAuthentication continues
    # to enforce CSRF for signed-in unsafe requests.
    permission_classes=[AllowAny]
    def finalize_response(self,request,response,*args,**kwargs):
        response=super().finalize_response(request,response,*args,**kwargs)
        response["Cache-Control"]="no-store"
        return response

    def initial(self,request,*args,**kwargs):
        super().initial(request,*args,**kwargs)


def account_api():
    from accounts import entry_api
    return entry_api


class AdminEntries(AdminView):
    def get(self,request):
        denied=protect_admin(request)
        if denied:return denied
        q=query(request,public=False)
        if q.get("module") in ACCOUNT_MODULES:
            return account_api().list_entries(request)
        if q.get("module"):
            require_module(request,q["module"],"read")
        modules=[module for module,actions in module_permissions(request.user).items() if "read" in actions and module in PUBLIC_MODULES]
        return Response(result_list(q,public=False,allowed_modules=modules,include_restricted=can_access(request.user,"RestrictedCatalog","read")))

    def post(self,request):
        denied=protect_admin(request)
        if denied:return denied
        data=request.data
        module=data.get("module") if isinstance(data,dict) else None
        if isinstance(module,str) and module in ACCOUNT_MODULES:
            return account_api().create_entry(request)
        if not isinstance(module,str) or module not in PUBLIC_MODULES:
            raise Invalid("module","Unsupported module.")
        require_module(request,module,"create")
        require_document_payload(request,module,data)
        entry=create_entry(data,actor=request.user)
        return Response(project(entry),status=201)


class AdminEntryDetail(AdminView):
    def entry(self,pk):
        try:return Entry.objects.get(pk=pk)
        except Entry.DoesNotExist:raise NotFound("Entry not found.") from None

    def get(self,request,pk):
        denied=protect_admin(request)
        if denied:return denied
        if account_api().account_entry_exists(pk):
            return account_api().detail_entry(request,pk)
        entry=self.entry(pk)
        require_entry(request,entry,"read")
        return Response(project(entry))

    def patch(self,request,pk):
        denied=protect_admin(request)
        if denied:return denied
        if account_api().account_entry_exists(pk):
            return account_api().detail_entry(request,pk)
        entry=self.entry(pk)
        require_entry(request,entry,"update")
        require_document_payload(request,entry.module,request.data)
        return Response(project(update_entry(pk,request.data,actor=request.user)))

    def delete(self,request,pk):
        denied=protect_admin(request)
        if denied:return denied
        if account_api().account_entry_exists(pk):
            return account_api().detail_entry(request,pk)
        entry=self.entry(pk)
        require_entry(request,entry,"delete")
        delete_entry(pk,actor=request.user)
        return Response(status=204)


class AdminEntryTransition(AdminView):
    action=None
    def post(self,request,pk):
        denied=protect_admin(request)
        if denied:return denied
        if account_api().account_entry_exists(pk):
            raise Invalid("id","Accounts and roles do not use content publication.")
        try:entry=Entry.objects.get(pk=pk)
        except Entry.DoesNotExist:raise NotFound("Entry not found.") from None
        require_entry(request,entry,"publish")
        if not isinstance(request.data,dict) or set(request.data)!={"version"}:
            raise Invalid("version","Exactly the current version is required.")
        operation=publish_entry if self.action=="publish" else unpublish_entry
        return Response(project(operation(pk,request.data["version"],actor=request.user)))


class AdminPublish(AdminEntryTransition):
    action="publish"

class AdminUnpublish(AdminEntryTransition):
    action="unpublish"

class RestrictedCatalogDocuments(AdminView):
    """Qualified partner access is explicit and limited to approved private documents."""
    def get(self,request):
        denied=require_module(request,"RestrictedCatalog","read")
        if denied:return denied
        from .catalog import restricted_catalog_documents
        rows=list(restricted_catalog_documents().order_by("entry_id"))
        # No privileged Media fields exposed to partners; only opaque download URL.
        media={str(x.pk):x.asset for x in Entry.objects.filter(module="Media",pk__in=[r.fields["document"] for r in rows])}
        sku_codes={str(x.entry_id):x.fields.get("skuCode") for x in PublishedEntry.objects.filter(module="CatalogSKUs",is_live=True,entry_id__in=[r.fields["sku"] for r in rows])}
        data=[{"id":str(r.entry_id),**{l:getattr(r,l) for l in LOCALES},"sku":r.fields["sku"],"skuCode":sku_codes.get(r.fields["sku"]),"url":media.get(r.fields["document"])} for r in rows]
        return Response({"results":data},headers={"Cache-Control":"no-store"})

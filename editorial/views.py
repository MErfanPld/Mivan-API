import os,hashlib,hmac,re
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied,NotFound
from content.models import Entry,PublishedEntry
from content.services import project,create_entry,update_entry
from content.views import AdminView,require_module,PublicContentThrottle
from .models import ArticleEditorial,EditorialAudit
from .services import (settings_record,audit,validate_links,validate_categories,boolean,validate_metadata,metadata_response,safe_public_metadata,lock_row,approval_requirements,valid_version,publish_due,fail,MODULES)

class Public(APIView):
    permission_classes=[AllowAny]
    authentication_classes=[]
    throttle_classes=[PublicContentThrottle]
    def finalize_response(self,request,response,*args,**kwargs):
        response=super().finalize_response(request,response,*args,**kwargs)
        response["Cache-Control"]="public, max-age=0, must-revalidate"
        return response

class News(Public):
    def get(self,request):
        cfg=settings_record()
        categories=[c for c in cfg.categories if c["active"]]
        articles=[]
        if cfg.active:
            rows=ArticleEditorial.objects.filter(published_version__isnull=False).order_by("-published_at").select_related("entry")
            live={r.entry_id:r for r in PublishedEntry.objects.filter(module="Articles",is_live=True)}
            allowed={c["slug"] for c in categories}
            for row in rows:
                snap=live.get(row.entry_id)
                if snap and snap.version==row.published_version and row.published_metadata.get("category") in allowed:
                    articles.append({**project(snap),"editorial":safe_public_metadata(row,snap)})
        return Response({"active":cfg.active and bool(articles),"categories":categories if cfg.active else [],"articles":articles})
class Social(Public):
    def get(self,request):
        return Response({"links":[{k:r[k] for k in ("platform","url","position")} for r in settings_record().links if r["active"] and r["url"]]})

class SocialAdmin(AdminView):
    def get(self,request):
        denied=require_module(request,"Settings","read")
        if denied:return denied
        cfg=settings_record();return Response({"links":cfg.links,"version":cfg.version})
    @transaction.atomic
    def put(self,request):
        denied=require_module(request,"Settings","update")
        if denied:return denied
        cfg=settings_record(True)
        if "version" in request.data:valid_version(request.data["version"],cfg.version)
        if set(request.data)-{"links","version"}:fail("links","Unexpected fields.")
        cfg.links=validate_links(request.data.get("links"));cfg.version+=1;cfg.save()
        audit(request.user.pk,"social_updated",version=cfg.version)
        return Response({"links":cfg.links,"version":cfg.version})
class SettingsAdmin(AdminView):
    def get(self,request):
        denied=require_module(request,"Articles","read")
        if denied:return denied
        cfg=settings_record();return Response({"active":cfg.active,"categories":cfg.categories,"version":cfg.version})
    @transaction.atomic
    def put(self,request):
        denied=require_module(request,"Articles","publish")
        if denied:return denied
        cfg=settings_record(True)
        if "version" in request.data:valid_version(request.data["version"],cfg.version)
        if set(request.data)-{"active","categories","version"}:fail("settings","Unexpected fields.")
        cfg.active=boolean(request.data.get("active"),"active")
        cfg.categories=validate_categories(request.data.get("categories"))
        # No public menu until a live, editorial-approved article belongs to an active category.
        if cfg.active:
            active={c["slug"] for c in cfg.categories if c["active"]}
            live=dict(PublishedEntry.objects.filter(module="Articles",is_live=True).values_list("entry_id","version"))
            if not any(row.published_version==live.get(row.entry_id) and row.published_metadata.get("category") in active for row in ArticleEditorial.objects.filter(published_version__isnull=False)):
                fail("active","Publish at least one approved article first.")
        cfg.version+=1;cfg.save();audit(request.user.pk,"settings_updated",version=cfg.version)
        return Response({"active":cfg.active,"categories":cfg.categories,"version":cfg.version})
class ArticleAdmin(AdminView):
    def get(self,request,pk):
        denied=require_module(request,"Articles","read")
        if denied:return denied
        if not Entry.objects.filter(pk=pk,module="Articles").exists():raise NotFound("Article not found.")
        row=ArticleEditorial.objects.filter(entry_id=pk).first()
        return Response(metadata_response(row) if row else {"category":"","summary":{l:"" for l in ("en","ar","fr","ru")},"seoTitle":{l:"" for l in ("en","ar","fr","ru")},"seoDescription":{l:"" for l in ("en","ar","fr","ru")},"relatedArticles":[],"relatedProducts":[],"media":[],"sources":[],"tags":[],"modules":{k:True for k in MODULES},"revision":0,"approvedVersion":None,"scheduledAt":None,"publishedAt":None,"updatedAt":None})
    @transaction.atomic
    def put(self,request,pk):
        denied=require_module(request,"Articles","update")
        if denied:return denied
        e,row=lock_row(pk,True)
        data=dict(request.data)
        if "revision" in data:valid_version(data.pop("revision"),row.revision if row.metadata else 0)
        row.metadata=validate_metadata(data,pk)
        row.revision+=1;row.approved_version=None;row.approved_revision=None;row.approved_by=None;row.scheduled_at=None;row.save()
        audit(request.user.pk,"metadata_updated",pk,revision=row.revision)
        return Response(metadata_response(row))
class Approve(AdminView):
    @transaction.atomic
    def post(self,request,pk):
        denied=require_module(request,"Articles","publish")
        if denied:return denied
        if set(request.data)!={"version"}:fail("version","Version required.")
        e,row=lock_row(pk);valid_version(request.data["version"],e.version)
        approval_requirements(e,row)
        row.approved_version=e.version;row.approved_revision=row.revision;row.approved_by=request.user;row.scheduled_at=None;row.save()
        audit(request.user.pk,"approved",pk,version=e.version,revision=row.revision)
        return Response(metadata_response(row))
class Schedule(AdminView):
    @transaction.atomic
    def post(self,request,pk):
        denied=require_module(request,"Articles","publish")
        if denied:return denied
        if set(request.data)!={"version","scheduledAt"}:fail("scheduledAt","Version and scheduledAt required.")
        e,row=lock_row(pk);valid_version(request.data["version"],e.version)
        if row.approved_version!=e.version or row.approved_revision!=row.revision:fail("version","Approve the current revision first.")
        try: d=parse_datetime(request.data["scheduledAt"]);aware=timezone.is_aware(d)
        except (ValueError,TypeError,AttributeError):fail("scheduledAt","Expected time zone aware ISO date.")
        if not aware:fail("scheduledAt","Expected time zone aware ISO date.")
        row.scheduled_at=d;row.save();audit(request.user.pk,"scheduled",pk,version=e.version,scheduledAt=d.isoformat())
        if d<=timezone.now():publish_due(pk,request.user.pk);row.refresh_from_db()
        return Response(metadata_response(row))
class Audit(AdminView):
    def get(self,request):
        denied=require_module(request,"Analytics","read")
        if denied:return denied
        return Response(list(EditorialAudit.objects.values("time","actor","action","target","detail")[:100]))
class MachineThrottle(PublicContentThrottle):
    rate="20/min"
    namespace="mivan-editorial-machine"
    def get_rate(self):return self.rate

class Machine(Public):
    throttle_classes=[MachineThrottle]
    def check(self,request):
        expected=getattr(settings,"MIVAN_EDITORIAL_TOKEN_SHA256","")
        auth=request.headers.get("Authorization","")
        if not re.fullmatch(r"[a-f0-9]{64}",expected) or not auth.startswith("Bearer ") or len(auth)>300 or not hmac.compare_digest(hashlib.sha256(auth[7:].encode()).hexdigest(),expected):
            raise PermissionDenied("Machine credential unavailable or invalid.")
    def finalize_response(self,request,response,*args,**kwargs):
        response=super().finalize_response(request,response,*args,**kwargs);response["Cache-Control"]="no-store";return response
    @transaction.atomic
    def post(self,request):
        self.check(request)
        if not isinstance(request.data,dict) or set(request.data)!={"article","editorial"}:fail("article","Expected article and editorial objects.")
        data=request.data["article"]
        if not isinstance(data,dict) or data.get("module")!="Articles":fail("module","Only Articles draft creation is allowed.")
        e=create_entry(data)
        _,row=lock_row(e.pk,True);row.metadata=validate_metadata(request.data["editorial"],e.pk)
        row.machine_created=True;row.save();audit("machine","draft_created",e.pk,version=e.version)
        return Response({"article":project(e),"editorial":metadata_response(row)},status=201)

class MachineDetail(Machine):
    @transaction.atomic
    def patch(self,request,pk):
        self.check(request)
        e,row=lock_row(pk)
        if not row.machine_created or row.approved_version is not None or row.published_version is not None or e.status!="draft" or PublishedEntry.objects.filter(entry=e,is_live=True).exists():
            raise PermissionDenied("Only unapproved machine-owned drafts can be edited.")
        if not isinstance(request.data,dict) or set(request.data)!={"article","editorial"}:fail("article","Expected article and editorial objects.")
        data=request.data["article"]
        if not isinstance(data,dict) or data.get("module","Articles")!="Articles":fail("module","Only Articles draft changes are allowed.")
        valid_version(data.get("version"),e.version)
        e=update_entry(e.pk,data)
        row.metadata=validate_metadata(request.data["editorial"],e.pk);row.revision+=1;row.save()
        audit("machine","draft_updated",e.pk,version=e.version)
        return Response({"article":project(e),"editorial":metadata_response(row)})

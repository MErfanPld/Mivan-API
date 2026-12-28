"""Approved catalog hierarchy. Independent of legacy drinks without migrating historical content."""
from django.db.models import Q

CATALOG_MODULES=("CatalogGroups","CatalogSubgroups","CatalogBrands","CatalogProducts","CatalogSKUs","CatalogFields","CatalogDocuments")
CATALOG_PARENT_FIELDS={
 "CatalogGroups":{},"CatalogSubgroups":{"group":"CatalogGroups"},
 "CatalogBrands":{"group":"CatalogGroups","subgroup":"CatalogSubgroups"},
 "CatalogProducts":{"group":"CatalogGroups","subgroup":"CatalogSubgroups","brand":"CatalogBrands"},
 "CatalogSKUs":{"product":"CatalogProducts"},
 "CatalogFields":{},"CatalogDocuments":{"sku":"CatalogSKUs"},
}
COMMON={"slug","position","enabled","display","approved","description","media"}
PRODUCT_EXTRAS={"faq","whereToBuy","servingMedia","certificates","video"}
CATALOG_SCHEMAS={
 "CatalogGroups":COMMON,
 "CatalogSubgroups":COMMON|{"group"},
 "CatalogBrands":COMMON|{"group","subgroup","logo"},
 "CatalogProducts":COMMON|PRODUCT_EXTRAS|{"group","subgroup","brand","type","flavour","serving","allergens","warnings","storage","related","modules"},
 "CatalogSKUs":COMMON|PRODUCT_EXTRAS|{"product","variant","flavour","packaging","volume","features","nutrition","skuCode","servingSize","servingsPerContainer","ingredients","allergens","warnings","storage","shelfLife","country","serving","trade","specifications","barcode","caseBarcode","modules"},
 "CatalogFields":COMMON|{"unit"},
 "CatalogDocuments":{"slug","position","enabled","display","approved","sku","document","access"},
}
LOCALED={"description","type","flavour","serving","allergens","warnings","storage","shelfLife","country","variant","packaging"}
MODULE_FLAGS={"gallery","video","features","ingredients","nutrition","allergens","warnings","storage","serving","certifications","trade","downloads","enquiry","faq","related","specifications","whereToBuy"}


def validate_catalog(v):
    from .validation import (Invalid, Conflict, plain, localized, flag, number, slug,
                             mapping,array,required)
    f=v.f; module=v.module
    required(f,"slug")
    v.ensure("slug",slug); v.slug=f["slug"]
    f.setdefault("enabled",True); f.setdefault("approved",False);f.setdefault("display","auto")
    for k in ("enabled","approved"):v.ensure(k,flag)
    if f["display"] not in ("auto","show","hide"):
        raise Invalid("fields.display","Expected show, hide or auto.")
    for k in LOCALED & f.keys():v.ensure(k,localized,blank=True)
    for k in ("media","logo"):
        if k in f:v.ensure(k,v.media_list if k=="media" else v.media)
    records={}
    for key, target_module in CATALOG_PARENT_FIELDS[module].items():
        if key in ("group","product","sku"):required(f,key)
        if f.get(key):
            row=v.ref(target_module,f[key],"fields."+key)
            f[key]=str(row.pk);records[key]=row
        else:f.pop(key,None)
    for k in ("subgroup","brand"):
        if k in records and records[k].fields.get("group")!=f.get("group"):
            raise Invalid("fields."+k,"Parent belongs to another group.")
    if "brand" in records and records["brand"].fields.get("subgroup")!=f.get("subgroup"):
        raise Invalid("fields.brand","Brand belongs to another subgroup.")
    if module=="CatalogGroups":v.path="products/"+v.slug
    if module=="CatalogSubgroups":v.group=records["group"].slug;v.path="products/"+v.group+"/"+v.slug
    if module=="CatalogBrands":v.group=records["group"].slug;v.path=(records.get("subgroup") or records["group"]).path+"/brand/"+v.slug
    if module=="CatalogProducts":
        v.group=records["group"].slug;v.path=(records.get("brand") or records.get("subgroup") or records["group"]).path+"/product/"+v.slug
        if len(v.path)>255:raise Invalid("fields.slug","Catalog route is too long.")
        # Related item IDs are deliberately metadata-only links, not dependencies
        # (otherwise mutual relationships make publishing impossible). Validate existence.
        if "related" in f:
            from .validation import reference
            f["related"]=[str(reference("CatalogProducts",x,"fields.related").pk) for x in array(f["related"],"fields.related")]
    if module=="CatalogFields": v.ensure("unit",plain,blank=True,limit=40)
    if "modules" in f:
        obj=mapping(f["modules"],"fields.modules",MODULE_FLAGS)
        if any(value not in ("show","hide","auto") for value in obj.values()):
            raise Invalid("fields.modules","Expected show, hide or auto.")
        if any(obj.get(k)=="hide" for k in ("ingredients","nutrition","allergens","warnings")):
            raise Invalid("fields.modules","Required label information cannot be hidden.")
    if module in ("CatalogProducts","CatalogSKUs"):
        if "faq" in f:
            rows=[]
            for item in array(f["faq"],"fields.faq",limit=30):
                row=mapping(item,"fields.faq",{"question","answer"})
                if set(row)!={"question","answer"}:raise Invalid("fields.faq","Question and answer required.")
                rows.append({k:localized(row[k],"fields.faq."+k) for k in ("question","answer")})
            f["faq"]=rows
        if "whereToBuy" in f:
            from .validation import safe_contacts
            rows=[]
            for item in array(f["whereToBuy"],"fields.whereToBuy",limit=30):
                row=mapping(item,"fields.whereToBuy",{"label","url","approved"})
                if set(row)!={"label","url","approved"}:raise Invalid("fields.whereToBuy","Label, HTTPS URL and explicit approval required.")
                checked=safe_contacts([{"type":"website",**row}],"fields.whereToBuy")[0]
                checked.pop("type");rows.append(checked)
            f["whereToBuy"]=rows
        for key,mime in (("servingMedia","image/"),("video","video/mp4")):
            if key in f and f[key]:
                row=v.ref("Media",f[key],"fields."+key)
                if not str(row.fields.get("mime","")).startswith(mime):raise Invalid("fields."+key,"Uploaded media type does not match this field.")
                f[key]=str(row.pk)
            elif key in f:f.pop(key)
        if "certificates" in f:
            # Certificates have their own approval + verified public PDF checks.
            f["certificates"]=v.ref_list("Certificates",f["certificates"],"fields.certificates")
    if len(v.path)>255:raise Invalid("fields.slug","Catalog route is too long.")
    if module=="CatalogSKUs":
        v.group=records["product"].group
        for key in ("volume","servingSize","servingsPerContainer"):
            if f.get(key) is not None:v.ensure(key,number,minimum=.001,maximum=100000)
        if f.get("servingSize") and f.get("volume") and f["servingSize"]>f["volume"]:
            raise Invalid("fields.servingSize","Serving size cannot exceed pack volume.")
        if f.get("skuCode"):
            v.ensure("skuCode",plain,limit=100)
            from .models import Entry,PublishedEntry
            for qs in [Entry.objects.filter(module=module),PublishedEntry.objects.filter(module=module,is_live=True)]:
                qs=qs.exclude(pk=v.entry.pk) if v.entry and qs.model is Entry else qs.exclude(entry=v.entry) if v.entry else qs
                if qs.filter(fields__skuCode=f["skuCode"]).exists():raise Conflict("SKU code must be unique.","fields.skuCode")
        for k in ("barcode","caseBarcode"):
            if k in f:
                val=plain(f[k],"fields."+k,blank=True,limit=14)
                if val and (not val.isascii() or not val.isdigit() or len(val) not in (8,12,13,14) or sum(int(c)*(3 if i%2 else 1) for i,c in enumerate(reversed(val)))%10):
                    raise Invalid("fields."+k,"Enter a valid GTIN, including its check digit.")
        if "features" in f:f["features"]=[localized(x,"fields.features") for x in array(f["features"],"fields.features",limit=60)]
        for field in ("trade","nutrition","specifications"):
            if field not in f:continue
            rows=[]; identifiers=set()
            for item in array(f[field],"fields."+field,limit=100):
                prefix="fields."+field
                if field=="nutrition":
                    row=mapping(item,prefix,{"name","unit","per100","perServing","dailyValue"})
                    if not {"name","unit","per100","perServing"}<=set(row):
                        raise Invalid(prefix,"Name, unit, per 100 ml and per serving are required.")
                    row["name"]=localized(row["name"],prefix+".name")
                    row["unit"]=plain(row["unit"],prefix+".unit",limit=30)
                    for k in ("per100","perServing","dailyValue"):
                        if k in row:row[k]=number(row[k],prefix+"."+k,nullable=True)
                    if row["per100"] is None or row["perServing"] is None:
                        if v.publishing and f["enabled"] and f["display"]!="hide":raise Conflict("Verify nutrition before publishing.",prefix)
                    ident=(row["name"]["en"],row["unit"])
                elif field=="trade":
                    row=mapping(item,prefix,{"name","value"})
                    if set(row)!={"name","value"}:raise Invalid(prefix,"Name and value required.")
                    for k in row:row[k]=localized(row[k],prefix+"."+k)
                    ident=row["name"]["en"]
                else:
                    row=mapping(item,prefix,{"field","value"})
                    if set(row)!={"field","value"}:raise Invalid(prefix,"Field and localized value required.")
                    row["field"]=str(v.ref("CatalogFields",row["field"],prefix+".field").pk)
                    row["value"]=localized(row["value"],prefix+".value")
                    ident=row["field"]
                if ident in identifiers:raise Invalid(prefix,"Duplicate field.")
                identifiers.add(ident);rows.append(row)
            f[field]=rows
    if module=="CatalogDocuments":
        required(f,"document"); required(f,"access")
        if f["access"] not in ("public","restricted","hidden"):raise Invalid("fields.access","Invalid document access.")
        # Reference only uploaded files (UUIDs), not guessed public static paths.
        media=v.ref("Media",f["document"],"fields.document")
        if media.fields.get("mime")!="application/pdf":raise Invalid("fields.document","Verified PDF required.")
        f["document"]=str(media.pk)
        from .models import PublishedEntry
        if f["access"]!="public" and PublishedEntry.objects.filter(module="Media",entry_id=media.pk,is_live=True).exists():
            raise Conflict("Restricted and hidden documents cannot reuse publicly published media.","fields.document")
    return v


def validate_public_catalog(val,snaps):
    """Publication checks against live parent snapshots, never mutable parent drafts."""
    from .validation import Conflict
    f=val.f; module=val.module
    if not f.get("enabled") or f.get("display")=="hide":
        # Explicit hidden revisions preserve data and suppress descendants. No leaks
        # because result_list filters these rows including direct lookup.
        return
    if not f.get("approved"):raise Conflict("Explicit approval is required.","fields.approved")
    parents={key:next((s for s in snaps.values() if str(s.entry_id)==f.get(key)),None) for key in CATALOG_PARENT_FIELDS[module] if f.get(key)}
    for key in ("subgroup","brand"):
        if key in parents and parents[key].fields.get("group")!=f.get("group"):
            raise Conflict("Published parent belongs to another group.","fields."+key)
    if "brand" in parents and parents["brand"].fields.get("subgroup")!=f.get("subgroup"):
        raise Conflict("Published brand belongs to another subgroup.","fields.brand")
    if module in ("CatalogProducts","CatalogSKUs"):
        for key,mime in (("servingMedia","image/"),("video","video/mp4")):
            if f.get(key):
                media=next((x for x in snaps.values() if str(x.entry_id)==f[key]),None)
                if not media or not str(media.fields.get("mime","")).startswith(mime):raise Conflict("Verified published media required.","fields."+key)
        for cert_id in f.get("certificates",[]):
            cert=next((x for x in snaps.values() if str(x.entry_id)==cert_id),None)
            if not cert or not cert.fields.get("approved") or not cert.fields.get("pdf"):
                raise Conflict("Publish an approved verified certificate first.","fields.certificates")
    if module=="CatalogProducts" and not all(f.get("description",{}).get(l) for l in ("en","ar")):
        raise Conflict("Complete approved English and Arabic product description.","fields.description")
    if module=="CatalogSKUs":
        for key in ("skuCode","volume","servingSize","servingsPerContainer","packaging","ingredients","nutrition","country","allergens","warnings"):
            if not f.get(key):raise Conflict("Approved product label information required before SKU publication.","fields."+key)
        for key in ("packaging","ingredients","country","allergens","warnings"):
            if not all(f[key].get(l) for l in ("en","ar")):raise Conflict("Complete English and Arabic product label information.","fields."+key)
        # One authoritative SKU per actual product/variant/flavour/pack/volume
        # combination; compare immutable sibling snapshots, not pending drafts.
        from .models import PublishedEntry
        def signature(fields):
            return (fields.get("volume"),*(str((fields.get(k) or {}).get("en","")).strip().casefold() for k in ("variant","flavour","packaging")))
        siblings=PublishedEntry.objects.filter(module="CatalogSKUs",is_live=True,fields__product=f["product"])
        if val.entry:siblings=siblings.exclude(entry=val.entry)
        if any(signature(row.fields)==signature(f) for row in siblings if row.fields.get("enabled",True) and row.fields.get("display")!="hide"):
            raise Conflict("This SKU combination already exists.","fields.skuCode")


def visible_catalog_ids():
    """Compute visible catalog graph on immutable published records. Parent
    deactivation immediately hides children from all feeds, pagination and search."""
    from .models import PublishedEntry
    rows=list(PublishedEntry.objects.filter(module__in=CATALOG_MODULES,is_live=True).only("module","entry_id","fields"))
    pending={str(row.entry_id):row for row in rows if row.fields.get("approved") and row.fields.get("enabled",True) and row.fields.get("display")!="hide" and (row.module!="CatalogDocuments" or row.fields.get("access")=="public")}
    all_rows={str(r.entry_id):r for r in rows}
    visible=set()
    def valid_parent(row):
        f=row.fields
        for k in ("subgroup","brand"):
            if f.get(k) and f.get(k) in all_rows and all_rows[f[k]].fields.get("group")!=f.get("group"):return False
        if f.get("brand") and f["brand"] in all_rows and all_rows[f["brand"]].fields.get("subgroup")!=f.get("subgroup"):return False
        return True
    while pending:
        add={key for key,row in pending.items() if valid_parent(row) and all(not row.fields.get(parent) or row.fields[parent] in visible for parent in CATALOG_PARENT_FIELDS[row.module])}
        if not add:break
        visible.update(add)
        for key in add:pending.pop(key)
    return visible


def public_catalog_projection(fields, module, visible, approved_certificates=()):
    if module in ("CatalogProducts","CatalogSKUs"):
        flags=fields.get("modules",{})
        if "certificates" in fields:fields["certificates"]=[x for x in fields["certificates"] if x in approved_certificates]
        if "whereToBuy" in fields:fields["whereToBuy"]=[x for x in fields["whereToBuy"] if x.get("approved") is True]
        for flag,keys in {
            "gallery":("media",),"video":("video",),"features":("features",),
            "storage":("storage","shelfLife"),"serving":("serving","servingMedia"),
            "certifications":("certificates",),"trade":("trade",),"faq":("faq",),
            "related":("related",),"specifications":("specifications",),"whereToBuy":("whereToBuy",),
        }.items():
            if flags.get(flag)=="hide":
                for key in keys:fields.pop(key,None)

    if module=="CatalogProducts" and "related" in fields:
        fields["related"]=[x for x in fields["related"] if x in visible]
    if module=="CatalogSKUs" and "specifications" in fields:
        fields["specifications"]=[x for x in fields["specifications"] if x["field"] in visible]
    return fields

def restricted_catalog_documents():
    """Private published snapshots; no draft approvals grant qualified partners access."""
    from .models import PublishedEntry
    visible=visible_catalog_ids()
    return PublishedEntry.objects.filter(module="CatalogDocuments",is_live=True,fields__approved=True,fields__enabled=True,fields__access="restricted",fields__sku__in=visible).exclude(fields__display="hide")

def restricted_media_allowed(entry_id):
    return restricted_catalog_documents().filter(fields__document=str(entry_id)).exists()

"""Module-specific (and nested) allowlists for plain, bilingual editorial data."""
import copy
import html
import json
import math
import re
import uuid
from datetime import date
from urllib.parse import urlsplit
from django.core.validators import validate_email
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import APIException
from .models import PUBLIC_MODULES, Entry
from .locales import LOCALES, LEGACY_LOCALES, EXTRA_LOCALES


class Invalid(APIException):
    status_code = 400
    default_code = "invalid"
    def __init__(self, field, message):
        super().__init__({"detail": "Invalid fields.", "fields": {field: [message]}})


class Conflict(APIException):
    status_code = 409
    default_code = "conflict"
    def __init__(self, message, field=None):
        data = {"detail": message}
        if field:
            data["fields"] = {field: [message]}
        super().__init__(data)


# The explicit module schema is intentionally separate from the public projection.
# Operational settings, credentials, private records and arbitrary nested objects are not accepted.
SCHEMAS = {
    "Pages": {"path", "heading", "sections", "indexable"},
    "Sections": {"path", "page", "type", "blockType", "position", "body", "media", "cta", "ctaPath", "link", "heading"},
    "Menus": {"location", "links", "parent", "position"},
    "Settings": {"brand", "logo", "labels", "links", "contacts", "social"},
    "Videos": {"id", "art", "position", "desktop", "mobile", "poster", "mobilePoster", "en", "ar", "fr", "ru", "heading", "cta", "destination", "link", "page"},
    "Banners": {"path", "page", "position", "media", "copy", "heading", "body", "cta", "link"},
    "Sliders": {"path", "page", "position", "media", "copy", "heading", "body", "cta", "link"},
    "Categories": {"slug", "description", "image", "media", "position"},
    "Products": {"slug", "group", "asset", "n", "sub", "desc", "pack", "packs", "color", "media", "i", "position"},
    "Flavors": {"product", "name", "position", "description"},
    "Packaging": {"product", "name", "position", "size", "unit", "verified", "media"},
    "Specifications": {"product", "pack", "ingredients", "nutrition", "servingBasis", "verified"},
    "Factory": {"path", "page", "stages", "body", "media", "position"},
    "Production": {"path", "page", "stages", "body", "media", "position"},
    "Certificates": {"issuer", "validUntil", "validFrom", "product", "products", "factory", "language", "approved", "pdf"},
    "Catalogs": {"language", "products", "factory", "approved", "pdf"},
    "Articles": {"slug", "image", "publishedAt", "publicationDate", "en", "ar", "fr", "ru", "link", "author", "media"},
    "Media": {"mediaId", "storageKey", "mime", "bytes", "width", "height", "duration", "alt", "derivatives", "credit", "source", "verified", "checksum"},
    "SEO": {"path", "title", "description", "canonical", "canonicalPath", "socialImage", "indexable", "robots"},
}
from .catalog import CATALOG_SCHEMAS, validate_catalog
SCHEMAS.update(CATALOG_SCHEMAS)

MEDIA_META = {"mediaId", "storageKey", "mime", "bytes", "width", "height", "duration", "derivatives", "verified", "checksum"}
FIXED_MENU_SHELLS={"products","manufacturing-technology","quality-certifications","news","cookie-settings","privacy","terms","cookies"}
LABELS = {
    "menu", "close", "drinks", "story", "articles", "trade", "contact", "explore", "all", "language",
    "preview", "other", "home", "back", "readMore", "previous", "next", "discover", "collection",
}
PATH_RE = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*(?:/[a-z0-9]+(?:[-_][a-z0-9]+)*)*\Z")
SLUG_RE = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*\Z")
MEDIA_RE = re.compile(r"/media/[A-Za-z0-9][A-Za-z0-9._/-]*\Z")
API_MEDIA_RE = re.compile(r"/api/v1/media/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/\Z")
DANGEROUS_RE = re.compile(r"<\s*[/!]?[A-Za-z]|(?:^|\s)(?:javascript|vbscript|data)\s*:", re.I)
CTL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def plain(value, field, *, blank=False, limit=20000):
    if not isinstance(value, str):
        raise Invalid(field, "Expected text.")
    value = value.strip()
    if (not blank and not value) or len(value) > limit:
        raise Invalid(field, f"Expected {'at most' if blank else '1 to'} {limit} characters.")
    decoded = value
    for _ in range(3):
        decoded = html.unescape(decoded)
    if CTL_RE.search(value) or DANGEROUS_RE.search(decoded) or "<!--" in decoded or "<?" in decoded:
        raise Invalid(field, "Only plain text is allowed; HTML or executable URLs are not permitted.")
    return value


def mapping(value, field, allowed=None):
    if not isinstance(value, dict):
        raise Invalid(field, "Expected an object.")
    if allowed is not None and set(value) - set(allowed):
        raise Invalid(field, "Unsupported property: " + sorted(set(value) - set(allowed))[0])
    return value.copy()


def localized(value, field, blank=False):
    obj = mapping(value, field, LOCALES)
    if not set(LEGACY_LOCALES) <= set(obj):
        raise Invalid(field, "English and Arabic translations are required; French/Russian are optional for existing content.")
    return {l: plain(obj[l], f"{field}.{l}", blank=blank or l in EXTRA_LOCALES) for l in LOCALES if l in obj}


def locale(value, field):
    if value not in LOCALES:
        raise Invalid(field, "Expected en, ar, fr or ru.")
    return value


def path_value(value, field, blank=True):
    value = plain(value, field, blank=blank, limit=255)
    if value.startswith("/") and not value.startswith("//"):
        value = value[1:]
    if value.endswith("/"):
        value = value[:-1]
    if value and (not PATH_RE.fullmatch(value) or value.split("/")[0] in {"api","admin","dashboard","media","static",*LOCALES}):
        raise Invalid(field, "Use a safe internal relative page path.")
    if not blank and not value:
        raise Invalid(field, "A path is required.")
    return value


def slug(value, field):
    value = plain(value, field, limit=128)
    if not SLUG_RE.fullmatch(value):
        raise Invalid(field, "Use a lower-case URL slug.")
    return value


def asset_value(value, field="asset", *, blank=True, filename=False):
    value = plain(value, field, blank=blank, limit=512)
    if not value:
        return value
    if filename and not value.startswith("/"):
        value = "/media/" + value
    if not API_MEDIA_RE.fullmatch(value) and not MEDIA_RE.fullmatch(value):
        raise Invalid(field, "Expected an internal media path.")
    if any(s in (".", "..", "") for s in value.split("/")[1:] if s != "" or not value.endswith("/")):
        raise Invalid(field, "Invalid media path.")
    if "//" in value or any(s in (".", "..") for s in value.split("/")):
        raise Invalid(field, "Invalid media path.")
    return value


def number(value, field, *, integer=False, minimum=0, maximum=1_000_000_000, nullable=False):
    if nullable and value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Invalid(field, "Expected a number.")
    if (integer and not isinstance(value, int)) or not minimum <= value <= maximum or not math.isfinite(value):
        raise Invalid(field, "Number out of range.")
    return value


def flag(value, field):
    if not isinstance(value, bool):
        raise Invalid(field, "Expected true or false.")
    return value


def date_value(value, field, blank=True):
    val = plain(value, field, blank=blank, limit=10)
    if not val:
        return val
    try:
        if date.fromisoformat(val).isoformat() != val:
            raise ValueError()
    except ValueError:
        raise Invalid(field, "Use YYYY-MM-DD.") from None
    return val


def array(value, field, *, limit=100):
    if not isinstance(value, list) or len(value) > limit:
        raise Invalid(field, f"Expected a list of up to {limit} items.")
    return value


def required(obj, key, *, present=False):
    if key not in obj or (not present and obj[key] in ("", None)):
        raise Invalid("fields." + key, "This field is required.")


def safe_tree(value, field="fields", depth=0):
    """Protect the parser, including nested data prior to schema dispatch."""
    if depth > 12:
        raise Invalid(field, "Content nesting is too deep.")
    if isinstance(value, dict):
        if len(value) > 150:
            raise Invalid(field, "Too many properties.")
        if any(not isinstance(k, str) or len(k) > 90 or k in {"__proto__", "prototype", "constructor"} for k in value):
            raise Invalid(field, "Unsupported property name.")
        return {k: safe_tree(v, field + "." + k, depth+1) for k, v in value.items()}
    if isinstance(value, list):
        return [safe_tree(v, field, depth+1) for v in array(value, field, limit=200)]
    if isinstance(value, str):
        return plain(value, field, blank=True)
    if isinstance(value, float) and not math.isfinite(value):
        raise Invalid(field, "Finite values only.")
    if value is None or isinstance(value, (int, float, bool)):
        return value
    raise Invalid(field, "Unsupported data type.")


def reference(module, value, field, *, by="slug", empty=False):
    if empty and value in ("", None):
        return None
    if not isinstance(value, str):
        raise Invalid(field, "Expected a stable reference ID.")
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError):
        parsed = None
    qs = Entry.objects.filter(module=module)
    if parsed:
        target = qs.filter(pk=parsed).first()
    else:
        key = path_value(value, field) if by == "path" else slug(value, field)
        target = qs.filter(**{by: key}).first()
    if target is None:
        raise Invalid(field, f"Referenced {module} record does not exist.")
    return target


def safe_contacts(value, field):
    result = []
    for item in array(value, field, limit=30):
        obj = mapping(item, field, {"type", "url", "label", "approved"})
        if not {"type", "url", "approved"} <= set(obj):
            raise Invalid(field, "Contact requires type, URL and approval.")
        if obj["type"] not in ("website","email","phone","instagram","facebook","linkedin","youtube","whatsapp","x","tiktok"):
            raise Invalid(field, "Unsupported contact channel.")
        val = plain(obj["url"], field + ".url", limit=400)
        kind = obj["type"]
        if kind == "email":
            if not val.startswith("mailto:"):
                raise Invalid(field, "Email must use mailto:.")
            try:
                validate_email(val[7:])
            except DjangoValidationError:
                raise Invalid(field, "Invalid email.") from None
        elif kind == "phone":
            if not re.fullmatch(r"tel:\+?[0-9]{6,20}", val):
                raise Invalid(field, "Invalid phone URL.")
        else:
            try:
                split=urlsplit(val)
                hostname=split.hostname
                port=split.port
            except ValueError:
                raise Invalid(field,"Invalid HTTPS URL.") from None
            if split.scheme != "https" or not hostname or split.username or split.password or "\\" in val or any(ch.isspace() for ch in val):
                raise Invalid(field, "Use an approved HTTPS URL.")
        obj["url"] = val
        flag(obj["approved"], field + ".approved")
        if "label" in obj:
            obj["label"] = localized(obj["label"], field + ".label")
        result.append(obj)
    return result


class Validator:
    def __init__(self, module, fields, asset, *, publishing=False, entry=None):
        self.module, self.f, self.asset = module, fields, asset
        self.publishing, self.entry = publishing, entry
        self.refs = set()
        self.path = self.slug = self.group = ""
        if module not in SCHEMAS:
            raise Invalid("module", "Unsupported module.")
        try:
            if len(json.dumps(fields, allow_nan=False, ensure_ascii=False)) > 180000:
                raise Invalid("fields", "Entry is too large.")
        except (ValueError, TypeError):
            raise Invalid("fields", "Invalid JSON object.") from None
        self.f = mapping(safe_tree(fields), "fields", SCHEMAS[module])
        self.asset = asset_value(asset)

    def ref(self, module, value, field, *, by="slug", empty=False):
        target = reference(module, value, field, by=by, empty=empty)
        if target:
            # Publication must use an active immutable snapshot, not an edited draft.
            self.refs.add((target.pk, field))
        return target

    def ensure(self, key, fn, **kw):
        if key in self.f:
            self.f[key] = fn(self.f[key], "fields." + key, **kw)

    def media(self, value, field, *, empty=True, filename=False):
        if empty and value in ("", None):
            return ""
        if isinstance(value,str) and not value.startswith("/"):
            try:
                uuid.UUID(value)
                is_reference=True
            except ValueError:
                is_reference=not filename
            if is_reference:
                target=self.ref("Media",value,field)
                return str(target.pk)
        val = asset_value(value, field, blank=empty, filename=filename)
        if API_MEDIA_RE.fullmatch(val):
            target = Entry.objects.filter(module="Media", asset=val).first()
            if target:
                self.refs.add((target.pk, field))
            else:
                raise Invalid(field, "Uploaded media does not exist.")
        elif self.publishing and val:
            raise Conflict("Legacy media must be imported and verified before publication.", field)
        return val

    def route(self, value, field, *, blank=True):
        p = path_value(value, field, blank=blank)
        if not self.entry or self.module != "Pages" or p != self.entry.path:
            self.ref("Pages", p, field, by="path")
        return p

    def page(self, *, default=None):
        f = self.f
        page = None
        if "page" in f and f["page"]:
            page = self.ref("Pages", f["page"], "fields.page", by="path")
        if "path" in f or default is not None:
            p = path_value(f.get("path", default), "fields.path")
            path_page = self.ref("Pages", p, "fields.path", by="path")
            if page and page.pk != path_page.pk:
                raise Invalid("fields.page", "Page and path must refer to the same entry.")
            page = path_page
        if not page:
            raise Invalid("fields.path", "A parent page or path is required.")
        f["page"], f["path"], self.path = str(page.pk), page.path, page.path
        return page

    def media_list(self, value, field):
        return [self.media(item, field) for item in array(value, field)]

    def ref_list(self, module, value, field, by="slug"):
        result = [str(self.ref(module, item, field, by=by).pk) for item in array(value, field)]
        if len(result) != len(set(result)):
            raise Invalid(field, "Duplicate references.")
        return result

    def links(self, value, field):
        result = []
        for item in array(value, field):
            if isinstance(item, str):
                p=path_value(item,field)
                result.append(p if self.module=="Menus" and p in FIXED_MENU_SHELLS else self.route(item, field))
            else:
                obj = mapping(item, field, {"path", "page", "product", "label", "position", "enabled"})
                keys = [k for k in ("path","page","product") if k in obj]
                if len(keys) != 1:
                    raise Invalid(field, "Each link requires one page path, page ID, or product ID.")
                key = keys[0]
                obj[key] = (path_value(obj[key],field) if self.module=="Menus" and path_value(obj[key],field) in FIXED_MENU_SHELLS else self.route(obj[key], field)) if key == "path" else str(self.ref("Pages" if key=="page" else "Products", obj[key], field, by="path" if key=="page" else "slug").pk)
                if "enabled" in obj:
                    obj["enabled"]=flag(obj["enabled"],field+".enabled")
                if "label" in obj:
                    obj["label"] = localized(obj["label"], field + ".label")
                if "position" in obj:
                    obj["position"] = number(obj["position"], field + ".position", integer=True)
                result.append(obj)
        return result

    def stages(self, value, field):
        result = []
        for item in array(value, field):
            if isinstance(item, str):
                result.append(str(self.ref("Production", item, field).pk))
            else:
                obj = mapping(item, field, {"title","heading","body","media","position"})
                if not "body" in obj:
                    raise Invalid(field, "Stage body required.")
                for k in ("title", "heading", "body"):
                    if k in obj:
                        obj[k] = localized(obj[k], field+"."+k)
                if "media" in obj:
                    obj["media"] = self.media(obj["media"], field + ".media")
                if "position" in obj:
                    obj["position"] = number(obj["position"], field+".position", integer=True)
                result.append(obj)
        return result

    def validate(self):
        f, module = self.f, self.module
        # Asset metadata and public image/video/PDF paths are validated separately.
        if self.asset and module != "Media":
            self.asset = self.media(self.asset, "asset")
        if "position" in f:
            self.ensure("position", number, integer=True, maximum=100000)
        if module in CATALOG_SCHEMAS:
            return validate_catalog(self)
        if module == "Pages":
            required(f,"path",present=True)
            self.ensure("path",path_value)
            self.path = f["path"]
            self.ensure("heading",localized)
            self.ensure("indexable",flag)
            f["sections"] = self.ref_list("Sections", f.get("sections",[]),"fields.sections")
            # A section belongs to one page; do not attach arbitrary modules/pages.
            for sid in f["sections"]:
                section = Entry.objects.get(pk=sid)
                if section.path != self.path:
                    raise Invalid("fields.sections","Section belongs to another page.")
        elif module == "Sections":
            self.page()
            for k in ("type","blockType"):
                self.ensure(k,slug)
            for k in ("body","heading"):
                self.ensure(k,localized)
            self.ensure("media",self.media)
            self.ensure("cta",localized)
            for k in ("link","ctaPath"):
                self.ensure(k,self.route)
        elif module in ("Banners","Sliders"):
            self.page()
            self.ensure("media",self.media)
            for k in ("copy","heading","body","cta"):
                self.ensure(k,localized)
            self.ensure("link",self.route)
        elif module == "Menus":
            required(f,"location")
            if f["location"] not in ("header","footer"):
                raise Invalid("fields.location","Expected header or footer.")
            self.ensure("links",self.links)
            f.setdefault("links",[])
            if f.get("parent"):
                parent = self.ref("Menus",f["parent"],"fields.parent")
                f["parent"] = str(parent.pk)
                if self.entry and parent.pk == self.entry.pk:
                    raise Invalid("fields.parent","Menu cannot be its own parent.")
                visited = {self.entry.pk} if self.entry else set()
                while parent:
                    if parent.pk in visited:
                        raise Invalid("fields.parent","Menu cycle is not allowed.")
                    visited.add(parent.pk)
                    if parent.fields.get("location") != f["location"]:
                        raise Invalid("fields.parent","Menu parent must use same location.")
                    pid = parent.fields.get("parent")
                    parent = Entry.objects.filter(pk=pid,module="Menus").first() if pid else None
            self.slug = f["location"]  # Roots and children may share a location.
        elif module == "Settings":
            self.slug = "site"
            self.ensure("brand",localized)
            self.ensure("logo",self.media)
            if "labels" in f:
                labels = mapping(f["labels"],"fields.labels",LOCALES)
                if not set(LEGACY_LOCALES)<=set(labels):
                    raise Invalid("fields.labels","English and Arabic labels are required.")
                clean={l:{k:plain(v,f"fields.labels.{l}.{k}",limit=200,blank=l in EXTRA_LOCALES)
                          for k,v in mapping(labels[l],f"fields.labels.{l}",LABELS).items()} for l in LOCALES if l in labels}
                if clean["en"].keys()!=clean["ar"].keys() or any(
                    not clean[l].keys()<=clean["en"].keys() for l in EXTRA_LOCALES if l in clean):
                    raise Invalid("fields.labels","Label keys must match the English/Arabic labels.")
                f["labels"]=clean
            for k in ("contacts","social","links"):
                self.ensure(k,safe_contacts)
                if self.publishing and any(not item["approved"] for item in f.get(k,[])):
                    raise Conflict("Only explicitly approved contact channels can be published.","fields."+k)
        elif module == "Videos":
            for k in ("id","destination","link"):
                self.ensure(k,self.route)
            self.ensure("art",slug)
            if "page" in f:
                target=self.ref("Pages",f["page"],"fields.page",by="path")
                f["page"]=str(target.pk)
                self.path=target.path
            for k in ("desktop","mobile","poster","mobilePoster"):
                self.ensure(k,self.media)
            for k in ("heading","cta"):
                self.ensure(k,localized)
            for l in LOCALES:
                if l in f:
                    values=array(f[l],"fields."+l,limit=3)
                    if len(values)!=3:
                        raise Invalid("fields."+l,"Expected caption, heading and CTA.")
                    f[l]=[plain(x,"fields."+l,blank=l in EXTRA_LOCALES) for x in values]
            if set(f)&set(LOCALES) and not set(LEGACY_LOCALES)<=set(f):
                raise Invalid("fields.en","English and Arabic are required for localized video copy.")
        elif module == "Categories":
            required(f,"slug")
            self.ensure("slug",slug)
            self.slug=f["slug"]
            self.path="drinks/"+self.slug
            self.ensure("description",localized)
            self.ensure("image",self.media,filename=True)
            self.ensure("media",self.media_list)
        elif module == "Products":
            required(f,"slug"); required(f,"group")
            self.ensure("slug",slug)
            self.slug=f["slug"]
            target=self.ref("Categories",f["group"],"fields.group")
            f["group"],self.group=str(target.pk),target.slug
            self.path="drinks/"+self.group+"/"+self.slug
            if len(self.path)>255:raise Invalid("fields.slug","Combined group and product path is too long.")
            for k in ("n","sub","desc","pack"):
                self.ensure(k,localized)
            self.ensure("packs",lambda v,k:self.ref_list("Packaging",v,k))
            for pkg in f.get("packs",[]):
                if not self.entry or Entry.objects.get(pk=pkg).fields.get("product")!=str(self.entry.pk):
                    raise Invalid("fields.packs","Packaging belongs to another product.")
            self.ensure("media",self.media_list)
            self.ensure("asset",slug)  # legacy source asset identifier, never served as a path
            self.ensure("i",number,integer=True)
            if "color" in f and not (isinstance(f["color"],str) and re.fullmatch(r"#[0-9A-Fa-f]{6}",f["color"])):
                raise Invalid("fields.color","Expected a six-digit hex color.")
        elif module in ("Flavors","Packaging","Specifications"):
            required(f,"product")
            target=self.ref("Products",f["product"],"fields.product")
            f["product"]=str(target.pk)
            self.ensure("name",localized)
            self.ensure("description",localized)
            if module=="Packaging":
                self.ensure("verified",flag)
                if f.get("size") in ("", None): f["size"]=None
                else:self.ensure("size",number,minimum=0.000001,maximum=1e9)
                self.ensure("unit",plain,blank=True,limit=40)
                self.ensure("media",self.media_list)
                if f.get("size") is not None and not f.get("unit"):
                    raise Invalid("fields.unit","A unit is required when size is supplied.")
                if self.publishing and f.get("size") is not None and not f.get("verified"):
                    raise Conflict("Packaging size must be verified before publication.","fields.verified")
            elif module=="Specifications":
                if f.get("pack"):
                    pkg=self.ref("Packaging",f["pack"],"fields.pack")
                    if pkg.fields.get("product")!=str(target.pk):
                        raise Invalid("fields.pack","Packaging belongs to another product.")
                    f["pack"]=str(pkg.pk)
                self.ensure("verified",flag)
                f.setdefault("nutrition",None);f.setdefault("ingredients",None)
                if f["ingredients"] is not None:
                    f["ingredients"]=localized(f["ingredients"],"fields.ingredients")
                if f["nutrition"] is not None:
                    if isinstance(f["nutrition"],dict):
                        obj=mapping(f["nutrition"],"fields.nutrition",{"servingBasis","nutrients"})
                        if not {"servingBasis","nutrients"}<=set(obj):
                            raise Invalid("fields.nutrition","Serving basis and nutrients required.")
                        obj["servingBasis"]=self.serving(obj["servingBasis"],"fields.nutrition.servingBasis")
                        obj["nutrients"]=self.nutrients(obj["nutrients"],"fields.nutrition.nutrients")
                        f["nutrition"]=obj
                    else:
                        f["nutrition"]=self.nutrients(f["nutrition"],"fields.nutrition")
                        if "servingBasis" not in f:
                            raise Invalid("fields.servingBasis","Nutrition requires serving basis.")
                self.ensure("servingBasis",self.serving)
                if self.publishing and (f["nutrition"] is not None or f["ingredients"] is not None) and not f.get("verified"):
                    raise Conflict("Ingredients/nutrition must be verified before publication.","fields.verified")
        elif module in ("Factory","Production"):
            self.page(default="production")
            self.ensure("stages",self.stages)
            self.ensure("body",localized)
            self.ensure("media",self.media_list)
        elif module in ("Certificates","Catalogs"):
            self.ensure("language",locale)
            self.ensure("approved",flag)
            self.ensure("issuer",plain,blank=True)
            for k in ("validFrom","validUntil"): self.ensure(k,date_value)
            if f.get("validFrom") and f.get("validUntil") and f["validFrom"] > f["validUntil"]:
                raise Invalid("fields.validUntil","Validity dates are reversed.")
            if f.get("product"):
                f["product"]=str(self.ref("Products",f["product"],"fields.product").pk)
            self.ensure("products",lambda v,k:self.ref_list("Products",v,k))
            if f.get("factory"):
                f["factory"]=str(self.ref("Factory",f["factory"],"fields.factory").pk)
            self.ensure("pdf",self.media)
        elif module=="Articles":
            required(f,"slug")
            self.ensure("slug",slug)
            self.slug=f["slug"]
            self.path="articles/"+self.slug
            self.ensure("image",self.media,filename=True)
            self.ensure("media",self.media_list)
            self.ensure("link",self.route)
            self.ensure("author",localized)
            for k in ("publishedAt","publicationDate"): self.ensure(k,date_value)
            for l in LOCALES:
                if l in f:
                    f[l]=self.article(f[l],"fields."+l,blank=l in EXTRA_LOCALES)
            if set(f)&set(LOCALES) and not set(LEGACY_LOCALES)<=set(f):
                raise Invalid("fields.en","English and Arabic are required for localized articles.")
        elif module=="Media":
            self.media_fields()
        elif module=="SEO":
            required(f,"path",present=True)
            self.ensure("path",path_value)
            self.path=f["path"]
            self.ref("Pages",self.path,"fields.path",by="path")
            self.ensure("title",localized)
            self.ensure("description",localized,blank=True)
            for k in ("canonical","canonicalPath"): self.ensure(k,self.route)
            self.ensure("socialImage",self.media,filename=True)
            self.ensure("indexable",flag)
            if "robots" in f:
                obj=mapping(f["robots"],"fields.robots",{"index","follow"})
                f["robots"]={k:flag(v,"fields.robots."+k) for k,v in obj.items()}
        return self

    def serving(self,value,field):
        obj=mapping(value,field,{"value","unit"})
        if set(obj)!={"value","unit"}:
            raise Invalid(field,"Serving basis requires value and unit.")
        return {"value":number(obj["value"],field+".value",minimum=0.000001),"unit":plain(obj["unit"],field+".unit",limit=40)}

    def nutrients(self,value,field):
        result=[]
        for item in array(value,field):
            obj=mapping(item,field,{"name","value","unit"})
            if set(obj)!={"name","value","unit"}:
                raise Invalid(field,"Each nutrient requires name, value and unit.")
            obj["name"]=localized(obj["name"],field+".name") if isinstance(obj["name"],dict) else plain(obj["name"],field+".name",limit=100)
            obj["value"]=number(obj["value"],field+".value")
            obj["unit"]=plain(obj["unit"],field+".unit",limit=40)
            result.append(obj)
        return result

    def article(self,value,field,blank=False):
        obj=mapping(value,field,{"topic","title","intro","sections"})
        for k in ("topic","title","intro"):
            if k in obj:obj[k]=plain(obj[k],field+"."+k,blank=blank)
        items=[]
        for pair in array(obj.get("sections",[]),field+".sections"):
            if not isinstance(pair,list) or len(pair)!=2:
                raise Invalid(field+".sections","Expected ordered heading/body pairs.")
            items.append([plain(pair[0],field+".sections",blank=blank),plain(pair[1],field+".sections",blank=blank)])
        obj["sections"]=items
        return obj

    def media_fields(self):
        for k in ("storageKey","mime","credit","source"):self.ensure(k,plain,blank=True,limit=512)
        if "mediaId" in self.f:
            try:self.f["mediaId"]=str(uuid.UUID(self.f["mediaId"]))
            except (ValueError,TypeError,AttributeError):raise Invalid("fields.mediaId","Expected UUID.") from None
        for k in ("bytes","width","height"):
            self.ensure(k,number,integer=True,minimum=1,nullable=True)
        self.ensure("duration",number,nullable=True,minimum=0)
        self.ensure("alt",localized)
        self.ensure("verified",flag)
        if "checksum" in self.f and not (isinstance(self.f["checksum"],str) and re.fullmatch("[0-9a-f]{64}",self.f["checksum"])):
            raise Invalid("fields.checksum","Expected SHA256 checksum.")
        if "derivatives" in self.f:
            ds=self.f["derivatives"]
            def derivative(x):
                value=asset_value(x,"fields.derivatives",blank=False)
                if value==self.asset:return value
                return self.media(value,"fields.derivatives",empty=False)
            if isinstance(ds,list):
                self.f["derivatives"]=[derivative(x) for x in array(ds,"fields.derivatives")]
            else:
                self.f["derivatives"]={slug(k,"fields.derivatives"):derivative(v) for k,v in mapping(ds,"fields.derivatives").items()}

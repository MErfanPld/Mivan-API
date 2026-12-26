"""One language contract for editorial content, independent of UI locale."""
import copy

LOCALES=("en","ar","fr","ru")
LEGACY_LOCALES=("en","ar")
EXTRA_LOCALES=("fr","ru")

def is_translation_map(value):
    return isinstance(value,dict) and set(LEGACY_LOCALES)<=set(value)<=set(LOCALES)

def _blank_shape(value):
    if isinstance(value,str):return ""
    if isinstance(value,dict):return {key:_blank_shape(val) for key,val in value.items()}
    if isinstance(value,list):return []
    return None

def _expanded(value):
    if isinstance(value,list):
        return [_expanded(v) for v in value]
    if not isinstance(value,dict):
        return value
    obj={k:_expanded(v) for k,v in value.items()}
    if is_translation_map(obj):
        for lang in EXTRA_LOCALES:
            obj.setdefault(lang,_blank_shape(obj["en"]))
            if isinstance(obj["en"],dict) and isinstance(obj[lang],dict):
                # Settings labels preserve the union of keys without inventing
                # text. The user-facing client chooses EN fallback explicitly.
                for key,val in obj["en"].items():
                    obj[lang].setdefault(key,_blank_shape(val))
    return obj

def expanded_fields(module, fields):
    """Expand only known locale maps; never copy English into missing locale."""
    obj=_expanded(copy.deepcopy(fields))
    if module=="Videos" and "en" in obj and "ar" in obj:
        for lang in EXTRA_LOCALES:
            if lang not in fields:
                obj[lang]=["","",""]
    if module=="Articles" and "en" in obj and "ar" in obj:
        for lang in EXTRA_LOCALES:
            defaults={"topic":"","title":"","intro":"","sections":[]}
            obj[lang]={**defaults,**obj.get(lang,{})}
    return obj

def _identity(item):
    if not isinstance(item,dict):
        return None
    # Match stable item references, not array offsets (which may have changed).
    for key in ("path","page","product","position","url","name"):
        value=item.get(key)
        if isinstance(value,dict): value=value.get("en")
        if isinstance(value,(str,int)) and not isinstance(value,bool):
            return key,value
    return None

def preserve_omitted_translations(new, old, module=None):
    """Legacy full-field PATCH may omit FR/RU. Preserve only translations of
    still-present fields/items, not removed content or unrelated list rows.
    Explicit empty FR/RU values remain a deliberate clear.
    """
    if isinstance(new,dict) and isinstance(old,dict):
        out={k:preserve_omitted_translations(v,old[k]) if k in old else copy.deepcopy(v) for k,v in new.items()}
        if is_translation_map(new) and is_translation_map(old) or (
            module in ("Articles","Videos") and set(LEGACY_LOCALES)<=set(new) and set(LEGACY_LOCALES)<=set(old)
        ):
            for lang in EXTRA_LOCALES:
                if lang not in out and lang in old:
                    value=old[lang]
                    if is_translation_map(new) and isinstance(new["en"],dict) and isinstance(value,dict):
                        value={k:v for k,v in value.items() if k in new["en"]}
                    out[lang]=copy.deepcopy(value)
        return out
    if isinstance(new,list) and isinstance(old,list):
        out=[]
        for item in new:
            ident=_identity(item)
            candidates=[v for v in old if ident is not None and _identity(v)==ident]
            out.append(preserve_omitted_translations(item,candidates[0]) if len(candidates)==1 else copy.deepcopy(item))
        return out
    return copy.deepcopy(new)

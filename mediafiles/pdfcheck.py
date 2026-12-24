"""Conservative PDF validation in a bounded subprocess; no output, no networking."""
import sys


def main():
    try:
        # Put a cap on compressed object streams or pathological PDF graphs.
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (500 * 1024**2, 500 * 1024**2))
            resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
        except (ImportError, OSError, ValueError):
            pass
        from pypdf import PdfReader
        from pypdf.generic import IndirectObject, DictionaryObject, ArrayObject
        path = sys.argv[1]
        with open(path, "rb") as f:
            if not f.read(9).startswith(b"%PDF-"):
                return 1
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 2048))
            if not f.read().rstrip().endswith(b"%%EOF"):
                return 1
            f.seek(0)
            reader = PdfReader(f, strict=True)
            if reader.is_encrypted or not 1 <= len(reader.pages) <= 500:
                return 1
            forbidden_keys = {
                "/AA", "/JS", "/JavaScript", "/OpenAction", "/AcroForm", "/XFA",
                "/EmbeddedFiles", "/EmbeddedFile", "/EF", "/RichMedia", "/RichMediaContent",
                "/3D", "/3DD", "/Movie", "/Sound", "/Launch", "/SubmitForm", "/ImportData",
                "/GoToE", "/GoToR", "/URI", "/FileAttachment", "/FS", "/Collection",
            }
            forbidden_types = {
                "/JavaScript", "/Launch", "/SubmitForm", "/ImportData", "/GoToE",
                "/GoToR", "/URI", "/RichMedia", "/3D", "/Movie", "/Sound", "/Rendition",
                "/FileAttachment", "/Filespec", "/EmbeddedFile", "/Screen", "/Named",
            }
            queue = [reader.trailer]
            # Inspect every referenced and indexed object, not just pages and catalog.
            for gen, offsets in reader.xref.items():
                queue.extend(IndirectObject(k, gen, reader) for k in offsets if k != 0)
                if len(queue) > 50000:
                    return 1
            queue.extend(IndirectObject(k, 0, reader) for k in reader.xref_objStm)
            seen_refs, seen_objects = set(), {}
            count = 0
            while queue:
                obj = queue.pop()
                count += 1
                if count > 100000:
                    return 1
                if isinstance(obj, IndirectObject):
                    key = (obj.idnum, obj.generation)
                    if key not in seen_refs:
                        seen_refs.add(key)
                        queue.append(obj.get_object())
                    continue
                if isinstance(obj, (DictionaryObject, ArrayObject)):
                    key = id(obj)
                    if key in seen_objects:
                        continue
                    seen_objects[key] = obj
                if isinstance(obj, DictionaryObject):
                    if any(str(key) in forbidden_keys for key in obj.keys()):
                        return 1
                    if any(k in obj and str(obj[k]) in forbidden_types for k in ("/S", "/Subtype", "/Type")):
                        return 1
                    queue.extend(obj.values())
                elif isinstance(obj, ArrayObject):
                    queue.extend(obj)
            return 0
    except Exception:
        return 1


if __name__ == "__main__":
    sys.exit(main())

# Approved company profile (27 December 2026)

The company supplied the English and Arabic story/profile PDFs, and the About Us
menu brief. The fixture contains that text plus French and Russian translations.
The factory address is supplied; the head office address, phone numbers, exact
map pins, legal policies, product specifications and actual factory photographs
are not supplied and must not be invented. The four named department email
addresses remain drafts unless separately confirmed.

The same content is bundled in Mivan-Frontend for a resilient editorial
fallback. Publish the CMS records so subsequent editorial edits use the API.

Use the existing production environment and database credentials; take the
normal PostgreSQL/media backup first. No schema migration is required.
```bash
python manage.py apply_mivan_company_profile
python manage.py apply_mivan_company_profile --apply
# Only after final email address approval:
python manage.py apply_mivan_company_profile --apply --confirm-contact-emails
```

The first invocation is an actual transaction rolled back after validation.
The command updates only the five company pages, their SEO entries,
associated menu roots and the four department contact records. Existing sections
are retained and detached from the replaced pages, not deleted. Existing
unrelated draft sections, products, media, accounts and other operational data
remain untouched. If the editor has pending unrelated changes on a live
target record, the entire operation rolls back. Menu drafts with unpublished
destinations are left as drafts; the frontend About Us panel already has the
five approved routes. Verified CMS media references are preserved.

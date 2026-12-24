# MIVAN content initialization (draft only)

The source snapshot is extracted from the sibling MErfanPld/Mivan-Frontend
checkout by scripts/export_frontend_seed.mjs. It uses the actual product,
article, editorial and route records rather than generated company claims.
The fixture is a custom manifest, **not** a loaddata fixture. It carries the
frontend checkout commit and tree hash and the 28 existing language-neutral routes (both EN/AR)
and content records.

## Run locally

    python manage.py migrate
    python manage.py import_mivan_seed --dry-run
    python manage.py import_mivan_seed
    python manage.py import_mivan_seed  # existing records are skipped

The importer uses deterministic UUIDs derived from each source key and calls
the same application service used by the editor. It creates **drafts** in a
transaction, in dependency order (pages / categories before products and
children). A second run does not overwrite editor edits, publish, or unpublish
records. It fails without partial writes if validation or a unique-key conflict
fails. It does not create access-control roles, users, passwords or inquiries.
A draft seed is not a production launch; existing public frontend pages remain
unchanged until an explicit integration and content publication.

Regenerate the deterministic fixture after reviewing a frontend revision:

    node scripts/export_frontend_seed.mjs /path/to/Mivan-Frontend

The fixture documents source revision, exact Git tree and media references. Regeneration is a
review step, not a way to silently update existing CMS rows.

## Editorial and asset review

The seed keeps original bilingual copy and source media paths. Media paths such
as /media/cut-limona.webp are **frontend legacy references**, not stored or
verified backend uploads. No large images/videos are copied into the API
repository. sourceAssets lists the actual referenced files and byte counts.

Before publication, an authorized editor must obtain the original approved
files, upload each one through the authenticated POST /api/v1/admin/uploads/
multipart route (with bilingual labels), and replace the old references with
the returned Media identifier/asset URL using the API. Review the referenced
media, then publish dependency records in the order required by their
relationships. Publish validated Media first. Categories precede products;
products precede their flavors, packaging and specifications. Page sections
are created and ordered by the importer. Stage sections after their media and
CTA destinations are published, then publish their owning page. Sections may
be staged before their structural owner, with all such content reviewed first.
Complete and verify the full publication set before connecting the frontend. Menus and SEO should follow their target pages.
Every publication is an explicit action with the current version; the importer
never publishes anything.

The draft preview legal notices and thank-you page describe the frontend's
local-browser preview. They are **not production legal policy or an actual
inquiry receipt**; replace them with approved final wording before publication.
The source article dates, pack volumes, ingredients, nutrition, certificates,
catalogues, contact channels and business facts that were not supplied remain
unavailable; no fictitious data is added. SEO descriptions without genuine
source copy stay empty until approved. Do not publish placeholder copy or
unverified documents. Social/contact links should be included only after
confirmation by the business owner.

This import deliberately does not connect the frontend to the backend or
change production deployment.

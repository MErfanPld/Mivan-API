# December 28 catalog upgrade

Additive migrations preserve legacy Pages, Products, Categories, Specifications and all
previous publications. New product structure is stored in the shared editorial CMS with
immutable public snapshots. Never overwrite an existing legacy product or operator draft.

After migrations:
```sh
python manage.py import_catalog_brief --publish-taxonomy       # rollback by default
python manage.py import_catalog_brief --apply --publish-taxonomy
```
Only six approved category labels and six subgroup labels are published; proposed
product names, brands, 94 planned pack/formulation rows, and technical field definitions
are drafts. Draft slugs starting `planned-` are internal identifiers, not official SKUs.
The importer is idempotent and skips existing records; blocks changed, unpublished
taxonomy drafts when asked to publish them. No nutrition examples or food claims imported.

## API and approvals

Existing `GET /api/v1/content/?module=<Module>` and authenticated
`/api/v1/admin/entries/` support CatalogGroups, CatalogSubgroups, CatalogBrands,
CatalogProducts, CatalogSKUs, CatalogFields, CatalogDocuments. All records use stable UUID
relationships, localized English/Arabic/French/Russian fields and position. Optional
subgroup/brand levels are skipped. SKU metadata includes true skuCode, volume, serving
size, pack, formulation, flavour, food-label values, trade data, features, technical
specifications and media. Do not equate proposed pack combinations with availability.

Publish group/subgroup/brand, then product with approved description, then SKU with
explicit `approved=true`, verified code and food label data; no sample nutrition is accepted
as approval. English/Arabic ingredients, allergen and warning values must be explicit, including
an explicit approved statement when no allergens/warnings. Nutrition amounts must be
provided per 100 ml and serving. Display flags on records support auto/show/hide; set
enabled=false or display=hide and publish to suppress the record and all descendants
without deleting data. Required food information cannot be hidden. Publication remains an
explicit administrative approval; draft changes cannot modify live snapshots.
For private price agreements or confidential formulations, do not enter those into
public trade fields. Store approved restricted PDFs privately, not public trade text.

### Document access
Upload a PDF normally; keep its Media entry unpublished for restricted/hidden documents.
Attach the Media UUID to CatalogDocuments with sku UUID, access=restricted, approved=true.
Publish the document (private immutable snapshot, excluded from public content) using
a publisher account. Access by explicit custom role grant `catalog.restricted`:
`GET /api/v1/catalog/restricted-documents/`. The result includes a private download URL
only for currently visible SKUs. Private Media uses the original authenticated download
with no-store. To authorize a partner who is not a Studio reader, create a custom role
with only `catalog.restricted` and **replace** the default Viewer role, rather than adding
a second role. Restricted and hidden PDF media cannot be separately published; public
documents use published verified PDF media. If a doc was already made public, unpublish
the document and media first; previously disclosed bytes cannot be recalled.

Existing admin APIs, role permissions, and media checks otherwise remain unchanged.

### Optional product/SKU modules
Both CatalogProducts and CatalogSKUs support:
- `faq`: ordered localized `{question, answer}` entries.
- `whereToBuy`: ordered `{label, url, approved}` entries; HTTPS only, suppressed
  unless explicitly approved. This belongs on a product page, not the main menu.
- `servingMedia`: single verified, published image Media UUID.
- `video`: single verified, published video/mp4 Media UUID.
- `certificates`: IDs of approved published Certificates records, each with a
  verified published PDF. No certificate claims are seeded from design references.
- `modules`: optional auto/show/hide flags for each module, including whereToBuy.
  Public projections omit hidden optional module fields and unapproved store links;
  drafts retain these values. Required food information is never hideable.

The qualified-documents feed additionally returns `skuCode` from the active
immutable SKU snapshot along with the SKU UUID (never from an unapproved draft).

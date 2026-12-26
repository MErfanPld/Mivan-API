# MIVAN: four-language content initialization

The format-2 seed manifest is generated from the existing MIVAN frontend.
It is not a Django loaddata fixture. It contains English, Arabic, French and
Russian editorial content for all 28 language-neutral routes (112 localized
routes), including 5 products, 3 articles, 43 ordered editorial blocks, 28 SEO
entries, 3 videos, menus, categories and site settings. Source commit/tree and
SHA-256 hashes of the 20 referenced original image/video files are recorded;
no binaries are included in this repository.

## Safe draft initialization

Run in the configured production virtualenv only after the normal database and
private-storage backup and schema migration. First verify against a disposable
database or staging environment.

    python manage.py migrate
    python manage.py import_mivan_seed --dry-run
    python manage.py import_mivan_seed

Default mode does not publish or upload files. Stable UUIDs are derived from
source keys. Existing content is skipped by stable UUID or matching natural
identity; existing records, IDs, published snapshots, versions and editor edits
are left intact. New pages are linked to ordered sections. If an existing page
needs newly imported sections, link them via Studio after review. An ambiguous
existing identity aborts the transaction instead of guessing.

To *explicitly approve* missing French/Russian backfill on stable imported,
never-published drafts only:

    python manage.py import_mivan_seed --fill-missing-translations --dry-run
    python manage.py import_mivan_seed --fill-missing-translations

Existing translations are not replaced. A nested translation is eligible only
where corresponding English and Arabic content still matches the source;
changed English/Arabic drafts or any previously published entry are skipped.
A bilingual format-1 fixture remains supported for migration/recovery.

## Optional approved original-media migration and baseline publication

Use this route on a fresh intended CMS database after reviewing the exact
manifest with the client. The original source files must be present in the
frontend checkout at `public/media`. Do not copy London Essence assets, newly
generated claims or unapproved third-party material. For example, on MIVAN's
server:

    python manage.py import_mivan_seed --asset-root /var/www/mivan-frontend/public/media --publish-baseline --dry-run
    # ONLY after the dry-run, backup and explicit editorial approval:
    python manage.py import_mivan_seed --asset-root /var/www/mivan-frontend/public/media --publish-baseline

An asset root is optional for draft-only imports. The command checks each source
file's size and SHA-256 against the manifest; validates images and videos with
the same extension/MIME/content, re-encoding, pixel limit, ffprobe and malware
scanner pipeline as the authenticated upload endpoint; writes only to configured
private storage; creates stable Media IDs and replaces new editorial records'
legacy asset paths with API media URLs. Production requires the configured
ClamAV scanner; no scanner or validation bypass is introduced. Existing Media
records and files are verified and reused, not replaced. Dry-run rolls back DB
changes and removes newly written test files. Failed imports clean up newly
created storage files; a hard process/storage failure can leave orphan files,
which should be reconciled against the backed-up database, not blindly deleted.

`--publish-baseline` is never implied by import or by `--asset-root`. It requires
the verified asset root and acts only on records newly created by that invocation.
It calls the normal publication service in dependency order. Existing entries
are never published or overwritten by this command. **Use the first import
with both flags** if the intention is to publish a reviewed fresh baseline.
If drafts already exist, individually review their media references and publish
them through Studio rather than trying to reinitialize or overwrite them.

The command deliberately withholds all unverified specifications, legal content
(privacy, terms, cookies), thank-you content requiring approved inquiry wording,
undated articles, missing SEO descriptions, and any dependent records. The
existing public frontend can retain its original reviewed fallback for those
routes. For the current seed, the isolated run produced 152 records (132 editorial,
20 verified Media) and published 126; 26 remained drafts, Among these are four withheld route shells (24 are live). The footer menu waits on approved
legal pages, and the 3 actual article texts wait for confirmed publication dates.
These counts may change with editorial approvals. No source publication date is
invented.

For records that already exist, upload the approved source files using Studio
POST /api/v1/admin/uploads/ (multipart file + locale labels), review them,
replace legacy paths with Media references and publish dependencies first.
Categories precede products; products precede flavours/packaging; sections
follow media and CTA destination pages; then publish their owning pages, menus
and SEO. No operation changes deployment, production DNS or database on its own.

## Content requiring client approval

Pack volumes, ingredients, nutritional values, certificates, downloadable
catalogues, contact/social channels, factory production capacity, legal wording
and dates were not supplied; no figures, dates, links or certificates are
fabricated. Generic production copy is descriptive, not a factory certification.
Articles are existing brand copy translated into all languages, not confirmed
as commissioned/publication-date verified. Legal notices are draft source
wording only: obtain final approval before publish. Banner and slider content
can be managed in Studio; no fabricated slides or duplicate decorative blocks
are seeded merely to fill a module.

## Reproduce the fixture

Use the translated frontend revision in `source.revision`, then run:

    node scripts/export_frontend_seed.mjs /path/to/Mivan-Frontend

Use a clean checkout and review the resulting source commit/tree, hashes and
copy; regeneration is not authorization to overwrite existing CMS content.

Tests use an isolated database and private storage. Run:

    python manage.py test content.test_seed_import

Take a database and private-media backup before server migration. To roll back a
failed deployment restore the consistent DB+media backup in a maintenance window
only after reviewing subsequent production writes; do not indiscriminately
delete seeded data or downgrade production records.

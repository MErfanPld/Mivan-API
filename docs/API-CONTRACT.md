# Golden Wave API handoff

The implemented DRF service lives under /api/v1. See [OpenAPI](openapi.yaml) for each operation, access, payloads, response schemas and errors. The file uses JSON syntax, a valid YAML subset. The connected Next.js public website and Studio use this real API. Public server rendering reads only immutable published revisions and honors explicit metadata; original supplied static content is a deliberate fallback for unavailable or not-yet-approved CMS records. No production deployment is performed by the source update.

## Transport and permissions

Use same-origin HTTPS, session cookies and Django CSRF protection. Get /auth/csrf/ before login and send X-CSRFToken on every unsafe request. Refresh after login. Restore the session before displaying Studio. Logout invalidates the session. Only server-issued permissions count. Rate limit login and inquiry submissions. Never expose drafts, user records, roles, inquiry data or private settings through public content.

Viewer can read editorial modules. Editor can also create, update and delete editorial drafts. Publishing requires an explicit publish grant. Admin manages settings, accounts, role grants and inquiries. Users and Roles use account administration permissions instead of editorial publishing. Passwords never appear in Entry data. Provision account profiles via the restricted account API and set initial passwords using native superuser Django admin (or createsuperuser for bootstrap); no invitation email is sent by this implementation. Restrict permission changes and prevent removal of the final administrator.

## Consumers

| Consumer | Operation | Rules |
|---|---|---|
| Public layouts, static params, sitemap and metadata | GET /content/ | Query by module, language, path, slug or group. Default language en. Only verified published revisions. |
| Dashboard and overview | GET /admin/entries/ | Use count for module totals. Search all four display translations. |
| Editor | POST /admin/entries/ then GET, PATCH or DELETE /admin/entries/{id}/ | Create a draft. Reject changed IDs, module or direct status updates. |
| State selector | POST /admin/entries/{id}/publish/ or /unpublish/ | Supply the current version. Return 409 on stale version or missing published dependencies. |
| Media preview and picker | POST /admin/uploads/ | Multipart file with English/Arabic alternatives and optional French/Russian alternatives. Return a Media entry with a URL in asset. |
| Contact and trade | POST /inquiries/ | No public readback. Return only a receipt ID. |
| Inbox | /admin/inquiries/ and /admin/inquiries/{id}/ | List, add, inspect, correct, assign, close or delete. Never publish. |
| Authentication | /auth/login/, /auth/session/, /auth/logout/, /auth/csrf/ | Replace the development role selector. |

List endpoints return count and results. Page numbering starts at 1. Default page size 8, maximum 100. Ordering accepts en, ar, fr, ru, their descending forms (-en, -ar, -fr, -ru), or -updatedAt for entries and name or -createdAt for inquiries. Filter inquiry status by new, assigned or closed and entries by draft or published. A bad filter returns 400. Missing or inaccessible public records yield an empty list. Use field errors for validation and preserve unsaved input on conflicts.

## Models and validation

Use UUID primary keys and timestamps. Store independent en/ar/fr/ru text and validated localized objects on the editorial Entry, with normalized UUID relationship rows, indexed natural path/slug/group and immutable versioned PublishedEntry snapshots. Accounts, Roles, Inquiries and SecureMedia have dedicated models. Entry is the common API projection over the following modules. Its en, ar, fr and ru strings provide the display text. Fields below belong inside fields. Localized objects accept en/ar/fr/ru; EN/AR are required, FR/RU are optional for backwards compatibility. Resolve seed slugs to stable foreign keys during import.

| Module | Required data and relationships |
|---|---|
| Pages | Unique path, translated heading, ordered section IDs |
| Sections | Parent page, block type, position, translated body, optional media and CTA path |
| Menus | Header or footer location, ordered links to pages or products, optional parent, reject cycles |
| Settings | Singleton brand, localized labels, logo media and approved contact channels. Public allowlist only |
| Videos | Position, desktop asset, mobile, poster, mobilePoster, localized heading and CTA, destination page |
| Banners, Sliders | Page, position, media, localized copy and valid internal link |
| Categories | Unique slug, localized display name |
| Products | Unique slug, group category, translated n, sub and desc, pack references, validated color and ordered media |
| Flavors, Packaging | Product reference, translated name, approved size and unit when available |
| Specifications | Product and optional pack, verified ingredients and nutrition with units and serving basis. Null means unavailable |
| Factory, Production | Page, ordered stages, localized body and approved imagery |
| Certificates, Catalogs | Approved PDF, language, linked products or factory, optional validity dates |
| Articles | Unique slug, image, publication date, localized topic, title, intro and ordered heading/body pairs, internal link |
| Media | Storage key, MIME, bytes, dimensions or duration, four-locale alt text, derivatives |
| SEO | Unique page, localized titles, descriptions, canonical path and social image |
| Users, Roles | Unique email and role IDs, unique role name and permission codenames |
| Inquiries | Name, email, topic, message, language, internal notes, assignee, status and timestamps |

Trim strings, validate email, restrict paths to internal routes and reject unsupported locale codes. Require existing EN/AR labels and verified documents for publication; never invent missing FR/RU translations. Never fill missing nutrition, capacity or credentials automatically. Check actual upload type, scan before serving and reject executable content. Enforced limits are 10 MiB per JPEG/PNG/WebP image, 25 MiB per PDF and 250 MiB per MP4. SVG, TIFF, invalid MIME, active PDF content and scanner errors are rejected. Only explicitly published verified media are publicly downloadable. Return 409 when deleting referenced media. Invalidate affected pages and translations on publish.

## Adapter boundary

The local client serializes fields as JSON text for the property editor. Parse into an object on write and serialize on read. Convert local data URLs to multipart uploads first. Map draft and published selections to explicit transitions after saving. Map inquiry records separately from ordinary entries. Replace local list filtering with paginated queries when connecting DRF. Replace the build-time content imports with a server-side published-content reader. These integration steps remain outstanding.


## Implemented extensions

- /seo/manifest/, /seo/sitemap.xml and /seo/robots.txt provide published-only four-locale metadata feeds, canonical and hreflang, last-modified timestamps and indexability. The robots feed disallows indexing when published pages are absent. API hostname robots disallows crawling.
- Media is downloaded through /media/{uuid}/ only after validated upload and a matching live Media snapshot, or a permitted authenticated editor preview. The response never exposes storage paths. HTTP single byte ranges are supported; PDF uses attachment disposition.
- A content update creates a new draft and retains the prior live snapshot until explicit re-publication or unpublication. Sections staged before their parent page are not public until the page is live. Publication graph constraints and generation-based ETags protect public reads. The language query validates en/ar/fr/ru; Entry still returns all four translation fields for adapter compatibility.
- The authenticated Users/Roles projections are available when filtered by module. Account passwords are never editable through Entry. Settings administration requires accounts.manage. Inquiry submissions use CSRF and per-address throttling; configured email notifications use a durable receipt-only outbox. Run python manage.py send_inquiry_notices --limit 50 from a scheduler after approving recipients.
- The initial 125 content records from the existing frontend are imported as drafts. No fake product information or publication state is inferred.


## Four-language contract (server migration)

- Supported locale identifiers are exactly `en`, `ar`, `fr`, `ru`. Only Arabic is RTL. Public URLs are `/{locale}/...`; locale codes are reserved and cannot be inserted into CMS-relative page paths.
- Old database values, stable IDs, relationship rows, versions and live snapshots are untouched. New locale columns default to the empty string and are never silently translated. Every editorial Entry and private Users/Roles response includes the four top-level language keys. Operational names in FR/RU are optional; built-in roles and account permissions are unchanged.
- Requests from earlier EN/AR clients still work. Four-language localized strings support explicit empty FR/RU values; missing ones appear as empty strings on read. A legacy PATCH omitting FR/RU preserves existing translations on still-present matching fields. A deliberately submitted empty value clears that translation. Replacing entire content fields may still remove fields/items (as before). An optional PATCH `version` must match the current version; stale writes receive 409. Publish/unpublish continue to require explicit current version.
- Nested Videos copy uses `fields.en/ar/fr/ru` ordered three-element arrays. Missing FR/RU appears as three blank strings. Articles use `fields.en/ar/fr/ru` objects with `topic`, `title`, `intro` and `sections` (heading/body pairs). Missing optional locales are blank objects with an empty sections array. Settings.labels exposes all four locale maps with matching label keys; missing labels are blank. Use English fallback explicitly in the client (for structured copy, choose fallback only when the translated object/array has useful nonblank content).
- Localized product fields, headings, menus, ingredients, verified nutrient names, stages, alt text and metadata share this same contract. Certificates/catalogs preserve the actual document language metadata; a French/Russian document is accepted only with the same explicit approval and published, verified PDF requirements. Translations never create nutrition, certification, manufacturer or legal facts.
- Public search matches the four top-level display fields; the language query validates locale but returns the shared immutable projection rather than hiding other translation keys. Admin inquiry listing can filter by `language`. The user-provided inquiry language is preserved on storage; inquiry readback stays private.
- The SEO manifest returns `languages.en/ar/fr/ru` on every published page, including `translated`, `fallbackLanguage` and per-locale `indexable`. FR/RU fallback pages receive English canonical URLs and are omitted from alternate-language indexing until page/copy and relevant published metadata are translated. Existing indexability for EN/AR is preserved. The frontend should not mark English fallback copy as translated French/Russian.
- The public read-only feed has an independent atomic, source-IP rate limit (default 1200/min; `MIVAN_PUBLIC_CONTENT_RATE` override) because a server-rendered frontend may share a single source IP. The limit keys on REMOTE_ADDR, not untrusted forwarding headers. Keep short Next.js/server request caching (e.g. 30–60 seconds), bounded pagination and ETags. Authentication, inquiry, upload and mutation throttles retain their previous limits. Route/cache schema is versioned so older cached bilingual data cannot masquerade as the four-locale response.
- Existing direct PostgreSQL + Redis deployment variables and service commands are unchanged. Apply the additive Django migrations to the VPS; the Render QA branch is not required. No test accounts, fake data or unverified assets are deployed by these migrations.

- Media reads use a separate atomic direct-source rate (default 2400/min, configurable via `MIVAN_MEDIA_READ_RATE`). Only validated, live published media returns a strong ETag with `public,max-age=0,must-revalidate`; private/unpublished, errors and throttle responses stay no-store with no validator. A matching conditional request rechecks publication, verification and file identity before 304, including after unpublish. Range and If-Range are respected. Downstream proxies must forward Range/If-None-Match/If-Range and must not serve stale media; preserve the upstream cache policy. Upload and auth/inquiry limits remain unchanged.

# Golden Wave API handoff

The implemented DRF service lives under /api/v1. See [OpenAPI](openapi.yaml) for each operation, access, payloads, response schemas and errors. The file uses JSON syntax, a valid YAML subset. No production deployment has been performed. The frontend mock still persists one local dataset per origin; integration is pending owner approval. Public pre-rendering currently reads source data directly.

## Transport and permissions

Use same-origin HTTPS, session cookies and Django CSRF protection. Get /auth/csrf/ before login and send X-CSRFToken on every unsafe request. Refresh after login. Restore the session before displaying Studio. Logout invalidates the session. Only server-issued permissions count. Rate limit login and inquiry submissions. Never expose drafts, user records, roles, inquiry data or private settings through public content.

Viewer can read editorial modules. Editor can also create, update and delete editorial drafts. Publishing requires an explicit publish grant. Admin manages settings, accounts, role grants and inquiries. Users and Roles use account administration permissions instead of editorial publishing. Passwords never appear in Entry data. Provision account profiles via the restricted account API and set initial passwords using native superuser Django admin (or createsuperuser for bootstrap); no invitation email is sent by this implementation. Restrict permission changes and prevent removal of the final administrator.

## Consumers

| Consumer | Operation | Rules |
|---|---|---|
| Public layouts, static params, sitemap and metadata | GET /content/ | Query by module, language, path, slug or group. Default language en. Only verified published revisions. |
| Dashboard and overview | GET /admin/entries/ | Use count for module totals. Search both translations. |
| Editor | POST /admin/entries/ then GET, PATCH or DELETE /admin/entries/{id}/ | Create a draft. Reject changed IDs, module or direct status updates. PATCH optionally accepts the current positive integer version and atomically returns 409 if stale; omission remains backward-compatible. |
| State selector | POST /admin/entries/{id}/publish/ or /unpublish/ | Supply the current version. Return 409 on stale version or missing published dependencies. |
| Media preview and picker | POST /admin/uploads/ | Multipart file with English and Arabic alternatives. Return a Media entry with a URL in asset. |
| Contact and trade | POST /inquiries/ | No public readback. Return only a receipt ID. |
| Inbox | /admin/inquiries/ and /admin/inquiries/{id}/ | List, add, inspect, correct, assign, close or delete. Never publish. |
| Authentication | /auth/login/, /auth/session/, /auth/logout/, /auth/csrf/ | Replace the development role selector. |

List endpoints return count and results. Page numbering starts at 1. Default page size 8, maximum 100. Ordering accepts en, -en or -updatedAt for entries and name or -createdAt for inquiries. Filter inquiry status by new, assigned or closed and entries by draft or published. A bad filter returns 400. Missing or inaccessible public records yield an empty list. Use field errors for validation and preserve unsaved input on conflicts.

## Models and validation

Use UUID primary keys and timestamps. Store independent en/ar text and validated localized objects on the editorial Entry, with normalized UUID relationship rows, indexed natural path/slug/group and immutable versioned PublishedEntry snapshots. Accounts, Roles, Inquiries and SecureMedia have dedicated models. Entry is the common API projection over the following modules. Its en and ar strings provide the display text. Fields below belong inside fields. Localized objects have en and ar keys. Resolve seed slugs to stable foreign keys during import.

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
| Media | Storage key, MIME, bytes, dimensions or duration, bilingual alt text, derivatives |
| SEO | Unique page, localized titles, descriptions, canonical path and social image |
| Users, Roles | Unique email and role IDs, unique role name and permission codenames |
| Inquiries | Name, email, topic, message, language, internal notes, assignee, status and timestamps |

Trim strings, validate email, restrict paths to internal routes and reject unsupported locale codes. Require bilingual labels and verified documents for publication. Never fill missing nutrition, capacity or credentials automatically. Check actual upload type, scan before serving and reject executable content. Enforced limits are 10 MiB per JPEG/PNG/WebP image, 25 MiB per PDF and 250 MiB per MP4. SVG, TIFF, invalid MIME, active PDF content and scanner errors are rejected. Only explicitly published verified media are publicly downloadable. Return 409 when deleting referenced media. Invalidate affected pages and translations on publish.

## Adapter boundary

The local client serializes fields as JSON text for the property editor. Parse into an object on write and serialize on read. Convert local data URLs to multipart uploads first. Map draft and published selections to explicit transitions after saving. Map inquiry records separately from ordinary entries. Replace local list filtering with paginated queries when connecting DRF. Replace the build-time content imports with a server-side published-content reader. These integration steps remain outstanding.


## Implemented extensions

- /seo/manifest/, /seo/sitemap.xml and /seo/robots.txt provide published-only bilingual metadata feeds, canonical and hreflang, last-modified timestamps and indexability. The robots feed disallows indexing when published pages are absent. API hostname robots disallows crawling.
- Media is downloaded through /media/{uuid}/ only after validated upload and a matching live Media snapshot, or a permitted authenticated editor preview. The response never exposes storage paths. HTTP single byte ranges are supported; PDF uses attachment disposition.
- A content update creates a new draft and retains the prior live snapshot until explicit re-publication or unpublication. Sections staged before their parent page are not public until the page is live. Publication graph constraints and generation-based ETags protect public reads. The language query validates en/ar; Entry still returns both translations for adapter compatibility.
- The authenticated Users/Roles projections are available when filtered by module. Account passwords are never editable through Entry. Settings administration requires accounts.manage. Inquiry submissions use CSRF and per-address throttling; configured email notifications use a durable receipt-only outbox. Run python manage.py send_inquiry_notices --limit 50 from a scheduler after approving recipients.
- The initial 125 content records from the existing frontend are imported as drafts. No fake product information or publication state is inferred.

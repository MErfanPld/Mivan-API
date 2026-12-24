# Backend implementation verification

Verified locally with Python 3.12.16, Django 5.2.20, DRF 3.18.3, PostgreSQL 17.12 and Redis 8.0.2. No live backend deployment and no frontend integration.

| Check | Result |
|---|---|
| Django check; migration drift check; PostgreSQL migration | Passed |
| PostgreSQL + Redis full suite | 52/52 passed |
| SQLite suite | 51 passed, 1 PostgreSQL-only concurrency test skipped (52 total) |
| API contract coverage | All 19 public editorial modules created, published and publicly retrieved with bilingual test-only content |
| Auth and permissions | CSRF/session rotation/logout, throttling, role bounds, final-admin guard, account projections and session revocation covered |
| Content integrity | Immutable live vs mutable draft, version conflict, protected references, live graph, concurrent same-version publication (exactly one successful) |
| Uploads and inquiries | Verified image/PDF/MP4 samples, blocked invalid and dangerous types, production scanner fail-closed, private/public media gate, ranges, CSRF, receipt-only intake, assignment and outbox retries |
| SEO | Published-only metadata, canonical/hreflang, lastmod, draft/noindex exclusion, sitemap/robots feed, ETag |
| Seed import | 125 drafts, repeat import created 0, no published records |
| Backup/restore | Fresh isolated PostgreSQL backup restored: 125 original rows, 125 restored |
| Gunicorn HTTP smoke | 11 localhost endpoint HTTP statuses as expected, no draft leak |
| Local public cache benchmark | 50 sequential warm localhost GETs: p50 3.9 ms, p95 5.3 ms. This is a draft-only, local PostgreSQL/Redis/Gunicorn measurement, not production load capacity; cache-hit query budget tested. |
| Dependency audit | One unpatched Pillow advisory, CVE-2026-137940; affected ImageMath operation and TIFF excluded from upload path. See DEPLOYMENT.md. |
| Production checks | Django check --deploy reports only optional HSTS preload warning. Preload intentionally not enabled before actual domain and policy approval. |
| Production services | Not deployed; real SMTP, ClamAV signatures, TLS, infrastructure and production monitoring must be configured/validated on target server. |

The seed includes preview copy, not verified legal/market facts. No real inquiries sent or production database accessed.

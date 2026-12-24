# Zero-cost synthetic QA deployment (Render)

**This is a test preview, not production.** Never upload real customer or
employee data, legal documents, nutritional values, private images or actual
inquiries. Never connect this mode to the production database. Use an isolated
preview frontend URL, not a customer's public live site. The preview API
returns `X-MIVAN-Environment: qa-synthetic-only`, `X-Robots-Tag: noindex,
nofollow` and no-store for all responses. SEO lists have no indexable pages and
the frontend robots feed disallows all crawling.

## Provider choice and limits

Render's free Docker web service supports one always-available workspace quota
of 750 instance hours/month, but the service sleeps after 15 idle minutes,
cold start takes roughly a minute, and local files disappear on spin-down,
restart or redeploy. Free Render Postgres is limited to 1 GB, expires after
30 days, has no backups, and is one active free database per workspace.
No persistent filesystem is available on free web services. Verify the plan
preview shows **$0** before applying any Blueprint; do not approve paid upgrades.
Usage over included limits/build minutes/bandwidth may suspend or incur charges
depending on workspace settings, so monitor the Render dashboard.

Official references checked:
- [Free services and limits](https://render.com/docs/free)
- [Blueprint fields](https://render.com/docs/blueprint-spec)
- [PostgreSQL connection/TLS](https://render.com/docs/postgresql-creating-connecting)
- [Docker startup command](https://render.com/docs/docker)
- [Render HTTPS termination and PORT](https://render.com/docs/web-services)
- [Synthetic secret generation](https://render.com/docs/blueprint-spec#generating-random-secrets)

## Preferred: free Docker + dedicated free PostgreSQL

1. In Render, choose **New → Blueprint**, select this backend repository/branch,
   and root `render.yaml`. The runtime is Docker, web and database both
   explicitly `plan: free`, Frankfurt, automatic deploy off. The free Postgres
   external IP allowlist is empty: only the internal service can connect.
   Stop if names collide with an existing resource or the plan costs money.
2. Before frontend wiring, use the actual isolated frontend preview origin for
   `MIVAN_SITE_URL` (the provisional value in YAML is
   `https://mivan-frontend.vercel.app`). No trailing slash/path/query. The
   environment-defined service hostname/HTTPS URL are detected from Render.
3. Render generates the QA-admin password and Django secret; inspect them only
   in the authorized Environment settings when needed. Use synthetic login
   `qa-admin@example.test`. Keep both passwords and connection strings out of
   Git, screenshots, logs and chat. QA accepts Render's random 256-bit
   base64 Django secret; production still requires the existing 50+ characters,
   PostgreSQL, shared Redis, HTTPS and mandatory scanner.
4. Render automatically passes its internal Postgres connection string as
   `DATABASE_URL`. The backend parser requires password and TLS
   (`sslmode=require` default, or verified TLS with a configured trusted CA).
   Do not use an external URL without verifying appropriate TLS settings.
5. The Docker startup command `/bin/sh /app/deploy/start-qa.sh` runs:
   ```sh
   python manage.py qa_guard
   python manage.py migrate --noinput
   python manage.py bootstrap_qa --publish-seed
   python manage.py collectstatic --noinput
   gunicorn config.wsgi:application --bind 0.0.0.0:"$PORT" --workers 1 --threads 2 --timeout 120
   ```
   The guard refuses a nonempty unmarked database. The bootstrap creates a
   synthetic account **only on first boot** using the secret env, imports
   125 original drafts, and publishes fixed allowlisted source facts only.
   Repeated boots do not reset account passwords or overwrite editor changes.
   A dedicated database marker blocks serving it in normal production.
   A failed bootstrap rolls back all database changes. If you need password
   rotation, use the explicit admin workflow; changing the bootstrap secret
   on an existing DB does not silently reset passwords.

The seed live snapshots are 28 route shells (including legal route titles,
not legal substance), 30 approved nonlegal sections, 5 products, 5 packaging
and 5 flavor descriptions, 2 categories, 3 video entries, 2 menus and settings
without contact channels. The legal sections, specifications, unverified
documents, factory module, unpublished articles without verified dates and
SEO descriptions remain drafts; no made-up nutritional values, dates,
certifications or contacts. Exact `/media/<allowlisted-filename>` assets are
already bundled, publicly available frontend assets, not backend uploaded files
and not represented as scanner-verified. Unknown legacy paths remain forbidden.
The QA-specific allowance is impossible in production.

### Same-origin frontend proxy

The browser must call the **frontend origin's** `/api/v1/*` path. Proxy/rewrite
it to the actual HTTPS Render backend, preserve request methods, cookies,
`X-CSRFToken`, response Set-Cookie, status and response headers. A direct
cross-site Vercel→Render fetch is unreliable because browsers reject or omit
third-party cookies. Do not weaken SameSite, CSP or CSRF. Site origin is included
in the exact CSRF trusted origins. All cookie flags remain Secure,
HTTP-only session and SameSite=Lax. `GET /api/v1/auth/csrf/` returns the CSRF
token; send it with every unsafe API request, refresh after login. An explicit
configured `TRUST_REVERSE_PROXY=1` is used behind Render's TLS edge; default
`DRF_NUM_PROXIES=0` deliberately does not trust user-supplied forwarding chains
for throttling. Free preview rate limiting is process-local if Redis is absent;
the startup command uses exactly one worker. This is not a reliable public
production anti-abuse setup.

### Smoke tests

- HTTPS `GET /healthz/` should return `status: ok`, `environment: qa`,
  `storage: postgresql`, `uploads: false`, `inquiries: synthetic-only`,
  `indexable: false`. Health checks don't require login. Cold-start may take
  about one minute; retry after actual wake-up, not a permanent keep-alive bot.
- The API robots feed and frontend robots feed both disallow all; SEO sitemap
  is empty even with seed route shells. No real search indexing.
- Public `GET /api/v1/content/?module=Products` returns the five verified
  source product descriptions. Unapproved draft entries and real inbox details
  never appear in public content.
- Sign in with the generated synthetic admin secret using CSRF protection.
  Verify admin listing, draft edit/publish/unpublish and logout. PATCH now
  optionally accepts the current integer `version` for atomic optimistic
  concurrency; stale versions return 409, absent remains supported.
- To test actual submission use **only**:
  ```json
  {"name":"MIVAN QA","email":"qa@example.test","topic":"contact","language":"en","message":"QA test inquiry"}
  ```
  (Arabic accepts `اختبار ميوان` and `استفسار تجريبي`.) A valid CSRF token is
  required; a successful public POST returns just the UUID receipt. See
  admin inbox with `inquiries.manage`; use `QA note` or `ملاحظة تجريبية`
  for a test note. Other names/email/message values are rejected, and outbound
  email is disabled. User accounts must use `@example.test`.
- POST to admin uploads returns 503 in QA, including for upload-authorized
  admins. Do not store transient file references; actual uploads require
  persistent, scanned storage and production infrastructure.

## Explicit fallback only: free ephemeral SQLite

If the workspace's free Postgres is unavailable, create only a free **Web
Service** manually, using the same Dockerfile and Docker command; **do not**
apply the two-resource Blueprint and silently change its database. Configure
the same environment secrets and preview URL, but omit `DATABASE_URL` and
`POSTGRES_HOST`, set `MIVAN_QA_EPHEMERAL_SQLITE=1`. Its default DB is
`/tmp/mivan-qa.sqlite3` (override with `MIVAN_QA_SQLITE_PATH`). Health
identifies `ephemeral-sqlite`; every idle shutdown/restart can destroy all
edits, sessions and synthetic inquiries, followed by a fresh QA bootstrap.
Do not use these records for live decisions. No auto-fallback occurs on failed
Postgres credentials/connections. Production mode cannot use SQLite.

## Production later

A real deployment needs an approved persistent PostgreSQL/Redis setup,
strong secret, HTTPS and trusted proxy, durable private media storage, scanner
with current definitions and explicit notification recipients. Migrate
production independently; no QA database is accepted by the production WSGI or
ASGI startup guard. Test-only noindex/seed/media exceptions are not carried over.

### Optional isolated localhost-only integration smoke test

This flag is rejected on Render and in production and must never be exposed
outside localhost. It requires the synthetic QA SQLite mode and exact loopback
HTTP origins. Start the server bound to 127.0.0.1, never 0.0.0.0:

```sh
export MIVAN_QA_MODE=1 MIVAN_QA_LOCAL_LOOPBACK=1 MIVAN_QA_EPHEMERAL_SQLITE=1
export DJANGO_PRODUCTION=0 DJANGO_DEBUG=0 DJANGO_TESTING=0
export DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(64))')"
export DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost
export MIVAN_API_URL=http://127.0.0.1:8032 MIVAN_SITE_URL=http://127.0.0.1:3032
export MIVAN_QA_SQLITE_PATH="$(mktemp /tmp/mivan-qa.XXXXXX.sqlite3)"
export MIVAN_QA_ADMIN_EMAIL=qa-admin@example.test
# Set a random 16+ character test password privately in MIVAN_QA_ADMIN_PASSWORD.
unset DATABASE_URL POSTGRES_HOST REDIS_URL CSRF_TRUSTED_ORIGINS CORS_ALLOWED_ORIGINS
python manage.py qa_guard
python manage.py migrate --noinput
python manage.py bootstrap_qa --publish-seed
python manage.py collectstatic --noinput
python manage.py runserver 127.0.0.1:8032 --noreload
```

Open the matching Next local URL `http://127.0.0.1:3032` and proxy API to
`http://127.0.0.1:8032/api/v1/`. The only local exception is HTTPS-only cookies
and redirect, to test localhost over HTTP. CSRF, permissions, synthetic inquiry
constraints, no uploads/no email/noindex and the isolated DB guard remain.
Remove the local DB when you have explicitly finished the disposable test.

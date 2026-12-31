# MIVAN API — Golden Wave Food Industries

Django + Django REST Framework backend for the bilingual MIVAN website and editorial Studio. PostgreSQL, Redis, versioned published content, secure media and inquiries. The separately hosted MIVAN frontend remains unchanged until its owner approves integration.

## Quick start (local SQLite, Python 3.12)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py import_mivan_seed
python manage.py runserver 127.0.0.1:8000
```

Open `http://127.0.0.1:8000/healthz/` and `/admin/`. The seed importer creates **drafts**, not published records. No invented nutrition, certificates, factory capacities, legal claims or business contacts are included. Supply approved assets and explicitly publish content using the API. No default administrator credentials are shipped.

Use `DJANGO_DEBUG=1` for local development. For PostgreSQL + Redis, copy `.env.example` to `.env`, set a random strong database password and secret, then run `docker compose up --build`. Docker binds the API only to loopback; a real production reverse proxy and TLS must be configured separately. On Windows, run Python commands from the virtual environment or use Docker.

## API contract

- `/api/v1/schema/`: OpenAPI JSON-compatible YAML; source under `docs/openapi.yaml`
- `/api/v1/auth/{csrf,login,session,logout}/`: session and CSRF-based authentication.
- `/api/v1/admin/entries/`: localized editorial content and account projections; protected by role grants. Publish/unpublish endpoints use version checks.
- `/api/v1/content/`: published-only, paginated public content; no private data.
- `/api/v1/admin/uploads/`: validated media upload; draft media requires authorization.
- `POST /api/v1/analytics/pageview/`: anonymous, CSRF-protected browser page views; day and total only, no visitor identifiers persisted.
- `GET /api/v1/admin/analytics/pageviews/?days=7`: `content.read`-protected daily totals in Asia/Muscat, including measured zero days and tracking start date.
- `/api/v1/inquiries/` and `/api/v1/admin/inquiries/`: public receipt-only intake and protected inbox.
- `/api/v1/seo/manifest/`, `/api/v1/seo/sitemap.xml`, `/api/v1/seo/robots.txt`: published-only site metadata, bilingual canonical/hreflang and sitemap feed for the later Next.js integration. The API hostname itself disallows indexing.

Pageview counts begin after the additive migration and frontend tracking deployment. They count page views, not unique visitors; historical traffic cannot be reconstructed from these counters. Browser blocking and abuse limits can undercount views.

See [API contract](docs/API-CONTRACT.md), [content import](docs/CONTENT-IMPORT.md) and [deployment checklist](docs/DEPLOYMENT.md).

## Verification

```bash
python -m pip check
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

CI runs against PostgreSQL. The repository is a backend implementation; no frontend deployment or integration is performed by these commands.

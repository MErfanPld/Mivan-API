# News & Insights, social links and external AI integration

All routes are under /api/v1/. Existing Articles and public article URLs remain intact; the new News & Insights feature uses only manager-approved editorial snapshots. The five initially configured categories are Company News, Product Innovations, Health & Nutrition, Beverage Trends, Events & Exhibitions. News navigation starts inactive; enable only after publishing at least one approved article. Social platforms start inactive with no URLs. No AI provider is called by this site.

## Public
- GET editorial/news/ returns `{active,categories,articles}`; articles are immutable public content projections augmented with editorial metadata, category, dates, source links, related UUIDs, optional module flags and SEO locale maps. Only still-visible approved content is returned.
- GET editorial/social/ returns `{links:[{platform,url,position}]}`. Only configured HTTPS official-profile destinations are eligible (Instagram, TikTok, Snapchat, Facebook, X); an administrator must verify account ownership before activation.

## Admin
Use authenticated Studio session and CSRF header. Read permissions: content.read. Modify article metadata: content.write; approve, schedule, activation and audit: content.publish; social: accounts.manage.
- GET/PUT admin/editorial/settings/ — complete `{active,categories,version?}` where category is `{slug,labels:{en,ar,fr,ru},position,active}`.
- GET/PUT admin/editorial/social/ — complete `{links:[{platform,url,position,active}],version?}`. URLs may be blank only while inactive.
- GET/PUT admin/editorial/articles/<uuid>/ — editable metadata: `{category,summary:{en,ar,fr,ru},seoTitle:{en,ar,fr,ru},seoDescription:{en,ar,fr,ru},relatedArticles:[],relatedProducts:[],media:[],sources:[{label,url}],tags:[{en,ar,fr,ru}],modules:{category:true,dates:true,cover:true,summary:true,media:true,sources:true,relatedArticles:true,relatedProducts:true,share:true,tags:true},revision?}`. References are existing Entry UUIDs; an inactive/missing public reference never appears publicly. Read also returns approvedVersion, scheduledAt, publishedAt, updatedAt.
- POST admin/editorial/articles/<uuid>/approve/ `{"version":CURRENT_ARTICLE_VERSION}`. Must hold content.publish; validates required metadata (English/Arabic summary & SEO, active category).
- POST admin/editorial/articles/<uuid>/schedule/ `{"version":CURRENT_ARTICLE_VERSION,"scheduledAt":"2026-12-29T12:00:00Z"}`. Approval must match exact article and metadata revision. A timestamp at/past now publishes immediately, otherwise scheduler runs it. Editing content or metadata invalidates approval; scheduled jobs skip stale versions. News public view remains linked to the exact published immutable snapshot. The manager may also use existing generic article publishing for legacy pages; News metadata will not appear until its own publication.
- GET admin/editorial/audit/ returns last 100 audit records (no credentials or confidential body content).

## AI service integration (opt-in)
External automation may compose articles using a provider of the company's choice. The site itself makes no OpenAI request and does not hold a provider key. Generate a high-entropy secret, deliver it securely to the client's integration runtime, and put ONLY its hash in /etc/mivan/backend.env:
```bash
token=$(openssl rand -hex 32)
printf '%s' "$token" | sha256sum
# Save hash as MIVAN_EDITORIAL_TOKEN_SHA256; keep token in a secret manager, never paste it into chat or logs.
```
Restart mivan-api after configuring the hash. With no valid hash the machine endpoint denies all requests; removing hash revokes access. Request POST editorial/machine/drafts/ with `Authorization: Bearer <secret>` and JSON `{"article":{"module":"Articles","en":"Title","ar":"العنوان","fr":"","ru":"","asset":"","fields":{"slug":"unique-slug","en":{"topic":"Company News","title":"Title","intro":"Summary","sections":[["Heading","Body"]]},"ar":{"topic":"أخبار الشركة","title":"العنوان","intro":"ملخص","sections":[["عنوان","محتوى"]]}}},"editorial":{"category":"company-news","summary":{"en":"Summary","ar":"ملخص"},"seoTitle":{"en":"Title","ar":"العنوان"},"seoDescription":{"en":"Summary","ar":"ملخص"}}}`. This creates only a draft and audit record. It cannot update arbitrary data, upload files, read drafts, approve, schedule, publish, manage accounts or access private documents. Human approval is always necessary. Article publication must also satisfy the existing CMS media/content validation.

## Scheduler
After migration and before activation, install a systemd timer:
```ini
# /etc/systemd/system/mivan-news.service
[Unit]
Description=Publish approved and due MIVAN news
[Service]
Type=oneshot
User=www-data
Group=www-data
WorkingDirectory=/var/www/mivan-api
EnvironmentFile=/etc/mivan/backend.env
ExecStart=/var/www/mivan-api/.venv/bin/python manage.py publish_scheduled_news
```
```ini
# /etc/systemd/system/mivan-news.timer
[Unit]
Description=MIVAN news publication
[Timer]
OnCalendar=*-*-* *:*:00
Persistent=true
[Install]
WantedBy=timers.target
```
`systemctl daemon-reload && systemctl enable --now mivan-news.timer`. Timer runs every minute and never publishes draft revisions that do not match an approval. Check journal for blocked articles (e.g. missing/deactivated media). No need to install or enable any third-party AI package.

Machine draft revision: PATCH editorial/machine/drafts/<uuid>/ with `{"article":{"version":CURRENT_VERSION,"en":"Revised title"},"editorial":{...complete editor metadata...}}`. It may edit only machine-created, not yet approved or published records, and requires the current optimistic article revision. The machine route has a separate rate limit. To publish, a human must supply an approved cover using the standard media upload/approval path; the system records actual date at publication.

Tags are optional, maximum 20, with nonempty English and Arabic labels (French/Russian optional). They are published only as part of the same approved editorial snapshot. First editorial publication date is retained on subsequent versions; the public last-update date is the timestamp of the live snapshot, not an unsaved draft. Title and article body remain required.

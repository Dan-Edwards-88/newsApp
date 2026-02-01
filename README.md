# News Application

A compact news publishing platform with multi-role workflows, publisher-scoped administration, rich-text content, and optional X (Twitter) announcements.

---

## Features (Current)

- Reader / Journalist / Editor roles with group-based permissions
- Publisher entity (not a role) with per-publisher dashboards
- Journalist onboarding via applications + invitations
- Article workflow with approval, reviewer attribution, and email notifications
- Independent (non‑publisher) articles supported
- Reader subscriptions to publishers and journalist follows
- Comments with threaded replies, votes, and editor moderation
- Thumbs up/down per article
- Newsletter model + admin send workflow (permission-gated)
- TinyMCE rich text editor + image upload endpoint
- X (Twitter) OAuth2 connect + optional auto-post on article approval
- Lightweight JSON/XML API for approved articles
- `setup` management command for first-run bootstrap

---

## Requirements

- Python 3.11+ (3.12/3.13 fine)
- pip, virtualenv
- One of:
   - **SQLite** (default, zero-config)
   - **MySQL/MariaDB** (+ client library: `PyMySQL` or `mysqlclient`)
- Node is **not** required
- Git (recommended)

---

## Quick Start (Dev, SQLite)

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt
python manage.py setup
python manage.py runserver
```

Browse: http://127.0.0.1:8000/

---

## Docker (Local)

Build and run with Compose:

```bash
docker-compose build
docker-compose up
```

Browse: http://localhost:8000/

### Docker setup automation

The container auto-runs `python manage.py setup --non-interactive --db sqlite`
when no SQLite DB exists. You can control this with env flags in
`docker-compose.yml`:

- `NEWSAPP_RUN_SETUP=1` — force setup on start
- `NEWSAPP_SKIP_SETUP=1` — skip auto-setup

### Admin + X API (Docker)

Provide these env vars to seed an admin and/or X API during setup:

- `NEWSAPP_CREATE_ADMIN=1`
- `NEWSAPP_ADMIN_USERNAME`, `NEWSAPP_ADMIN_EMAIL`, `NEWSAPP_ADMIN_PASSWORD`
- `NEWSAPP_ENABLE_X_API=1`
- `NEWSAPP_X_CLIENT_ID`, `NEWSAPP_X_CLIENT_SECRET`, `NEWSAPP_X_REDIRECT_URI`
- `NEWSAPP_X_POST_ON_APPROVAL` (`1` or `0`)

---

## One-Command Setup

`python manage.py setup` bootstraps the app end-to-end:

- Writes `.env` with **database** settings
- **Tests** MySQL/MariaDB connectivity (if selected)
- Creates **DJANGO_SECRET_KEY** once (never regenerated or overwritten)
- Writes production hardening flags when `--prod` is used
- Runs **makemigrations** and **migrate**
- Optionally creates a **superuser**
- Runs **setup_roles** to seed groups/permissions

### Dev / Default (interactive)

```bash
python manage.py setup
```

### Production Mode

```bash
python manage.py setup --prod
```

Prompts and writes extra hardening into `.env`:

- `DEBUG=0`
- `ALLOWED_HOSTS` (required)
- `CSRF_TRUSTED_ORIGINS`
- `SITE_URL`
- `SECURE_SSL_REDIRECT=1`
- HSTS (`SECURE_HSTS_SECONDS`, `SECURE_HSTS_INCLUDE_SUBDOMAINS`, `SECURE_HSTS_PRELOAD`)
- Cookie security (`SESSION_COOKIE_SECURE=1`, `CSRF_COOKIE_SECURE=1`)
- Optional proxy hints: `SECURE_PROXY_SSL_HEADER` and `USE_X_FORWARDED_HOST=1`

**Non-interactive example (MySQL + prod):**

```bash
python manage.py setup --non-interactive --prod \
   --db mysql --db-host 127.0.0.1 --db-port 3306 \
   --db-name newsapp --db-user app --db-password 'secret' \
   --allowed-hosts 'example.com,www.example.com' \
   --csrf-trusted-origins 'https://example.com,https://www.example.com' \
   --site-url 'https://example.com'
```

> **SECRET_KEY policy:** The setup command writes `DJANGO_SECRET_KEY` only if missing and will never overwrite it afterward. Rotate manually by editing `.env` (advanced).

---

## Environment Variables (excerpt)

- `DJANGO_SECRET_KEY` — auto-generated on first setup (create-once)
- `DEBUG` — `1` for dev, `0` for prod
- **Database**
   - `DB_ENGINE` — `django.db.backends.sqlite3` or `django.db.backends.mysql`
   - `DB_NAME` — path (SQLite) or DB name (MySQL)
   - `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD` (MySQL)
- **Security / Prod**
   - `ALLOWED_HOSTS` — comma-separated hostnames
   - `CSRF_TRUSTED_ORIGINS` — comma-separated origins incl. scheme (e.g. `https://…`)
   - `SITE_URL` — canonical site URL
   - `SECURE_SSL_REDIRECT`, `SECURE_HSTS_SECONDS`, `SECURE_HSTS_INCLUDE_SUBDOMAINS`, `SECURE_HSTS_PRELOAD`
   - `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`
   - `SECURE_PROXY_SSL_HEADER`, `USE_X_FORWARDED_HOST`
- **X (Twitter) Integration**
   - `X_CLIENT_ID`, `X_CLIENT_SECRET`, `X_REDIRECT_URI`
   - `X_PUBLISHER_REDIRECT_URI` (optional)
   - `X_API_BEARER_TOKEN` (optional fallback)
   - `X_POST_ON_APPROVAL` — `1` to auto-post on approval
   - `X_OAUTH_SCOPES` — defaults to tweet/read scopes

---

## Roles & Permissions

Groups are created idempotently by:
- Post-migrate hook in `newsfeed.apps.NewsfeedConfig`
- Management command: `python manage.py setup_roles`

Cascading role assignment via signals:
- Every new User is added to Reader
- Creating Editor/Journalist profiles adds those groups (and Reader)
- Article submission/approval sends notifications (publisher-scoped)

Notable permissions:
- `can_approve_article` — editors approve publisher articles
- `can_send_newsletter` — journalists send newsletters
- `can_moderate_comment` — editors hide/unhide comments

---

## X (Twitter) Integration

### What it does
- Users can connect X in **User Settings → X**
- Publishers can connect X in **Publisher Dashboard → X**
- When enabled, the app can post on article approval

### Auth flow
- OAuth 2.0 with PKCE for user/publisher connections
- Bearer token fallback if configured in `.env`

### Operational notes
- `X_POST_ON_APPROVAL=1` enables auto-post on approval
- Credential refresh is handled when token expiry is detected
- Tweet failures never block content persistence

---

## API Overview (Summary)

| Purpose | Method | Path |
|---------|--------|------|
| List approved articles | GET | `/api/articles/` |
| Filter by publisher | GET | `/api/articles/?publisher=<slug or id>` |
| Filter by journalist | GET | `/api/articles/?journalist=<slug or id>` |
| Filter by reader subs | GET | `/api/articles/?reader_id=<id>` |
| XML output | GET | `/api/articles/?format=xml` |

---

## Key URLs

- Home: `/`
- Publisher home: `/publisher/<slug>/`
- Publisher dashboard: `/publisher/<slug>/dashboard/`
- Journalist page: `/journalist/<slug>/`
- Add article: `/articles/<slug>/add/` (use `slug=independent` for no publisher)
- User settings: `/user/settings/…`
- Password reset: `/password-reset/`

---

## Development Tips

- Run tests: `python -m pytest -q`
- Collect static (prod): `python manage.py collectstatic`
- Admin: `/admin/` (create via setup or `createsuperuser`)
- Emails: printed to console (Email backend to be implemented at later date)

---

## Notable Behaviors

- Approval and moderation are **publisher-scoped**
- Article `updated_date` changes only when content changes
- Publisher and journalist slugs auto-deduplicate
- Membership-based posting rights (not editor role)
- TinyMCE uploads handled at `/tinymce/upload/`

---

## Limitations / Known Gaps

- No pagination on large article/comment lists
- Minimal analytics/reporting
- Synchronous media processing (no queue)
- No rate limiting on auth/reset endpoints

---

## License

For educational use.

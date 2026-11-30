# উদ্বৃত্ত (Udbritto)

Connects restaurants in Bangladesh that have surplus food with nearby NGOs, orphanages and kitchens. Full roadmap: [docs/PLAN.md](docs/PLAN.md).

```
apps/api   FastAPI + SQLAlchemy (async) + Alembic, Postgres (Neon in prod)
apps/web   React + Vite + Tailwind PWA, Bangla-first (react-i18next)
```

## Local development

Needs: `uv`, Node 24+, and a local Postgres 16+ (PostGIS is needed from Phase 1).

```bash
cp apps/api/.env.example apps/api/.env      # set DATABASE_URL to your local user
createdb udbritto && createdb udbritto_test
cd apps/api && uv sync && uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

```bash
cd apps/web && npm install && npm run dev   # http://localhost:5173, proxies /api to :8000
```

In dev, OTP codes are printed to the API log (`SMS to +880…: Udbritto কোড: 123456`) rather than sent by SMS.

## Checks

```bash
cd apps/api && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests && uv run pytest -q
```

Listing-parser eval (real Claude calls, needs `ANTHROPIC_API_KEY`; run before any prompt or model change, target ≥90% per field):

```bash
cd apps/api && RUN_EVAL=1 uv run pytest tests/eval -s
```

```bash
cd apps/web && npm run lint && npm run build
```

New migration after changing models: `uv run alembic revision --autogenerate -m "what changed"`. CI runs `alembic check` to catch models without a migration.

## Deploying (one-time setup)

1. **Neon:** create a project with a `udbritto` database. Use the *pooled* connection string for Cloud Run and the *direct* one for migrations (`?ssl=require`).
2. **Domains:** the refresh cookie is `SameSite=Lax`, so the web app and the API must share one registrable domain, e.g. `app.udbritto.com` (Cloudflare Pages) and `api.udbritto.com` (Cloud Run domain mapping). A `*.pages.dev` + `*.run.app` pair will **not** keep users logged in.
3. **Cloud Run** service `udbritto-api` env vars: `ENV=prod`, `DATABASE_URL` (pooled), `JWT_SECRET`, `OTP_SECRET` (64 random chars each, e.g. `openssl rand -hex 32`), `COOKIE_SECURE=true`, `CORS_ORIGINS=["https://app.udbritto.com"]`, `WEB_URL=https://app.udbritto.com`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_DOCS_BUCKET`, plus the ones in the [runbook](docs/RUNBOOK.md#production-config-checklist).
4. **Cloudflare R2:** a **private** bucket for verification docs (no public access), with a CORS rule allowing `PUT` and `Content-Type` from the web app origin (browsers upload straight to R2 with presigned URLs). Create an R2 API token scoped to that bucket.
5. **Cloudflare Pages** project `udbritto` (direct upload).
6. **GitHub:** create environments `production` (required reviewers on) and `staging`, add to each the secrets and variables listed at the top of `.github/workflows/deploy.yml`, then set the repo variable `DEPLOY_ENABLED=true`. Deploys run only after CI passes: push to `main` → production, push to `staging` → staging.
7. **Staging** (same steps, separate everything): a Neon branch `staging` (its own pooled + direct URLs), a Cloud Run service `udbritto-api-staging` with its own secrets, `ENV=prod`, `EMAIL_BACKEND=resend` sending only to a test inbox, and `CORS_ORIGINS` set to the staging web origin. The web app deploys as the Pages preview of branch `staging` (`PAGES_BRANCH=staging`); give it a custom domain like `staging.udbritto.com` with the API at `api-staging.udbritto.com`, so the refresh cookie still shares one site.

Before real users: add an SMS gateway backend in `apps/api/app/services/sms.py` (only the dev console backend exists today).

Production operations (remaining env vars, Cloud Scheduler, backups and the restore drill, fees and invoices, the weekly pilot review, privacy requests): [docs/RUNBOOK.md](docs/RUNBOOK.md). Printable Bangla onboarding guide: [docs/pilot-guide-bn.md](docs/pilot-guide-bn.md).
# Udbritto

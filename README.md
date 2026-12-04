# উদ্বৃত্ত (Udbritto)

**A food-rescue marketplace for Bangladesh.** Restaurants post surplus food, either donated or sold cheaply. Verified NGOs, orphanages and community kitchens nearby claim it, agree on transport, and confirm what arrived.

The app is Bangla-first with an English toggle. It is an installable PWA built for low-end Android phones on patchy data.

## Features

- **Listings with an AI parser.** A restaurant types or speaks a description in Bangla or Banglish. Claude turns it into a draft listing, and the manager reviews it before posting.
- **Map browsing.** Listings appear on a MapLibre map. Locations are blurred until a request is accepted.
- **Needs.** Recipients post what they need (for example "dinner for 80 children"). Nearby restaurants get alerts when a listing matches.
- **Orders.** An order moves through request → accept → transport agreed → ready → picked up → received. It includes an order chat, a handover code, and a condition check on arrival. Short or unsafe deliveries go to a dispute.
- **Food-safety rules.** Pickup deadlines are capped by storage type (hot-held, ambient, chilled, sealed, produce). Allergen tags and a hygiene checklist are required.
- **Verification.** Sign-up uses phone OTP and email. Each organisation uploads documents, and an admin approves it. Only approved organisations can trade.
- **Trust and impact.** Ratings and reliability scores are shown per organisation. A public impact page shows meals, kg, taka saved and CO₂e.
- **Bangla assistant.** An in-app chat answers how-to questions and finds offers. It runs on a Gemini/OpenRouter fallback chain.
- **Notifications.** Users get web push and an in-app bell, and email reminders run as scheduled jobs.
- **Fees and invoices.** Payment happens off-platform (cash or bKash). A platform fee, 0% during the pilot, applies only to sales and is invoiced monthly.
- **Admin tools.** Admins handle organisation approval, disputes, users, invoices, relief zones, metrics and the audit log.

## Tech stack

| Part | Stack |
|---|---|
| API (`apps/api`) | Python 3.13, FastAPI, SQLAlchemy 2 (async, asyncpg), Alembic, Pydantic Settings, PyJWT, Anthropic SDK, pywebpush, boto3 (Cloudflare R2), Sentry. Managed with `uv` |
| Database | Postgres 16+ (Neon in production, through PgBouncer pooling). Distances use plain lat/lng with haversine, so PostGIS is not needed |
| Web (`apps/web`) | React 19, React Router, Vite, Tailwind 4, react-i18next, MapLibre, vite-plugin-pwa. TypeScript, linted with oxlint |
| Hosting | API on Google Cloud Run, web on Cloudflare Pages, files in Cloudflare R2 |

## Repository layout

```
apps/api/
  app/
    main.py        app wiring: middleware, routers mounted under /api
    config.py      settings (env / .env)
    models/        SQLAlchemy models and status enums
    schemas/       Pydantic request/response models
    routers/       one router per domain (auth, orgs, listings, needs, orders, ai, assistant, …)
    services/      domain logic (matching, notify, fees, listing_parser, safety_rules, …)
    demo_seed.py   demo accounts and data
  alembic/         migrations
  tests/           pytest suite (real Postgres); tests/eval/ = live LLM evals
apps/web/
  src/
    App.tsx        route table
    api/client.ts  typed API client
    routes/        one file per page
    components/    reusable widgets
    locales/       bn.json (default), en.json
  e2e/             Playwright tests
docs/              roadmap, runbook, demo guide, Bangla pilot guide
```

## Getting started

You need [`uv`](https://docs.astral.sh/uv/), Node 24+ and a local Postgres 16+.

**1. Create the databases and start the API**

```bash
createdb udbritto && createdb udbritto_test
cp apps/api/.env.example apps/api/.env      # set DATABASE_URL to your local user
cd apps/api && uv sync && uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

**2. Start the web app** (in a second terminal)

```bash
cd apps/web && npm install && npm run dev   # http://localhost:5173, proxies /api to :8000
```

**3. (Optional) Load demo data**

```bash
cd apps/api && uv run python -m app.demo_seed
```

This creates fictional Dhaka restaurants, NGOs and orders at every stage, with logins for each role. Account names and a 5-minute tour are in [docs/DEMO.md](docs/DEMO.md).

### Local development notes

- OTP codes are printed to the API log (`SMS to +880…: Udbritto কোড: 123456`) instead of being sent by SMS. Emails are also printed to the log (`EMAIL_BACKEND=console`).
- `.env.example` documents every setting. These are optional in development:
  - `GEMINI_API_KEY` and/or `OPENROUTER_API_KEY` enable the listing parser (`LISTING_PARSE_ROUTES`) and the assistant.
  - `GEMINI_API_KEY` / `OPENROUTER_API_KEY` enable the assistant.
  - `VAPID_*` enables web push (without it you get the bell only).
  - `R2_*` enables document and photo uploads.

## Tests and checks

These mirror CI (`.github/workflows/ci.yml`).

**API** (from `apps/api`):

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
uv run alembic upgrade head && uv run alembic check   # models must match migrations
uv run pytest -q
```

**Web** (from `apps/web`):

```bash
npm run lint && npm run build && npm test
```

**End-to-end tests** (Playwright, from `apps/web`):

```bash
npm run e2e
```

**Listing-parser eval.** This makes real calls down `LISTING_PARSE_ROUTES` and needs `GEMINI_API_KEY`/`OPENROUTER_API_KEY`. Run it before any prompt or model change; the target is ≥90% accuracy per field.

```bash
cd apps/api && RUN_EVAL=1 uv run pytest tests/eval -s
```

After changing models, create a migration and review it:

```bash
uv run alembic revision --autogenerate -m "what changed"
```

## Deploying (one-time setup)

1. **Neon:** create a project with a `udbritto` database. Use the *pooled* connection string for Cloud Run and the *direct* one for migrations (`?ssl=require`).
2. **Domains:** the refresh cookie is `SameSite=Lax`, so the web app and the API must share one registrable domain, for example `app.udbritto.com` (Cloudflare Pages) and `api.udbritto.com` (Cloud Run domain mapping). A `*.pages.dev` + `*.run.app` pair will **not** keep users logged in.
3. **Cloud Run:** create the service `udbritto-api` with these env vars:
   - `ENV=prod`
   - `DATABASE_URL` (the pooled string)
   - `JWT_SECRET` and `OTP_SECRET`, 64 random characters each (for example `openssl rand -hex 32`)
   - `COOKIE_SECURE=true`
   - `CORS_ORIGINS=["https://app.udbritto.com"]` and `WEB_URL=https://app.udbritto.com`
   - `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_DOCS_BUCKET`
   - the rest listed in the [runbook](docs/RUNBOOK.md#production-config-checklist)
4. **Cloudflare R2:** create a **private** bucket for verification documents, with no public access. Add a CORS rule that allows `PUT` and `Content-Type` from the web app origin, because browsers upload straight to R2 with presigned URLs. Create an R2 API token scoped to that bucket.
5. **Cloudflare Pages:** create the project `udbritto` (direct upload).
6. **GitHub:** create the environments `production` (with required reviewers) and `staging`. Add to each the secrets and variables listed at the top of `.github/workflows/deploy.yml`, then set the repo variable `DEPLOY_ENABLED=true`. Deploys run only after CI passes: a push to `main` deploys to production, and a push to `staging` deploys to staging.
7. **Staging:** repeat these steps with everything separate:
   - a Neon branch `staging` with its own pooled and direct URLs
   - a Cloud Run service `udbritto-api-staging` with its own secrets and `ENV=prod`
   - `EMAIL_BACKEND=resend`, sending only to a test inbox
   - `CORS_ORIGINS` set to the staging web origin

   The web app deploys as the Pages preview of the `staging` branch (`PAGES_BRANCH=staging`). Give it a custom domain such as `staging.udbritto.com`, with the API at `api-staging.udbritto.com`, so the refresh cookie still shares one site.

> **Before real users:** add an SMS gateway backend in `apps/api/app/services/sms.py`. Only the development console backend exists today.

## Documentation

| Doc | What's in it |
|---|---|
| [docs/PLAN.md](docs/PLAN.md) | Product definition and phased roadmap (code comments refer to it as "PLAN Phase N") |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Production config, Cloud Scheduler jobs, backups and restore drill, fees and invoices, privacy requests |
| [docs/DEMO.md](docs/DEMO.md) | Demo seed, logins and a guided tour |
| [docs/pilot-guide-bn.md](docs/pilot-guide-bn.md) | Printable Bangla onboarding guide for pilot users |
| [.claude/docs/architectural_patterns.md](.claude/docs/architectural_patterns.md) | Code conventions: layering, auth and roles, state machines, notifications, testing |

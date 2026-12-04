# Udbritto (উদ্বৃত্ত)

Food-rescue marketplace for Bangladesh: restaurants post surplus food (sold cheaply or donated),
verified NGOs, orphanages and community kitchens claim it, agree transport, and confirm receipt.
Bangla-first UI, with an AI listing parser and an in-app assistant, both on one Gemini/OpenRouter fallback chain
(`app/services/llm.py`).
Roadmap and phase numbers referenced in code comments ("PLAN Phase N"): `docs/PLAN.md`.

## Tech stack

- **API** (`apps/api`): Python 3.13, FastAPI, SQLAlchemy 2 async + asyncpg, Alembic, Pydantic
  Settings, PyJWT, Anthropic SDK, pywebpush, boto3 (Cloudflare R2), Sentry. Managed with `uv`.
- **DB**: Postgres (Neon in prod, pooled via PgBouncer — see `apps/api/app/db.py:7`).
  No PostGIS: plain lat/lng + haversine (`apps/api/app/models/__init__.py:63`).
- **Web** (`apps/web`): React 19, React Router, Vite, Tailwind 4, react-i18next, MapLibre,
  vite-plugin-pwa (offline + web push). TypeScript, linted with oxlint.
- **Deploy**: API on Cloud Run, web on Cloudflare Pages, docs in a private R2 bucket
  (`.github/workflows/deploy.yml`). They must share one registrable domain for the refresh cookie.

## Key directories

```
apps/api/app/
  main.py          App wiring: middleware order, all routers mounted under /api (main.py:29-51)
  config.py        Settings (env/.env), cached via get_settings() (config.py:75)
  db.py            Async engine + get_session dependency
  deps.py          Auth/role dependencies: current_user, admin_user, trading_org
  ratelimit.py     Per-IP ASGI rate limit (in-memory; see its shortcut note)
  models/          All SQLAlchemy models + status/enum tuples in one module
  schemas/         Pydantic request/response models per domain (*In / *Out)
  routers/         One APIRouter per domain (auth, orgs, listings, needs, orders, ai,
                   assistant, notifications, fees, admin, jobs)
  services/        Domain logic with no HTTP concerns (auth, matching, notify, fees,
                   listing_parser, assistant, safety_rules, transport, sms, storage)
  assistant/kb_bn.md  Bangla knowledge base fed to the assistant's system prompt
apps/api/alembic/  Migrations (versions/ named YYYYMMDD_<rev>_<slug>.py)
apps/api/tests/    pytest suite against a real Postgres; tests/eval/ = live LLM evals
apps/web/src/
  App.tsx          Route table (lazy-loaded routes)
  api/client.ts    Typed API client, shared enums/types, token refresh, SSE reader
  auth.tsx         AuthProvider / useAuth
  i18n.ts, locales/{bn,en}.json   Translations (bn default)
  ui.ts            Shared Tailwind class strings (input, primaryBtn, card, ...)
  routes/          One file per page;  components/  reusable widgets
docs/              PLAN.md (roadmap), RUNBOOK.md (prod ops), pilot-guide-bn.md
```

## Commands

Local setup (needs `uv`, Node 24+, Postgres 16+; DBs `udbritto` and `udbritto_test`):

```bash
cp apps/api/.env.example apps/api/.env
cd apps/api && uv sync && uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000     # API
cd apps/web && npm install && npm run dev            # web on :5173, proxies /api → :8000
```

`.claude/launch.json` defines `api` and `web` preview servers for the same two commands.
In dev, OTP codes are printed to the API log (console SMS backend, `app/services/sms.py:8`).
Demo accounts and data for presentations: `uv run python -m app.demo_seed` (see `docs/DEMO.md`).

API checks (mirror CI, `.github/workflows/ci.yml:28-34`; run from `apps/api`):

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
uv run alembic upgrade head && uv run alembic check   # models must match migrations
uv run pytest -q                                        # single: uv run pytest tests/test_orders.py -k name
RUN_EVAL=1 uv run pytest tests/eval -s                  # live LLM eval; run before prompt/model changes
```

Web checks (from `apps/web`): `npm run lint && npm run build` (build runs `tsc -b`).

After changing models: `uv run alembic revision --autogenerate -m "what changed"`, then review it.

## Things that bite

- Every listing/order write must depend on `trading_org` (approved orgs only) — `app/deps.py:39`.
- Error responses are snake_case codes (`HTTPException(409, "invalid_transition")`); the web app
  renders them via `errors.<code>` in `locales/*.json`. Add the key to **both** locale files.
- Status/enum values live in three places that must stay in sync: model tuples + CheckConstraints
  (`app/models/__init__.py:48`), Pydantic `Literal`s (`app/schemas/orders.py:10`), and TS consts
  (`apps/web/src/api/client.ts:6`).
- Money is whole taka as `int`; `0` price means donation (`app/models/__init__.py:165`).
- Tests use a real Postgres DB; schema is rebuilt per session and every table truncated per test
  (`tests/conftest.py:31-44`). `ENV=test` disables the per-IP rate limiter.
- Never log or send PII to Sentry (`app/main.py:24`).
- `shortcut:` comments mark known, deliberate limits — read them before "fixing" that code.

## Additional documentation

Check these when the task touches the topic:

- `.claude/docs/architectural_patterns.md` — layering, dependency injection, auth/roles, state
  machines, locking, rate limits, notifications, AI integration, testing and frontend conventions.
- `docs/PLAN.md` — product roadmap and per-phase scope (referenced as "PLAN Phase N").
- `docs/RUNBOOK.md` — production config checklist, Cloud Scheduler jobs, backups, fees/invoices,
  privacy requests.
- `docs/pilot-guide-bn.md` — Bangla onboarding guide for pilot users (product wording reference).
- `README.md` — one-time deploy setup (Neon, domains, Cloud Run env vars, R2 CORS, Pages).

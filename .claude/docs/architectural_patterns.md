# Architectural patterns

Patterns that recur across multiple files. Paths are relative to `apps/api/` unless they start
with `apps/web/`.

## Backend

### Layering: router → service → model
- Routers (`app/routers/*.py`) own HTTP: dependencies, validation via schemas, status codes,
  commits. Services (`app/services/*.py`) hold domain logic and take an `AsyncSession` plus plain
  values; they never import FastAPI's request objects.
- Services signal failure with their own exceptions carrying a code, which routers translate:
  `AuthError` (`app/services/auth.py:20`, mapped in `app/deps.py:21` and
  `app/routers/orders.py:338`), `ParseError` (`app/services/listing_parser.py:97`, caught in
  `app/routers/ai.py:55`), `SafetyError` (`app/services/safety_rules.py:38`, caught in
  `app/routers/listings.py:75`).
- All models live in one module, `app/models/__init__.py`; schemas are split per domain
  (`app/schemas/listings.py`, `orders.py`, `needs.py`, ...).

### Dependency injection via FastAPI `Depends`
- DB session: `get_session` (`app/db.py:16`), injected into every route; tests swap it with
  `app.dependency_overrides` (`tests/conftest.py:28`).
- Settings: `get_settings()` is `lru_cache`d (`app/config.py:75`) and called where needed rather
  than passed around; tests monkeypatch attributes on the cached instance
  (`tests/conftest.py:56`).
- Authorization is layered dependencies in `app/deps.py`: `current_user` (13) → `admin_user` (33)
  and `trading_org` (39). Router-wide guards are set on the `APIRouter`
  (`app/routers/admin.py:36`, `app/routers/jobs.py:22` with a shared-secret header,
  `app/routers/jobs.py:16`).

### Router conventions
- One `APIRouter(prefix=..., tags=[...])` per domain (e.g. `app/routers/listings.py:31`,
  `orders.py:42`, `needs.py:16`), all mounted under `/api` in `app/main.py:41-51`.
- Request bodies are `*In` schemas, responses `*Out` schemas with
  `ConfigDict(from_attributes=True)` (`app/schemas/listings.py:38`, `app/schemas/needs.py:27`).
  Input bounds are enforced with `Field(min_length/ge/le/max_length)` on every user-supplied field.
- Errors: `HTTPException(status, "snake_case_code")` — e.g. `not_found`, `invalid_transition`,
  `org_not_verified`, `too_many_requests` (`app/routers/admin.py:58-89`, `app/deps.py:45`). The
  code is the contract with the web app's `errors.*` translations.
- Routers commit explicitly with `await db.commit()`; there is no unit-of-work middleware.

### Status as a constrained string + explicit transitions
- Each status set is a module-level tuple used in a `CheckConstraint`
  (`app/models/__init__.py:48-56`, `129-147`, `193-200`, `221-244`) and mirrored by a Pydantic
  `Literal` (`app/schemas/orders.py:10-25`).
- Transitions are guarded by a helper that checks who is acting and the current status, raising
  `403 wrong_side` / `409 invalid_transition` (`app/routers/orders.py:136`, used ~10 times in that
  file); admin review does the same for orgs (`app/routers/admin.py:84-89`).

### Row locking for concurrent writes
- Any read-modify-write of a contested row loads it with `with_for_update=True`:
  `app/routers/listings.py:148`, `needs.py:65`, `orders.py:110`, `admin.py:82,115,142,183`,
  `app/services/auth.py:100,175`.

### Layered rate limits
- Global per-IP ASGI middleware (`app/ratelimit.py:15`, wired in `app/main.py:30`, disabled when
  `ENV=test`).
- Domain limits counted from DB rows, thresholds in `Settings`, all returning
  `429 too_many_requests`: OTP per phone/IP (`app/services/auth.py:59-68`), AI parses per org
  (`app/routers/ai.py:46`), assistant messages per user (`app/routers/assistant.py:43`).

### Audit log for privileged or sensitive actions
- `AuditLog(actor_id, action="domain.verb", entity_id, detail)` rows are added alongside the
  change: `app/routers/admin.py:94,122,149,196,239`, `app/routers/auth.py:193`,
  `app/routers/ai.py:49`.

### Notifications
- One entry point, `notify(db, org_ids, type_, payload)` (`app/services/notify.py:130`), which
  stores the notification and sends web push; text is rendered per user language from the type
  and payload (`app/services/notify.py:72`). Callers: `app/routers/orders.py:133` (via `_tell`),
  `app/routers/admin.py:102`, `app/routers/jobs.py:54`.
- Anything run after `commit()` (notify, `alert_needs`, `_tell`) is wrapped in
  `after_commit(...)` (`app/services/effects.py`): it logs and reports to Sentry but never fails
  the already-successful request.

### Create endpoints: idempotency and pagination
- `POST` creates accept an optional `Idempotency-Key` (UUID): depend on `idempotency_key`, call
  `replay()` first, `remember()` before the commit (`app/idempotency.py`; wired in
  `routers/orders.py` `request_order`/`request_group`).
- New list endpoints use cursor pagination: `Depends(page_params)` + `paginate()` returning
  `Page[...]` (`app/pagination.py`; web type `Page<T>` in `client.ts`).

### Scheduled jobs
- `POST /api/internal/jobs/<name>` behind `X-Job-Secret`; the body runs through `_run()`, which
  writes a `job_runs` row. Add every job to `INTERVALS` so `GET /api/internal/jobs/health`
  (public, for UptimeRobot) 503s when it goes stale (`app/routers/jobs.py`).

### Logs, health and headers
- `app/logs.py`: JSON lines in prod with `request_id` (from `X-Cloud-Trace-Context`); one
  `request` line per call with the route template, never query strings, bodies, phones or emails.
- `/api/health` = liveness, `/api/health/ready` = DB reachable in 2 s (deploy smoke test).
- Client IP for limits: `client_ip()` (`app/ratelimit.py`), never `request.client`.

### Migrations: expand, then contract
- Deploys migrate *before* the new revision takes traffic, and the old revision keeps serving
  until the smoke test passes, so each migration must work with the code before it: add
  nullable/defaulted columns and new tables freely; to rename/drop/tighten, first ship code that
  stops using the old shape, then remove it in a later release.

### Pluggable external backends selected by settings
- SMS backend chosen by `settings.sms_backend` (`app/services/sms.py:8`); R2 presigned uploads in
  `app/services/storage.py`, so browsers upload directly and the API never streams files.

### LLM integration
- Listing parser: `LISTING_PARSE_ROUTES` through the shared chain in `app/services/llm.py`, JSON mode
  with the `ListingDraft` schema in the prompt; a reply that fails validation falls to the next route.
- Assistant (chatbot): provider fallback chain from `COPILOT_LLM_ANSWER_ROUTES`
  (`app/config.py:49`), parsed by `routes()` (`app/services/assistant.py:302`). Each model call
  tries routes in order via OpenAI-compatible chat completions (`_complete`, `assistant.py:327`);
  all failing raises `LLMError`, which the router turns into an `ai_failed` event. Tool schemas
  come from the Anthropic SDK's `beta_async_tool` objects, so adding a tool to
  `Tools.runnable()` is enough.
- AI output is never trusted directly: drafts pass through `apply_safety` against DB safety rules
  (`app/services/listing_parser.py:101`, `app/routers/ai.py:57`), and assistant tools are scoped
  to the caller's user/org (`app/services/assistant.py:84-291`).
- Assistant replies go out as SSE over POST (`app/routers/assistant.py:26,81`), read on the web
  with fetch + stream reader (`apps/web/src/api/client.ts:511-533`).
- Prompt or model changes must be checked with the eval suite (`tests/eval/`, `RUN_EVAL=1`).

### Known shortcuts
- Deliberate limits are marked `shortcut: <limit>, <when to upgrade>` (`app/ratelimit.py:4`,
  `app/models/__init__.py:63`, `app/services/sms.py:11`). Respect them unless the task is to
  upgrade that piece.

## Testing

- Integration tests through the real app with `httpx.AsyncClient(ASGITransport(app))`
  (`tests/conftest.py:71`) against a real Postgres; schema recreated once per session, tables
  truncated before every test (`tests/conftest.py:31-44`).
- External effects are faked with fixtures/monkeypatch (`sms` fixture, `tests/conftest.py:59`).
- Test files reuse each other's helpers and fixtures instead of a shared factory module:
  `login`/`signup`/`review` from `tests/test_orgs.py:25-32`, `orgs`/`post_listing` from
  `tests/test_orders.py`, imported in `tests/test_listings.py:10`, `test_assistant.py:14`,
  `test_fees.py:13`, `test_matching.py:8`.

## Frontend (`apps/web/src`)

- **Single API module**: all HTTP goes through `api/client.ts` (`request` at 345, `post` at 382),
  which also exports the shared enum consts and TS types mirroring the backend
  (`api/client.ts:3-102`). Access token lives in memory only; on 401 it calls `refresh()` (httpOnly
  cookie) once and retries (`api/client.ts:343-366`). Failures surface as `ApiError(code, status)`
  (`api/client.ts:332`).
- **Error display**: components render `t(\`errors.${code}\`, { defaultValue: t('errors.unknown') })`
  (`components/MatchCard.tsx:63`, `DocUpload.tsx:52`, `AiPaste.tsx:43`, `ListingForm.tsx:369`).
- **Auth**: React context in `auth.tsx` (`AuthProvider` 13, `useAuth` 32); pages guard themselves
  with `if (!user) return <Navigate to="/login" replace />` (`routes/AdminMetrics.tsx:24`,
  `routes/AdminOrg.tsx:47`).
- **i18n**: every user-visible string goes through `useTranslation` (30+ files); Bangla is default
  and fallback, choice persisted in `localStorage` (`i18n.ts:6-17`).
- **Styling**: shared Tailwind class strings imported from `ui.ts` (`input`, `primaryBtn`, `card`,
  `errorBox`) rather than wrapper components.
- **Code splitting**: routes are `lazy()`-loaded in `App.tsx:13`; heavy widgets (assistant chat)
  too (`App.tsx:33`).
- Dev server proxies `/api` to the API (`vite.config.ts:42`), matching the backend's single prefix.

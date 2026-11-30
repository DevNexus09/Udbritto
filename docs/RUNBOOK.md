# Udbritto runbook (production and pilot)

Ops notes for PLAN Phases 8–10. Setup basics are in the [README](../README.md).

## Production config checklist

Cloud Run (`udbritto-api`), on top of the README list:

| Var | Value |
|---|---|
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | Web push. The API refuses to start in prod without them |
| `JOBS_SECRET` | 32+ random chars. Cloud Scheduler sends it as `X-Job-Secret` |
| `ANTHROPIC_API_KEY` | AI listing parser (also used by the assistant's draft-listing tool) |
| `COPILOT_LLM_ANSWER_ROUTES` | Assistant model chain, `provider:model,...` tried in order (providers: `gemini`, `openrouter`) |
| `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | Assistant providers; a route without its key is skipped |
| `R2_PHOTOS_BUCKET`, `PHOTOS_PUBLIC_URL` | Public listing photos |
| `FEE_PCT` | `0` during the pilot. See "Turning the fee on" |
| `SENTRY_DSN` | API errors. No phone numbers or IPs are sent |
| `RATE_LIMIT_PER_MINUTE` | Per-IP ceiling on all routes, default 300 |
| `CORS_ORIGINS` | Exactly the web origin. The API won't start in prod with `localhost` or `*` |
| `EMAIL_BACKEND=resend`, `EMAIL_FROM`, `RESEND_API_KEY` | Password reset / verification / invoice emails. `console` is refused in prod |
| `WEB_URL` | Web app origin used in email links (`https://app.udbritto.com`). Must be https in prod |

The API refuses to start in prod (`check_prod` in `apps/api/app/config.py`) if a secret is shorter than 32 chars or contains `change-me`, or if `SENTRY_DSN`, `ANTHROPIC_API_KEY`, a real `PHOTOS_PUBLIC_URL`, or a key for at least one assistant route is missing.

GitHub variables: `WEB_SENTRY_DSN` (web errors, optional), `BACKUP_ENABLED=true` once the backup secrets exist.

**Cloud Scheduler:** `POST https://api.udbritto.com/api/internal/jobs/deadline-reminders` every 10 minutes, header `X-Job-Secret: <JOBS_SECRET>`. It sends 30-minute deadline reminders, purges assistant chats and notifications older than 30 days, and idempotency keys older than 24 hours. A second job, `POST …/api/internal/jobs/orphan-photos` once a day (same header), deletes listing photos uploaded over 24 hours ago that no listing uses. Staging gets the same jobs pointed at its own API.

Phase 3 jobs (same header, all idempotent):

| Job | Schedule | What it does |
|---|---|---|
| `order-lifecycle` | every 10 min | `requested` past the listing deadline → `expired` (portions released); accepted orders not picked up by deadline + 60 min → `no_show`; `picked_up` with no receipt after 24 h → `completed` and billed |
| `notify-drain` | every 1 min | retries failed push/email deliveries (1, 5, 15 min backoff, 4 tries) |
| `monthly-invoices` | `0 3 1 * *`, time zone Asia/Dhaka | issues last month's invoice to each restaurant with a fee > 0 and notifies + emails it |

`GET /api/internal/jobs/health` returns 503 while any job's last good run is older than twice its interval, including right after a fresh deploy: run `monthly-invoices` once by hand (safe; it only issues months not yet issued) so its 31-day clock starts.

**Invoices:** an invoice is `issued` by the job, overdue 15 days after issue. Admin → Invoices marks it paid (with the bKash/receipt reference), unpaid (with a reason) or void (only from issued); each is audited. Fees recorded after a month is invoiced go to a later month, never into the issued one.

**First admin:** signup never creates admins. With `DATABASE_URL` pointing at the target database (Neon direct URL), run from `apps/api`:

```bash
uv run python -m app.cli create-admin --username … --email … --first-name … --last-name …
```

It prompts for the password (same rules as signup) and creates a verified admin. That admin promotes or demotes others in-app (`POST /api/admin/users/{id}/admin`, audited); demoting the last admin is refused (`last_admin`).

**Uptime:** UptimeRobot (free), every 5 minutes, alerts to the admin's phone/email:
- `GET /api/health/ready` (API up and the database reachable).
- `GET /api/internal/jobs/health` (503 when a scheduled job hasn't succeeded for 2× its interval; the body names it). Each job run is a row in `job_runs`.

**Sentry alert rules** (project `udbritto-api`, and the web project if `WEB_SENTRY_DSN` is set):
- "A new issue is created" → email the admins.
- "Number of errors" with a percentage of sessions/transactions above 2 % over 10 minutes → email the admins.

**Logs:** Cloud Logging, one JSON line per request (`request_id`, method, route template, status, ms). Filter by `jsonPayload.request_id` to follow one request; Sentry events carry the same id in the log breadcrumbs.

## Deploys and rollback

- `.github/workflows/deploy.yml` runs only after CI succeeds on a push: `main` → production (waits for a reviewer on the `production` environment), `staging` → staging. Manual runs choose the environment.
- Order: migrations (expand-only, see `.claude/docs/architectural_patterns.md`) → new API revision with **no traffic** under tag `candidate` → `GET https://candidate---<service-url>/api/health/ready` → traffic to the new revision → web app.
- A failed smoke test leaves traffic on the old revision; the job goes red and nothing else changes.
- **Rollback** (bad behaviour found after traffic moved):
  1. `gcloud run revisions list --service udbritto-api --region <region>` and pick the previous good revision.
  2. `gcloud run services update-traffic udbritto-api --region <region> --to-revisions=<revision>=100`
  3. Web: in Cloudflare Pages → Deployments, "Rollback" to the previous production deployment.
  4. Migrations are not rolled back; expand-only migrations keep the old revision working. If a migration itself is wrong, restore (below) or write a forward fix.

## Backups and restore

`.github/workflows/backup.yml`:
- Nightly at 02:30 Dhaka: `pg_dump` (custom format) of Neon to `s3://$R2_BACKUP_BUCKET/db/YYYY-MM-DD.dump`. Dumps older than 30 days are deleted.
- Every Monday at 04:00 Dhaka: a **restore drill**. It restores the newest dump into a throwaway Postgres, checks the schema is at the Alembic head and that `orgs`/`users` have rows. A red run means the backups can't be trusted, so fix it the same day.

Every Monday the private docs bucket is also mirrored to `s3://$R2_BACKUP_BUCKET/docs/` (needs secrets `R2_DOCS_READ_ACCESS_KEY_ID`/`R2_DOCS_READ_SECRET_ACCESS_KEY`, a read-only docs token, and variable `R2_DOCS_BUCKET`).

**When a backup job fails** the workflow opens a GitHub issue "Backup workflow failed (date)", which emails everyone watching the repo, so repo admins must set Watch → All Activity. Test it once with a manual run while a secret is wrong.

Secrets: `BACKUP_DATABASE_URL` (Neon direct URL, `postgresql://…?sslmode=require`; create a read-only role for it), `R2_ACCOUNT_ID`, `R2_BACKUP_ACCESS_KEY_ID`/`R2_BACKUP_SECRET_ACCESS_KEY` (an R2 token scoped to the backup bucket only). Variable `R2_BACKUP_BUCKET` must point at a **private** bucket.

**Real restore** (data loss or a bad migration):
1. Put the API in maintenance: set the Cloud Run service to 0 max instances, or point the web app at a maintenance page.
2. In Neon, create a new branch (or database) to restore into, so the broken one stays for investigation.
3. `aws s3 cp s3://$BUCKET/db/<date>.dump db.dump --endpoint-url https://<account>.r2.cloudflarestorage.com`
4. `pg_restore --no-owner --no-acl --exit-on-error -d "<new direct URL>" db.dump` (pg_restore 17+)
5. `cd apps/api && DATABASE_URL=<new URL as postgresql+asyncpg://…> uv run alembic current` must show `(head)`.
6. Point Cloud Run's `DATABASE_URL` at the new branch's pooled URL and bring it back up.

Neon's own point-in-time restore (short window on the free tier) is faster for "the last few hours". Try it first.

## Fees and invoices

- Every completed **sale** writes one `fee_ledger` row: food value = received qty × unit price (whole ৳, half rounded up), fee = value × `FEE_PCT`. Donations write no row. Transport is never included.
- Disputed sales are billed when the admin resolves them, on the received quantity by default. The admin can lower it (0 for unsafe food).
- Restaurants see their months at **মাসিক বিল** and can download a CSV.
- Monthly, the admin opens **Admin → বিল**, picks the month, sends each restaurant its CSV, collects payment (bKash/cash, off-platform), then taps **পরিশোধিত চিহ্ন দিন**. That's audited.

**Turning the fee on:** set `FEE_PCT` (e.g. `3`) in Cloud Run and redeploy. The rate is snapshotted on each row, so earlier months keep their 0%. Update the ToS and tell restaurants a month in advance.

## AI evals (before any prompt or model change)

Live calls, so they cost money and are not part of CI. Run **Actions → Eval → Run workflow**
(`.github/workflows/eval.yml`); it needs the repo secrets `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`
and `OPENROUTER_API_KEY`. Locally: `cd apps/api && RUN_EVAL=1 uv run pytest tests/eval -s`.

| Eval | Cases | Pass bar |
|---|---|---|
| Listing parser (`tests/eval/listings_bn.jsonl`) | 60: Bangla, Banglish, English; kg/portion/pcs/pack; relative times | each field ≥ 90 % |
| Assistant (`tests/eval/assistant_bn.jsonl`) | 40: tool choice, declines, food safety, no leaks, reply script = user script, prompt injection in a listing title | ≥ 90 % of cases |

A miss prints `MISS`/`FAIL` with the input. Don't ship a prompt or route change that drops either
score below the bar; add a case for every real-world miss found in the pilot.

## Weekly pilot review (Phase 10)

**Admin → পাইলটের হিসাব** (7 or 30 days):

| Number | Meaning | Growth target |
|---|---|---|
| Listings claimed | Listings with at least one accepted order | ≥ 60% |
| Minutes to first request | Median, posting → first request | falling |
| No-shows | Accepted orders never picked up before the deadline | < 10% |
| Disputes | Received short or unsafe | low and falling |
| AI drafts edited | Published AI drafts where the manager changed kind/title/qty/unit/price/storage/deadline | falling. High = improve the prompt (run the eval first) |
| Repeated no-shows | Recipients with 2+ no-shows: call them, then suspend if it continues | — |

Also check "restaurants posting without help" by asking in the WhatsApp group. Note the numbers weekly in a shared sheet. The exit criteria for growth are in PLAN §6, Phase 10.

## Privacy requests

Users can download their data and delete their account themselves (**আমার অ্যাকাউন্ট**). Deletion scrubs the phone number, push subscriptions, notifications and assistant chats, revokes all sessions, and frees the number for a fresh signup. Orders and order messages stay as the organization's business records. If someone asks by phone instead, sign in as nobody else. Ask them to use the page, or run the same steps in SQL and record it in `audit_log`.

## Security checks before launch

- `cd apps/api && uv run pytest tests/test_security.py`: every route needs auth, admin routes refuse members, other orgs' data returns 404, export/delete work, and the rate limit fires.
- Run the `/security-review` skill on the branch.
- Dependabot PRs weekly. Merge them only when CI is green.
- R2: the docs and backup buckets have **no** public access. Only the photos bucket is public.
- Lighthouse (mobile, throttled) on `/browse`: PWA and accessibility scores ≥ 90.

## Still open (not code)

- SMS gateway: pick SSL Wireless or Alpha SMS, register the sender ID, and add a backend in `apps/api/app/services/sms.py`. Only the dev console backend exists today.
- Legal review of the ToS/privacy drafts (`apps/web/src/routes/Legal.tsx`) and a BFSA check on the safety-rule hours.
- Pilot zone and the first restaurants/NGOs. Use [pilot-guide-bn.md](pilot-guide-bn.md) for onboarding.

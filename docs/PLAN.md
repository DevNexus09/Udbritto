# Udbritto (উদ্বৃত্ত): From Idea to Production

## Context

Restaurants in Bangladesh throw away cooked meals they didn't serve and ingredients they won't use, while NGOs, orphanages and community kitchens nearby are short of affordable food. Udbritto connects the two sides. Restaurants post surplus food as a donation or at a discount. Recipients find it on a map, agree a price and transport, pick it up, and record what actually arrived. The project folder (`/Users/cipherpirate/Projects/Udbritto`) is empty, so this is a greenfield build.

**Decisions made with you:**

| Topic | Decision |
|---|---|
| Platform | PWA (installable web app). Android-first, low-end phones, patchy data |
| Stack | **React + Tailwind** (Vite SPA, TypeScript) frontend + **FastAPI** (Python) backend |
| Assistant | In-app **Bangla AI assistant** (chat), limited to Udbritto: how-to help, finding offers, drafting listings/needs |
| Launch area | One Dhaka zone (e.g. Gulshan/Banani or Dhanmondi) |
| Payments | Off-platform (cash/bKash between the two parties). The app records agreed amounts, and the platform fee is invoiced monthly |
| Verification | Phone OTP + document upload + manual admin approval |
| AI | Claude API turns Bangla/Banglish text into a draft listing. The manager always reviews it before posting |
| Riders | Self-arranged. The app estimates cost and records the agreed amount |
| Notifications | Web push + in-app bell |
| Food safety | Hard rules (automatic deadline caps, required fields) + hygiene checklist + condition check on arrival |
| UI language | Bangla by default (Bangla numerals, ৳) with an English toggle |
| Database | **Neon** Postgres + PostGIS. Files in Cloudflare R2. Auth (phone OTP) built into FastAPI |
| Budget | Under $25/month (free tiers) |
| Pace | Side project, no deadline. Phases are ordered by value, not dates |

---

## 1. Refined product definition

### Roles
- **Restaurant (donor/seller)**: posts listings and accepts or declines requests.
- **Recipient org**: NGO, orphanage or community kitchen. Browses offers, posts needs and places requests. A restaurant becomes a recipient when it buys ingredients.
- **Org staff**: several users per org (manager/staff). Managers approve money-related actions.
- **Admin**: verifies orgs, resolves disputes, edits rate tables and safety rules.

### Who can receive what (enforced on the server)
| Listing kind | Donation | Discounted sale | Eligible recipients |
|---|---|---|---|
| Cooked meals | yes | yes | Verified NGOs / orphanages / community kitchens only |
| Ingredients (whole veg, sealed spices, dry goods) | yes | yes | All of the above + verified restaurants |

### Gaps your idea didn't cover yet (filled with sensible defaults)
1. **Address privacy**: the map shows approximate locations (~300 m blur) until a request is accepted. The exact pin and phone number are revealed after that.
2. **Cancellations and no-shows**: each org has a reliability score (completed / accepted). Repeated no-shows are flagged to the admin. There are no financial penalties in v1.
3. **Disputes**: if the received quantity is below 90% of the agreed quantity, or the condition is marked "unsafe", the order goes to `disputed` with photos, and the admin reviews it. On sales, only the received quantity is billable.
4. **Liability**: restaurants accept a donor declaration (food was prepared and stored under the declared conditions). Recipients accept responsibility for handling after pickup. Both are written into the ToS. *Get local legal review before launch, including BFSA guidance and whether Bangladesh has a food-donor protection rule.*
5. **Impact metrics**: meals and kg rescued, ৳ saved, CO₂e avoided. These motivate restaurants and appeal to sponsors.
6. **Fee**: a configurable % on the food value of completed **sales** only. Donations and transport costs are never charged. Default 0% during the pilot, with a ledger in place so turning it on later is just a config change.

### Food-safety rules (admin-editable table, starting values)
| Storage | Max pickup deadline | Extra required fields |
|---|---|---|
| Hot-held (≥63 °C) | cooked_at + 4 h | cooked_at |
| Ambient cooked | cooked_at + 2 h | cooked_at |
| Chilled (≤5 °C) | cooked_at + 24 h | cooked_at |
| Sealed / packaged ingredient | printed expiry date | expiry date |
| Whole produce | restaurant-set, ≤ 72 h | — |

Also required: an allergen tags list (nuts, dairy, gluten, shellfish, egg, soy, beef/pork flags for religious needs) and a hygiene checklist tick. The recipient confirms condition on arrival (OK / concerns / unsafe) with an optional photo. *Check these values against BFSA guidance before the pilot. They are config values, not code.*

### Order lifecycle (state machine, enforced in the API)
```
requested → accepted → (transport_agreed) → ready_for_pickup → picked_up → received → completed
     ↘ declined     ↘ cancelled (either side, with reason)          ↘ disputed → resolved
listing: draft → active → (fully_claimed | expired | withdrawn)
```
"Expired" is computed from `deadline < now()` when rows are read, so no cron is needed to flip it. Transport agreement is a single record: the requester proposes the mode and cost, the other side accepts, and both timestamps are stored. An order can't reach `ready_for_pickup` until both sides have agreed.

---

## 2. Architecture

```
React SPA/PWA (CF Pages) ─HTTPS─▶  FastAPI (Cloud Run)  ──▶  Neon Postgres + PostGIS
   │  phone OTP login (FastAPI-issued JWT) ├─▶ BD SMS gateway (OTP only)
   │  MapLibre + OpenFreeMap tiles         ├─▶ Claude API (listing parsing)
   │  vite-plugin-pwa (Workbox) / web push ├─▶ OpenRouteService (travel time/distance matrix)
   └─ Cloudflare R2 (presigned uploads)    ├─▶ Web push (pywebpush + VAPID)
                                           └─ Cloud Scheduler → /internal/jobs/* (reminders)
```

| Layer | Choice | Why |
|---|---|---|
| Frontend | React + TypeScript + **Vite** + Tailwind CSS, React Router, TanStack Query (server state + caching), React Hook Form + Zod (forms), `react-i18next` (bn/en), `vite-plugin-pwa` (installable, offline cache of viewed listings) | Plain SPA as you asked. FastAPI does everything server-side, so no SSR is needed. Static build hosts free anywhere |
| Map | MapLibre GL + **OpenFreeMap** tiles (free, no key) | OSM's own tile servers forbid app traffic, and Google Maps costs money |
| Backend | FastAPI + Pydantic v2 + SQLAlchemy 2 + GeoAlchemy2 + Alembic, managed with `uv` | Your preferred stack. OpenAPI generated automatically |
| API contract | `openapi-typescript` generates TS types from FastAPI's `/openapi.json` | Frontend and backend types can't drift apart |
| DB | **Neon** serverless Postgres (free tier) + `CREATE EXTENSION postgis`. Use the pooled connection string with asyncpg. Neon **branches** give staging and per-PR preview databases | Your choice. Geo queries (`ST_DWithin`). The free tier scales to zero (first query after idle takes ~0.5 s) and has 0.5 GB storage, which is plenty for the pilot because photos live in R2 |
| Auth | Phone OTP owned by FastAPI: `otp_codes` table (phone, **hashed** code, expires 5 min, max 5 attempts), sent through a BD SMS gateway (SSL Wireless / Alpha SMS). Rate limits: 3 sends per phone per 15 min, plus a per-IP limit. On success it issues a short-lived JWT access token (15 min, PyJWT) and a rotating refresh token in an httpOnly Secure SameSite cookie, stored hashed in `refresh_tokens` | Neon has no phone auth, and this is ~150 lines with tests. Local SMS is about ৳0.35/OTP, the only small running cost. *shortcut: no social login. Add it if users ask.* |
| Files | **Cloudflare R2** (10 GB free, no egress fees) via `boto3` presigned PUT/GET URLs. Verification docs in a **private** bucket (admin-only, 5-min presigned GET), listing photos in a public bucket | Keeps documents private and sits next to the Cloudflare Pages frontend |
| Routing | OpenRouteService free tier (matrix API, about 2k req/day) | Travel time and distance. Results cached per (origin, dest) for 1 h |
| AI | Anthropic Python SDK, `claude-opus-5-5`, structured outputs | See §4 |
| Push | `pywebpush` + VAPID keys | Free. Works on Android Chrome, and on iOS when the PWA is installed |
| API hosting | Google Cloud Run (free tier, scales to zero) | Free at pilot volume. A cold start takes about 1–2 s |
| Web hosting | Cloudflare Pages (static SPA) | Free, commercial use allowed, SPA fallback routing to `index.html` |
| Monitoring | Sentry free tier (web + api), Cloud Run logs, UptimeRobot free | |
| CI | GitHub Actions | |

### Repo layout (monorepo)
```
udbritto/
  apps/web/            React + Vite + Tailwind PWA
    src/routes/        React Router pages (browse, listing, orders, needs, admin, chat)
    src/components/    shared UI (Bangla-first)
    src/api/           TanStack Query hooks over generated types
    src/locales/bn.json, en.json
  apps/api/
    app/main.py        FastAPI app, routers mounted
    app/routers/       orgs, listings, needs, orders, matches, admin, ai, assistant, push, jobs
    app/models/        SQLAlchemy models
    app/schemas/       Pydantic request/response models
    app/services/      safety_rules.py, matching.py, transport.py, listing_parser.py, assistant.py, push.py, fees.py
    alembic/
    tests/
  packages/api-types/  generated TS types
  .github/workflows/
```

---

## 3. Data model (Postgres)

| Table | Key columns |
|---|---|
| `orgs` | id, type (restaurant/ngo/orphanage/community_kitchen), name_bn, name_en, location `geography(Point)`, address, zone, verification_status (pending/approved/rejected/suspended), offers_delivery bool, reliability_score |
| `users` | id, phone (unique, E.164), org_id, role (manager/staff), locale, created_at |
| `otp_codes`, `refresh_tokens` | phone, code_hash, expires_at, attempts; user_id, token_hash, expires_at, revoked_at |
| `admins` | user_id |
| `verification_docs` | org_id, kind (trade_licence, bfsa_reg, ngo_reg, social_welfare_reg), storage_path, reviewed_by, reviewed_at, note |
| `listings` | id, org_id, kind (cooked_meal/ingredient), title_bn, description, quantity, unit (portion/kg/pcs/pack), qty_remaining, price_per_unit (0 = donation), audience, storage, cooked_at, expiry_date, allergens text[], pickup_from, deadline, photos text[], raw_input, ai_draft jsonb, status |
| `needs` | id, org_id, what (free text + category), quantity, unit, max_budget_total, window_start, window_end, transport_modes[], status |
| `orders` | id, recipient_org_id, group_id (links split pickups), status, created_by |
| `order_items` | order_id, listing_id, qty_requested, qty_accepted, unit_price_snapshot, qty_received, condition, receipt_photo |
| `transport_agreements` | order_id, mode (self/rider/restaurant_delivery), est_cost, agreed_cost, rider_name, rider_phone, proposed_by, accepted_by, accepted_at |
| `transport_rates` | mode (rickshaw/cng/bike/van), base, per_km (admin-editable) |
| `safety_rules` | storage, max_hours, required_fields |
| `fee_ledger` | order_id, food_value, fee_pct, fee_amount, invoice_month, paid_at |
| `push_subscriptions`, `notifications` | user_id, endpoint/keys; type, payload, read_at |
| `audit_log` | actor, action, entity, before/after jsonb, at |

Rules enforced in the DB: `qty_remaining >= 0` check constraint, and claim updates run as `UPDATE ... WHERE qty_remaining >= :qty` inside the order transaction (stops two requests taking the same last portions). GiST index on `orgs.location`. Partial index on active listings by deadline.

---

## 4. AI listing parser (Bangla → listing)

- **Flow:** the manager types or pastes, e.g. *"আজ রাতে ৪০ প্লেট চিকেন বিরিয়ানি বেঁচে গেছে, ১০টার মধ্যে নিতে হবে, প্লেট ৫০ টাকা"*. `POST /ai/parse-listing` returns a draft, and the form opens pre-filled with any unclear fields highlighted. The manager edits and publishes. The AI never publishes on its own.
- **Implementation** (`app/services/listing_parser.py`): Anthropic Python SDK, `client.messages.parse()` with a Pydantic `ListingDraft` schema (kind, title_bn, quantity, unit, price_per_unit, is_donation, storage, cooked_at, deadline, allergens, notes, `uncertain_fields: list[str]`). Model `claude-opus-5-5`, effort `low` (a short extraction task). Server-side `fallbacks: "default"` (beta `server-side-fallback-2026-07-01`) handles refusals. The system prompt includes today's date/time in Asia/Dhaka so the model can resolve "আজ রাত ১০টা" (tonight at 10).
- **After parsing:** the result goes through `safety_rules.py`. If the AI's deadline is past the cap, it's clamped and the clamp is shown to the manager.
- **Cost control:** rate limit of 30 parses per org per day, and the stable system prompt is cached. Cheaper option (your call): `claude-haiku-5-5` costs about 1/40 as much per token. Switch only if it scores the same on the eval below.
- **Eval:** `apps/api/tests/eval/listings_bn.jsonl` holds 50–100 real Bangla/Banglish/mixed-numeral messages with expected fields. A pytest script reports field-level accuracy. Run it before any prompt or model change.
- **Later:** voice input (Bangla speech-to-text) feeding the same endpoint.

---

## 4b. Bangla AI assistant (chat)

**Yes, build it, but keep it to Udbritto.** A general-purpose chatbot would cost money on questions that have nothing to do with food rescue and could give unsafe food advice. A focused assistant is far more useful to managers who type more easily than they navigate forms.

**What it does**
- Answers how-to and policy questions in Bangla/Banglish/English: how to post, how verification works, fees, safety rules, what to do on a dispute.
- Finds things: "ধানমন্ডিতে ৫০ জনের খাবার ২০০০ টাকার মধ্যে আছে?" (is there food for 50 people in Dhanmondi under ৳2000?) → calls the matcher and returns result cards.
- Reports status: "আমার আজকের অর্ডার কোথায়?" (where are my orders for today?) → the user's orders.
- Drafts listings or needs from a chat message and hands them to the normal review form (it reuses `listing_parser`).

**What it never does:** publish, accept, cancel, agree on money, or change anything on its own. Every write goes through a confirmation card the user taps. It politely declines off-topic questions and points medical or food-safety doubts to "don't serve it". Answers also come with a disclaimer about pricing/transport.

**Implementation** (`app/services/assistant.py`, `POST /assistant/chat`, streamed with SSE)
- OpenAI-style chat-completions with tool calls over a **route chain** (`COPILOT_LLM_ANSWER_ROUTES`, `provider:model,...`, providers `gemini` and `openrouter`): each model call tries the routes left to right and falls back on any error or after 20 s; a route without its API key is skipped. Default chain: Gemini Flash-Lite → an OpenRouter free model → a second Gemini model. The whole answer is capped at 45 s and 6 model rounds, then the user sees `ai_failed`; it stops early if the client disconnects. Tools are thin wrappers over existing services, always scoped to the caller's org on the server: `search_offers` (matching.py), `get_my_orders`, `get_my_listings`, `get_rules` (safety_rules + fee config), `draft_listing` / `draft_need` (return a draft, never save; `draft_listing` still uses the Claude listing parser). Tool failures reach the model only as `tool_error`. *(Changed from Claude Tool Runner to keep pilot cost near zero. Free OpenRouter models may log prompts, which the privacy page discloses.)*
- Knowledge: a short bn/en FAQ + rules doc (`apps/api/app/assistant/kb_bn.md`) in a cached system prompt. No vector DB at pilot size. *shortcut: FAQ goes straight into the prompt. Move to retrieval if it grows past ~30k tokens.*
- Limits: 40 messages per user per day, the last 20 turns kept, conversations stored 30 days (`assistant_threads`, `assistant_messages` tables) for quality review.
- UI: floating chat button on every page, quick-reply chips ("খাবার খুঁজুন" find food, "অফার দিন" post an offer, "আমার অর্ডার" my orders), and result cards that link into the normal screens.
- Eval: 40 Bangla test conversations (scope refusals, correct tool chosen, no write without confirmation, org data never leaks across orgs). Run in CI on demand.

---

## 5. Matching, travel and split pickups (`app/services/matching.py`)

1. **Candidates:** active listings the recipient is eligible for, within radius R (default 5 km, `ST_DWithin`), with `deadline > now + est_travel`, sorted by straight-line distance, top 25.
2. **Travel:** an ORS matrix call (recipient → candidates, and candidate ↔ candidate for pairs) gives minutes and km. Transport cost per mode = `base + per_km × km × 2` (round trip), using `transport_rates`.
3. **Score** single listings: total cost = food + transport. Keep those within the need's budget and time window. Rank by total cost, then by travel time.
4. **Split pickup:** if no single listing covers the needed quantity, try every pair among the top 15 (≤105 pairs). Route: recipient → A → B → recipient. A pair is valid if the combined quantity ≥ need, both deadlines are met along the route, and the total cost ≤ budget. Return the best 3. One order is created with `group_id` linking the two order_items, and each restaurant accepts its own part. *shortcut: only pairs, no 3+ restaurants. Upgrade if pilot data shows needs that pairs don't cover.*
5. **Needs ↔ offers alerts:** when a listing is published, run the matcher against open needs in the zone and push notifications to the top matches.
6. **Tests:** unit tests on fixed fixtures (pair chosen correctly, deadline-infeasible pair rejected, budget filter, eligibility rule).

---

## 6. Development phases

Each phase ends deployed to staging and usable. "Done when" is the exit check.

### Phase 0: Foundations
- Monorepo, `uv` + FastAPI skeleton, Vite + React + Tailwind skeleton with React Router, react-i18next (bn default), vite-plugin-pwa, Bangla font (Noto Sans Bengali / Hind Siliguri).
- Neon project with `main` (prod) and `staging` branches, PostGIS enabled, Alembic baseline migration. R2 buckets (private docs, public photos).
- Phone OTP auth in FastAPI (`/auth/otp/send`, `/auth/otp/verify`, `/auth/refresh`, `/auth/logout`) + `current_user` dependency. Tests for expiry, attempt limit, rate limit, refresh rotation and reuse detection.
- CI: ruff + mypy + pytest (Postgres+PostGIS service container), eslint + tsc + Playwright smoke. Deploy to Cloud Run + Cloudflare Pages on merge to `main`.
- **Done when:** you can sign in with OTP on a phone and the app shows "আপনি লগইন করেছেন" ("You are logged in"), served from prod URLs.

### Phase 1: Orgs and verification
- Org signup wizard (type, name, map pin, address, document upload to a private bucket).
- Admin panel (`/admin`): queue of pending orgs, document viewer (R2 presigned URLs), approve/reject with note, suspend.
- Unverified users can browse in demo mode only and can't trade.
- **Done when:** a test NGO and a test restaurant are approved by the admin, and a rejected org cannot create listings or orders (API test).

### Phase 2: Listings (manual) and safety rules
- Listing form: kind, quantity/unit, price or donation, storage, cooked_at/expiry, allergens, photos (compressed client-side to ~200 KB), pickup window. Deadline cap enforced.
- Restaurant dashboard: active, expired and claimed listings, plus edit/withdraw.
- **Done when:** the safety-cap tests pass for every storage type, and a listing past its deadline disappears from browse.

### Phase 3: AI Bangla parsing
- `/ai/parse-listing` endpoint, draft-review UI with uncertain fields highlighted, eval set + script.
- **Done when:** the eval reaches ≥90% field accuracy on quantity, price, deadline and kind, and the manager can publish from a parsed draft in under 30 s.

### Phase 4: Discovery, map and needs
- Browse as list + map (MapLibre, clustered pins, blurred locations). Filters: kind, donation/sale, max price, max travel minutes, transport mode, allergens. The listing card shows the estimated transport cost per mode.
- Recipients post needs (what, quantity, budget, window, transport modes). Restaurants see a "needs near you" feed.
- **Done when:** on a throttled 3G profile (Lighthouse/Playwright), the browse page is interactive in under 4 s on a mid-range Android device.

### Phase 5: Orders and transport agreement
- Request → accept/decline (partial quantity allowed) → transport proposal/acceptance → ready → picked up → received (qty_received + condition + optional photo) → completed. Cancel with a reason at any point before pickup.
- Exact address and phone revealed after acceptance. In-order message thread (plain text) for coordination. *shortcut: messages are polled every 15 s, with no websockets. Upgrade if chat becomes heavily used.*
- Concurrency-safe quantity claims (atomic update).
- Disputes when received < 90% or condition is "unsafe", resolved by the admin.
- **Done when:** a full end-to-end Playwright test passes (restaurant posts → NGO requests → transport agreed → received with shortfall → dispute visible to admin), and a test of concurrent claims on the last portions shows no overselling.

### Phase 6: Matching and split pickups
- §5 implemented. "Suggested for your need" view showing single and paired offers, and one-tap creation of a grouped order.
- **Done when:** the matcher unit tests pass, and a split pickup completes end to end across two restaurants.

### Phase 6b: Bangla AI assistant
- §4b implemented on top of the existing services (it comes after matching so `search_offers` has something to call).
- **Done when:** the assistant eval passes. It takes no write action without a tapped confirmation. A cross-org data request returns nothing (API test). Streamed reply on a 3G profile starts in under 3 s.

### Phase 7: Notifications and reminders
- Web push subscription on PWA install, plus in-app bell. Events: new request, accepted, transport proposed, deadline in 30 min, matching offer for your need, verification result.
- Cloud Scheduler calls `/internal/jobs/deadline-reminders` every 10 min (shared-secret header).
- **Done when:** push arrives on a real Android phone for each event type, and notification preferences can be toggled.

### Phase 8: Fees, reports and impact
- On completion of a sale, a `fee_ledger` row is written (food value × fee_pct, based on qty_received). Monthly invoice page and CSV export per restaurant. Admin marks invoices paid.
- Impact dashboard per org and platform-wide: meals/kg rescued, ৳ saved, number of orgs served.
- **Done when:** fee math tests pass (donations = 0, shortfall billed on received quantity, rounding to whole ৳).

### Phase 9: Production hardening
- **Security:** authorization checks on every router (org scoping), with tests that try to reach other orgs' data. Rate limits (slowapi). Input validation at every boundary. Private bucket policy. CORS locked to the web origin. Secrets in Cloud Run / Cloudflare env. Dependency scanning (Dependabot). Run the `/security-review` skill.
- **Privacy:** minimal personal data. Phone numbers shown only to the other side of an accepted order. Data export/delete on request. Privacy policy in Bangla and English.
- **Reliability:** Neon's free-tier restore window is short, so a nightly GitHub Actions `pg_dump` runs to a private R2 bucket and keeps 30 days. Tested restore. Sentry alerts. Uptime check.
- **UX/accessibility:** large tap targets, Bangla numerals throughout, works at 360 px width, screen-reader labels, offline banner, retry on flaky network.
- **Legal:** ToS with donor/recipient declarations, local legal review, BFSA check on the safety table.
- **Done when:** a security test suite exists and passes, the restore drill succeeds, and Lighthouse PWA/accessibility scores ≥ 90.

### Phase 10: Pilot launch (one Dhaka zone)
- Onboard 5–10 restaurants and 3–5 NGOs/orphanages in person, with a printed one-page Bangla guide.
- Weekly metrics review: listings posted, % claimed, time to claim, no-show rate, disputes, AI draft edit rate.
- Feedback channel (a WhatsApp group is fine). Fix-forward weekly.
- **Exit criteria for growth:** ≥60% of listings claimed, <10% no-shows, and restaurants posting without help.

### After the pilot (only if the data justifies it)
In-app payments (bKash/SSLCommerz) with auto-collected fees, courier API booking (Pathao/RedX), Bangla voice input, more zones/cities, an SMS fallback for critical alerts, and a native app only if PWA limits start to cause problems.

---

## 7. Testing strategy
- **API:** pytest + httpx `AsyncClient` against a real Postgres+PostGIS (CI service container). Cover the state machine, auth scoping, safety caps, matching, fees and concurrency.
- **AI:** the offline eval set (§4). The Claude client is mocked in normal unit tests.
- **Web:** Playwright e2e for the main flows (signup → verify → list → request → receive). Run on a mobile viewport + 3G throttling.
- **Manual:** a real low-end Android phone on mobile data, before each pilot release.

## 8. Verification (end-to-end, before pilot)
1. Fresh signup of 2 restaurants + 1 NGO on staging, approved by the admin.
2. Restaurant A posts by Bangla text through the AI, reviews and publishes. Restaurant B posts manually.
3. NGO posts a need larger than either listing. The matcher suggests the A+B split. NGO confirms, both restaurants accept, and transport is agreed.
4. Push notifications arrive at each step on a real phone.
5. NGO records a shortfall on A, which creates a dispute, which the admin resolves. B completes normally, and the fee ledger shows the correct amount for B only (if it was a sale).
6. In the assistant, ask in Bangla for food for 30 people under ৳1500. It returns matching cards. Ask it to "post my leftover rice". It shows a draft that only saves after you tap.
7. An expired listing disappears from browse. Two concurrent claims on the last portions: one succeeds, one gets a clear error.

## 9. Open items for you (not blocking Phase 0)
- Exact pilot zone, and the first 3 friendly restaurants/NGOs you can reach.
- Fee % after the pilot (suggested 3–5% of food value on sales).
- Which BD SMS gateway to use (needs a sender ID registration).
- A lawyer or advisor for the ToS and the BFSA question.

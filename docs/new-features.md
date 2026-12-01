# User-facing features Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship seven user-facing features: "feeds N", pickup countdown, Bangla voice posting, repeat offers, interest counts, daily repeating needs, event announcements and relief zones.

**Architecture:** Every feature reuses an existing flow instead of adding a parallel one:
- Repeat offers and events open the normal `ListingEditor` pre-filled, so every safety rule still applies.
- Standing alerts are needs whose time window moves forward each day, so `alert_needs` and matching don't change.
- Relief zones only scale the radius and change the sort order in browse and `alert_needs`.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic and pytest (real Postgres) for the API. React 19, react-i18next, Vitest and the Web Speech API for the web app.

**Spec:** `docs/superpowers/specs/2026-12-01-user-features-design.md`

## Global Constraints

- No path lets food go past `deadline_cap` (`app/services/safety_rules.py:49`). `cooked_at` is never in the future.
- Nothing publishes a listing without a person tapping publish.
- Every listing write depends on `trading_org` / `restaurant_org`. Every new error code goes in `errors.<code>` in **both** `locales/bn.json` and `locales/en.json`.
- Every new notification type goes in **all** of these:
  - `NotificationType` and `TEXT` (bn and en) in `app/services/notify.py`
  - `NOTIFICATION_TYPES` in `apps/web/src/api/client.ts:390`
  - the type label in both locale files (next to `"need_match"`, en.json:464)
  - the URL in `render()` (`notify.py:183`)
- Every new push respects `user.muted` (do this by going through `notify` / `enqueue`, never by sending directly).
- Every enum is kept in sync across the model tuple + CheckConstraint, the Pydantic `Literal` and the TS const.
- Money stays whole taka `int`. Bangla numerals in the UI go through `digits()` (`src/i18n.ts:26`).
- Every UI works at 360 px width, has screen-reader labels, and never uses colour as the only signal.
- After a model change: `uv run alembic revision --autogenerate -m "<what>"`, review the result, and make sure `uv run alembic check` is clean.
- Every task finishes green on the API checks (`ruff check`, `ruff format --check`, `mypy app tests`, `pytest -q`) and the web checks (`npm run lint && npm run build && npm test`).
- New scheduled jobs live under `/api/internal/jobs/*`, are protected by the `X-Job-Secret` header like the existing jobs, and get a Cloud Scheduler entry in `docs/RUNBOOK.md`.

## Review Focus

1. **A daily repeating need whose window crosses midnight Dhaka time** (for example 20:00–02:00) must move forward by exactly one day and keep its length. Test this in Task 8.
2. **A template reminder close to midnight UTC.** Weekday and `remind_at` are Dhaka-local, so a 05:30 Dhaka reminder (23:30 UTC the day before) fires on the Dhaka weekday, once. Test this in Task 5.
3. **An event that is posted, then the listing is withdrawn.** Interested orgs were already alerted, and the event must not be postable twice. Test this in Task 9.
4. **A viewer inside two overlapping relief zones.** The radius doubles once, not four times. Test this in Task 11.
5. **Speech recognition that is unsupported or denied.** There is no mic button where the browser lacks the API, and a denied permission shows `voice.denied` without breaking typing. Test this in Task 3.

---

### Task 1: "Feeds N people"

**Files:**
- Modify: `apps/api/app/config.py` (Settings), `apps/api/app/schemas/listings.py:50` (ListingOut), `apps/api/app/routers/listings.py:67` (`_out`)
- Modify: `apps/web/src/api/client.ts:175` (Listing type), `apps/web/src/components/ListingCard.tsx`, `apps/web/src/components/MatchCard.tsx`, `src/locales/{bn,en}.json`
- Test: `apps/api/tests/test_listings.py`

**Interfaces:**
- Produces: `Settings.kg_per_person: float = Field(default=0.4, gt=0, le=5)`, `ListingOut.feeds: int | None`, `app/routers/listings.py::feeds(listing: Listing, kg_per_person: float) -> int | None`. TS: `Listing.feeds: number | null`.
- Spec deviation (deliberate): `feeds` is calculated on the server and returned on every listing, instead of sending `kg_per_person` through `/rules`. `/rules` returns a list, so adding a key would change its shape, and this way the assistant cards get the value for free.

- [ ] **Step 1: Write failing tests** in `tests/test_listings.py`:
  ```python
  def test_feeds() -> None:
      assert feeds(Listing(kind="cooked_meal", unit="portion", qty_remaining=Decimal(40)), 0.4) == 40
      assert feeds(Listing(kind="cooked_meal", unit="kg", qty_remaining=Decimal("12.5")), 0.4) == 31
      assert feeds(Listing(kind="ingredient", unit="kg", qty_remaining=Decimal(10)), 0.4) is None
      assert feeds(Listing(kind="cooked_meal", unit="pack", qty_remaining=Decimal(5)), 0.4) is None
  ```
  Also add one API assertion: after creating `meal()`, the GET `/api/listings/mine` item has `feeds == 40`.
- [ ] **Step 2:** `uv run pytest tests/test_listings.py -k feeds`. Expected: FAIL (ImportError).
- [ ] **Step 3: Implement `feeds`.**
  - `portion` gives `int(qty_remaining)`.
  - cooked `kg` gives `int(qty_remaining / Decimal(str(kg_per_person)))`, rounded down.
  - Everything else gives `None`.
  - `_out` sets it using `get_settings().kg_per_person`.
- [ ] **Step 4:** The test passes, and the full API checks pass.
- [ ] **Step 5: Web.**
  - `ListingCard` shows `t('listing.feeds', { n: digits(String(l.feeds)) })` ("~{{n}} জনের খাবার" / "Feeds ~{{n}}") when `feeds` is set.
  - `MatchCard`: when the need's unit is `portion` and the listing has `feeds`, show `t('match.covers', { n, of })` ("আপনার {{of}} জনের মধ্যে {{n}} জন" / "Covers {{n}} of your {{of}}").
  - `npm run lint && npm run build` pass.
- [ ] **Step 6: Commit** `feat: show how many people a listing feeds`.

### Task 2: Pickup countdown

**Files:**
- Modify: `apps/web/src/i18n.ts` (next to `fmtTime`), `apps/web/src/components/ListingCard.tsx`, `apps/web/src/routes/MyListings.tsx`, locales
- Create: `apps/web/src/i18n.test.ts`

**Interfaces:**
- Produces: `timeLeft(deadlineIso: string, now: Date): { minutes: number; tier: 'ok' | 'soon' | 'urgent' | 'over' }` and the component `<Countdown deadline={iso} />`, kept in `ListingCard.tsx` and exported.

- [ ] **Step 1: Failing Vitest tests** in `src/i18n.test.ts`. With `now = 2026-12-01T10:00Z`:
  - deadline +121 min gives `{minutes: 121, tier: 'ok'}`
  - +120 min gives `'soon'`
  - +30 min gives `'soon'`
  - +29 min gives `'urgent'`
  - −1 min gives `{minutes: 0, tier: 'over'}`
- [ ] **Step 2:** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement `timeLeft`.**
  - Tiers: `ok` above 120 minutes, `soon` from 30 to 120, `urgent` from 1 to 29, `over` at 0 or below.
  - Minutes are rounded down.
- [ ] **Step 4: Implement `Countdown`.**
  - It re-renders every 60 s with `setInterval` and clears it on unmount.
  - Text: `t('listing.left', { h, m })` ("{{h}} ঘ. {{m}} মি. বাকি" / "{{h}}h {{m}}m left").
  - Colour classes: green, amber or red, plus an icon for `urgent`.
  - Wrap it in `role="timer"` with an `aria-label` that holds the full text.
  - Show it on `ListingCard` and on each active row in `MyListings`.
- [ ] **Step 5:** `npm test && npm run lint && npm run build` pass.
- [ ] **Step 6: Commit** `feat: pickup countdown on listings`.

### Task 3: Bangla voice posting

**Files:**
- Create: `apps/web/src/speech.ts`, `apps/web/src/speech.test.ts`
- Modify: `apps/web/src/components/AiPaste.tsx`, locales, `apps/web/src/routes/Legal.tsx` (privacy text)

**Interfaces:**
- Produces: `speechCtor(w?: Window): (new () => SpeechRecognitionLike) | undefined` and `startDictation(onText: (finalText: string) => void, onError: (code: 'denied' | 'failed') => void): () => void` (returns a stop function).
- Uses `lang = 'bn-BD'` and `interimResults = false`.
- `SpeechRecognitionLike` is a minimal local type. No new dependency.

- [ ] **Step 1: Failing tests.**
  - `speechCtor({} as Window)` gives `undefined`.
  - `speechCtor({ webkitSpeechRecognition: Fake } as unknown as Window)` gives `Fake`.
  - A fake whose `onerror` fires `{ error: 'not-allowed' }` calls `onError('denied')`. Any other error calls `onError('failed')`.
- [ ] **Step 2:** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement `speech.ts`.**
- [ ] **Step 4: Update `AiPaste`.**
  - Show a mic toggle button only when `speechCtor()` is defined. While listening, it is `aria-pressed` and labelled `voice.stop`; otherwise it is labelled `voice.start`.
  - Final text is appended to the textarea with a space. The user still taps Parse.
  - Errors show `voice.denied` or `voice.failed` inline.
- [ ] **Step 5:** Add one sentence to the privacy page in both languages: voice typing is processed by the browser's speech service.
- [ ] **Step 6:** `npm test && npm run lint && npm run build` pass.
- [ ] **Step 7:** Manual check with the `web` preview in Chrome: the button appears, and dictation fills the textarea.
- [ ] **Step 8: Commit** `feat: Bangla voice input for AI listing drafts`.

### Task 4: "Post again"

**Files:**
- Create: `apps/web/src/listingCopy.ts`, `apps/web/src/listingCopy.test.ts`
- Modify: `apps/web/src/routes/ListingEditor.tsx:28` (read the `copy` search param), `apps/web/src/routes/MyListings.tsx`, locales

**Interfaces:**
- Produces: `copyDraft(l: Pick<Listing, 'kind'|'title_bn'|'description'|'unit'|'price_per_unit'|'storage'|'allergens'>): ListingDraft`.
- The result has no quantity, `cooked_at`, `expiry_date` or deadline. `photos` is `[]`. `pickup_from` is now.
- Task 6 and Task 10 reuse this function.

- [ ] **Step 1: Failing test.** `copyDraft(sample)` keeps the 7 copied fields, has `photos` of `[]`, and has `quantity`, `cooked_at` and `deadline` undefined.
- [ ] **Step 2:** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement `copyDraft`.**
- [ ] **Step 4: Wire it into the editor.**
  - `ListingEditor` reads `useSearchParams().get('copy')`. It finds that listing through the existing `api.myListings()` and passes `initial={copyDraft(l)}` to the create form.
  - If the id isn't found, it falls back to an empty form.
- [ ] **Step 5:** Add a "Post again" link (`listing.postAgain`) on every listing in `MyListings`, including expired and withdrawn ones, pointing to `/listings/new?copy=<id>`.
- [ ] **Step 6:** Checks pass.
- [ ] **Step 7: Commit** `feat: post a listing again from an old one`.

### Task 5: Listing templates and reminder job (API)

**Files:**
- Modify: `apps/api/app/models/__init__.py` (add `ListingTemplate` after `Listing`), `apps/api/app/services/notify.py` (type `listing_reminder` and its URL), `apps/api/app/routers/jobs.py` (job), `docs/RUNBOOK.md`
- Create: `apps/api/app/schemas/templates.py`, `apps/api/app/routers/templates.py` (mounted in `main.py` under `/api/listings/templates`, **before** the listings router so `/templates` isn't parsed as `{listing_id}`), migration, `apps/api/tests/test_templates.py`

**Interfaces:**
- Model `listing_templates`:
  - `id` uuid, `org_id` FK, `kind`, `title_bn`, `description`, `unit`, `price_per_unit`, `storage`, `allergens` (same types and checks as Listing)
  - `weekdays: int` (bitmask, Mon=1 … Sun=64, CheckConstraint `weekdays BETWEEN 1 AND 127`)
  - `remind_at: time` (Dhaka-local), `active: bool = true`, `last_reminded_on: date | None`, `created_at`
- Schemas:
  - `TemplateIn(listing_id: uuid.UUID, weekdays: int = Field(ge=1, le=127), remind_at: time)` copies its fields from the org's own listing. Another org's listing gives 404 `listing_not_found`.
  - `TemplatePatch(weekdays, remind_at, active)` with all fields optional.
  - `TemplateOut` has the model fields.
- Routes (all `restaurant_org`):
  - `POST /api/listings/templates` (201)
  - `GET /api/listings/templates`
  - `PATCH /api/listings/templates/{id}`
  - `DELETE /api/listings/templates/{id}` (204)
  - At most 10 templates per org, else 409 `template_limit`.
- Job: `POST /api/internal/jobs/listing-reminders` gives `{"reminded": n}`. Notification `listing_reminder`, payload `{title, template_id}`, URL `/listings/new?template=<template_id>`.
  - bn: ("নিয়মিত অফার দেওয়ার সময়", '"{title}" আজ পোস্ট করবেন?')
  - en: ("Time for your regular offer", 'Post "{title}" today?')

- [ ] **Step 1: Failing tests** in `test_templates.py` (reuse the `orgs` fixture and `meal()` from `test_listings`):
  - `test_template_crud_and_limit`: create from an own listing gives 201 with the copied `title_bn`. Another org's listing gives 404. The 11th template gives 409 `template_limit`. PATCH `active=false` works. DELETE gives 204.
  - `test_reminder_fires_once_on_dhaka_weekday`: freeze time the way `test_order_lifecycle.py` does.
    - Template: weekday Tue, `remind_at` 05:30. 2026-12-01 is a Tuesday in Dhaka, and 05:30 Dhaka is 2026-11-30T23:30Z.
    - Run the job at 2026-11-30T23:31Z: `reminded == 1`, and the restaurant has a `listing_reminder` with that URL.
    - Run again: `reminded == 0`.
    - Run at 23:29Z (before the time): 0.
    - An inactive template: 0.
- [ ] **Step 2:** `uv run pytest tests/test_templates.py`. Expected: FAIL.
- [ ] **Step 3: Model and migration.** Add the model, autogenerate the migration, review it, and run `alembic check`.
- [ ] **Step 4: Schemas, router and notification type.** Add them, and update `render()` so `"template_id" in payload` gives the template URL.
- [ ] **Step 5: Job `_listing_reminders(db, now)`.**
  - Dhaka-local `today = now.astimezone(DHAKA).date()`.
  - Selects active templates where `weekdays & (1 << today.weekday())`, `remind_at <= local time`, and `last_reminded_on IS DISTINCT FROM today`.
  - Uses `with_for_update(skip_locked=True)`.
  - Sets `last_reminded_on = today` and calls `notify(db, [org_id], "listing_reminder", ...)`.
  - Commits, then `send_queued`.
  - Use `DHAKA` from `app/services/safety_rules.py`.
- [ ] **Step 6:** Add a Cloud Scheduler entry in RUNBOOK: every 15 min, `X-Job-Secret`.
- [ ] **Step 7:** Tests and API checks pass.
- [ ] **Step 8: Commit** `feat: repeat-offer templates with reminder job`.

### Task 6: Listing templates (web)

**Files:**
- Modify: `apps/web/src/api/client.ts` (`ListingTemplate` type and methods `templates()`, `createTemplate(listingId, weekdays, remindAt)`, `patchTemplate(id, patch)`, `deleteTemplate(id)`; add `listing_reminder` to `NOTIFICATION_TYPES`), `apps/web/src/routes/MyListings.tsx`, `apps/web/src/routes/ListingEditor.tsx`, locales

**Interfaces:**
- Consumes: Task 5 routes, and `copyDraft` from Task 4 (a template has the same 7 fields).

- [ ] **Step 1: "Repeat this" on each listing in `MyListings`.**
  - It opens an inline form: 7 weekday toggle chips (Sat to Fri order, Bangla day names) plus a time input.
  - It calls `createTemplate` and shows `errors.template_limit` on 409.
- [ ] **Step 2: "Regular offers" section in `MyListings`.**
  - Each row shows the title, days and time, with a pause/resume toggle, delete, and "Post now". "Post now" goes to `/listings/new?template=<id>`.
- [ ] **Step 3:** `ListingEditor` reads `?template=<id>`, loads it from `api.templates()`, and passes `initial={copyDraft(t)}`.
- [ ] **Step 4:** Add locale keys in both files, including `notif.listing_reminder`.
- [ ] **Step 5:** `npm run lint && npm run build` pass.
- [ ] **Step 6:** Manual check in the preview: create a template, then call the job with curl and `X-Job-Secret`. The notification opens the pre-filled editor.
- [ ] **Step 7: Commit** `feat: regular offers UI`.

### Task 7: Interest counts on my listings

**Files:**
- Modify: `apps/api/app/schemas/listings.py` (add `MineOut(ListingOut)`), `apps/api/app/routers/listings.py:185` (`my_listings`), `apps/web/src/api/client.ts`, `apps/web/src/routes/MyListings.tsx`, locales
- Test: `apps/api/tests/test_listings.py`

**Interfaces:**
- Produces: `MineOut.open_requests: int`, `MineOut.nearby_needs: int`. Both are 0 for listings that aren't active. `/listings/mine` returns `list[MineOut]`.

- [ ] **Step 1: Failing test `test_mine_interest_counts`.**
  - The restaurant posts `meal()`. The NGO creates a need in the same `cooked_meal`/`portion` within radius, and places a requested order.
  - Expect `open_requests == 1` and `nearby_needs == 1`.
  - Once the NGO's order is declined, `open_requests == 0`.
- [ ] **Step 2:** It fails.
- [ ] **Step 3: Implement the counts.** Use two grouped queries over the returned listing ids, not one query per listing.
  - `Order.status == "requested"`, grouped by `listing_id`.
  - Open needs with `window_end > now`, the same kind and unit, from approved orgs, with `near(org.lat, org.lng, match_radius_km)` around the restaurant (the same filters as `alert_needs`, `notify.py:368-380`). Count them per (kind, unit) once, then map onto each listing.
- [ ] **Step 4: Web.** `MyListings` shows `t('listing.interest', { r, n })` ("{{r}}টি অনুরোধ · কাছে {{n}}টি চাহিদা" / "{{r}} requests · {{n}} needs nearby") on active rows.
- [ ] **Step 5:** API and web checks pass.
- [ ] **Step 6: Commit** `feat: show request and need counts on my listings`.

### Task 8: Daily repeating needs

**Files:**
- Modify: `apps/api/app/models/__init__.py:253` (`Need.repeat_daily: Mapped[bool] = mapped_column(server_default=false())`), `apps/api/app/schemas/needs.py` (`NeedIn.repeat_daily: bool = False`, `NeedOut.repeat_daily`), `apps/api/app/routers/needs.py:47` (`_check_window`), `apps/api/app/services/needs.py:19` (`covered`), `apps/api/app/routers/jobs.py:180` (`_order_lifecycle`), migration
- Modify: `apps/web/src/api/client.ts:214` (`NeedIn.repeat_daily`), `apps/web/src/routes/Needs.tsx` (checkbox, and a "repeats daily" chip on `NeedCard`), locales
- Test: `apps/api/tests/test_need_fulfilment.py`, `apps/api/tests/test_order_lifecycle.py`

**Interfaces:**
- Produces: `roll_needs(db: AsyncSession, now: datetime) -> int` in `app/services/needs.py`, called from `_order_lifecycle`. Its result is `out["rolled"]`.
- Error `window_too_long` (422) when `repeat_daily` is set and the window is longer than 24 h. Applies to create and patch.

- [ ] **Step 1: Failing tests.**
  - `test_repeat_window_limit`: create with `repeat_daily=True` and a 25 h window gives 422 `window_too_long`.
  - `test_roll_keeps_length_across_midnight`: a repeating need from 20:00 to 02:00 Dhaka (window passed). After `roll_needs` at a frozen `now` (two days later, 10:00 Dhaka), the window is that day's 20:00 to the next day's 02:00, `alerted_at is None`, and status is `open` even if it was `fulfilled`. A closed need doesn't move. A non-repeating need doesn't move.
  - `test_repeat_need_counts_only_current_window`: an order accepted on day 1 fulfils it. After the roll on day 2, `covered()` gives 0 and the need is `open`.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3: Model, migration and schemas.** Add them, plus the `_check_window(start, end, now, repeat)` length check.
- [ ] **Step 4: Implement `roll_needs`.**
  - Selects `status IN ('open','fulfilled') AND repeat_daily AND window_end <= now`, `with_for_update(skip_locked=True)`, limit 500.
  - Adds `timedelta(days=k)` to both ends, where `k = (now - window_end) // 1 day + 1`.
  - Sets `status = 'open'` and `alerted_at = None`.
- [ ] **Step 5: Change `covered()`.** Join `Need`, and only count orders with `or_(~Need.repeat_daily, Order.created_at >= Need.window_start)`.
- [ ] **Step 6:** Call `roll_needs` at the end of `_order_lifecycle`.
- [ ] **Step 7: Web.** Checkbox "প্রতিদিন" / "Repeat every day" in the need form (create and edit), and a chip on the card.
- [ ] **Step 8:** All checks pass.
- [ ] **Step 9: Commit** `feat: daily repeating needs`.

### Task 9: Event announcements (API)

**Files:**
- Modify: `apps/api/app/models/__init__.py` (`EventAnnouncement`, `EventInterest`), `apps/api/app/schemas/listings.py` (`ListingIn.event_id: uuid.UUID | None = None`, create only), `apps/api/app/routers/listings.py:152` (`create_listing`), `apps/api/app/services/notify.py`, `apps/api/app/main.py`, migration
- Create: `apps/api/app/schemas/events.py`, `apps/api/app/routers/events.py`, `apps/api/tests/test_events.py`

**Interfaces:**
- `EVENT_OCCASIONS = ("wedding", "iftar", "feast", "other")` and `EVENT_STATUSES = ("announced", "posted", "cancelled")`, as model tuples, Pydantic Literals and TS consts.
- Model `event_announcements`: `id`, `org_id`, `occasion`, `title_bn` (≤200), `expected_at`, `approx_portions` (1–5000), `notes` (≤1000), `status`, `listing_id` (FK, nullable, unique), `created_at`.
- Model `event_interest`: (`event_id`, `org_id`) is the primary key, plus `created_at`.
- Routes under `/api/events`:
  - `POST` (`restaurant_org`) gives 201 `EventOut`. `expected_at` must be between now+2 h and now+14 d, else 422 `event_too_soon` / `event_too_far`. It notifies `event_announced` to approved non-restaurant orgs within `match_radius_km`.
  - `GET /mine` (`restaurant_org`) gives the org's events with an `interested` count.
  - `GET /upcoming` (`trading_org`, non-restaurant, else 403 `recipients_only`) gives announced events within radius, with `expected_at > now - 2h`, nearest first, and `i_am_interested`.
  - `POST /{id}/interest` and `DELETE /{id}/interest` (non-restaurant) give 204. Only `announced` events, else 409 `event_closed`.
  - `POST /{id}/cancel` (owner) moves it to `cancelled` and notifies `event_cancelled` to interested orgs.
- `create_listing` with `event_id`:
  - The event must be the org's own and `announced`, else 409 `event_closed`. Lock it with `with_for_update`.
  - Sets `status = 'posted'` and `listing_id`.
  - Notifies interested orgs with `event_posted` (payload `org, title`, URL `/browse`) **before** `alert_needs`.
- Notification texts:
  - `event_announced`: bn ("আসন্ন বড় অফার", '{org}: "{title}", {when}') / en ("Upcoming large offer", '{org}: "{title}", {when}')
  - `event_cancelled`: bn ("অনুষ্ঠানের অফার বাতিল", '"{title}"') / en ("Event offer cancelled", '"{title}"')
  - `event_posted`: bn ("অনুষ্ঠানের খাবার এখন পাওয়া যাচ্ছে", '{org}: "{title}"') / en ("Event food is ready", '{org}: "{title}"')
  - `{when}` is Dhaka-local, formatted on the server. The URL is `/browse` for all three.

- [ ] **Step 1: Failing tests** in `test_events.py`:
  - `test_announce_window`: +1 h gives `event_too_soon`, +15 d gives `event_too_far`, +1 d gives 201.
  - `test_announce_notifies_recipients_only`: the NGO has `event_announced`. `rest2` doesn't.
  - `test_interest_and_post`:
    - The NGO marks interest, and `GET /mine` shows `interested == 1`.
    - The restaurant creates `meal(event_id=...)`, and the event is `posted` with `listing_id`. The NGO has `event_posted`.
    - A second `meal(event_id=...)` gives 409 `event_closed`.
    - Withdrawing the listing leaves the event `posted`.
  - `test_cancel_notifies_interested` and `test_restaurant_cannot_list_upcoming` (403).
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3: Models and migration.**
- [ ] **Step 4: Schemas, router (mount in `main.py`) and notification types.**
- [ ] **Step 5: The `create_listing` hook.**
- [ ] **Step 6:** All checks pass.
- [ ] **Step 7: Commit** `feat: event announcements`.

### Task 10: Event announcements (web)

**Files:**
- Create: `apps/web/src/routes/EventEditor.tsx` (route `/events/new`), `apps/web/src/components/UpcomingEvents.tsx`
- Modify: `apps/web/src/App.tsx` (lazy route), `apps/web/src/api/client.ts` (types, consts and methods `announceEvent`, `myEvents`, `upcomingEvents`, `setInterest(id, on)`, `cancelEvent`; add the 3 notification types), `apps/web/src/routes/MyListings.tsx`, `apps/web/src/routes/Browse.tsx`, `apps/web/src/routes/Home.tsx`, `apps/web/src/routes/ListingEditor.tsx`, locales

**Interfaces:**
- Consumes: Task 9 routes, and `ListingIn.event_id`.

- [ ] **Step 1: `EventEditor`.**
  - Fields: occasion chips, title, date-time, approximate portions, notes.
  - For `iftar`, the date-time defaults to 18:00 Dhaka on the chosen day, and the user can edit it.
  - It shows `errors.event_too_soon` / `errors.event_too_far`.
  - Linked as "Announce an event" from `MyListings`.
- [ ] **Step 2: "My events" section in `MyListings`.**
  - Each row shows the occasion, when, approximate portions and interested count, with Cancel.
  - While the event is `announced`, there is a "Food is ready" button linking to `/listings/new?event=<id>`.
- [ ] **Step 3: `ListingEditor` and `?event=<id>`.**
  - The editor pre-fills `title_bn`, `kind='cooked_meal'` and `unit='portion'`, with `quantity = approx_portions` as a starting value the user confirms.
  - It passes `event_id` on create.
  - All safety fields are entered fresh.
- [ ] **Step 4: `UpcomingEvents`** on Browse (top) and Home, for recipients only.
  - Cards show the occasion icon, restaurant, when, "~{{n}} portions" and an Interested toggle (`aria-pressed`).
  - Hidden when the list is empty.
- [ ] **Step 5:** Locales in both files, and web checks pass.
- [ ] **Step 6:** Manual run in the preview with the demo seed accounts: announce, mark interest, food is ready, publish.
- [ ] **Step 7: Commit** `feat: event announcements UI`.

### Task 11: Relief zones (API)

**Files:**
- Modify: `apps/api/app/models/__init__.py` (`ReliefZone`), `apps/api/app/routers/admin.py` (CRUD with `AuditLog` like `admin.py:101`), `apps/api/app/routers/listings.py:304` (`browse`), `apps/api/app/services/notify.py:362` (`alert_needs`), `apps/api/app/main.py`, migration
- Create: `apps/api/app/services/relief.py`, `apps/api/app/schemas/relief.py`, `apps/api/app/routers/relief.py` (public `GET /api/relief-zones/active`), `apps/api/tests/test_relief.py`

**Interfaces:**
- Model `relief_zones`: `id`, `title_bn`, `title_en`, `message_bn` (≤500), `message_en`, `lat`, `lng`, `radius_km` (CheckConstraint 1–200), `active` (default true), `ends_at`, `created_by` (FK users), `created_at`.
- `app/services/relief.py`:
  - `async def zones_at(db, lat: float, lng: float, now: datetime) -> list[ReliefZone]` returns active zones with `ends_at > now` whose straight-line distance is ≤ `radius_km`. Use a plain haversine; `road_km()` in `app/services/transport.py:39` adds a road factor, which is wrong for a drawn circle. Load all active zones and filter in Python (`shortcut: in-Python filter, fine below ~100 active zones; move to SQL if it grows`).
  - `RELIEF_RADIUS_FACTOR = 2`.
- Admin routes:
  - `POST /api/admin/relief-zones` (201)
  - `GET /api/admin/relief-zones`
  - `POST /api/admin/relief-zones/{id}/end` (sets `active = false`)
  - Audit actions `relief.create` and `relief.end`.
- `GET /api/relief-zones/active` (`current_user`) gives the zones covering the viewer's org location, or `[]` when there is no org.
- Effects:
  - `browse`: if `zones_at(viewer)` isn't empty, the radius becomes `browse_radius_km * 2` and the sort is `(Listing.kind != 'ingredient')` first, then distance.
  - `alert_needs`: the radius is ×2 only for needs whose org is inside a zone. Fetch candidates at ×2 when any zone is active, then filter each need by `radius * (2 if in_zone else 1)`.

- [ ] **Step 1: Failing tests** in `test_relief.py`:
  - `test_admin_only_and_audited`: a non-admin gives 403. An admin create gives 201 plus an audit row `relief.create`. `end` gives `active=false`.
  - `test_active_for_viewer`: the NGO is inside, so it gets 1 zone. After `end`, `[]`.
  - `test_browse_wider_and_ingredients_first`: one listing at 1.5× `browse_radius_km` from the NGO is hidden before the zone and visible after. With a cooked and an ingredient listing at equal distance, the ingredient comes first.
  - `test_overlapping_zones_double_once`: two overlapping zones, and a listing at 2.5× the radius stays hidden.
  - `test_alert_needs_radius`: a need at 1.5× `match_radius_km` from the new listing gets `need_match` only while the need's org is in a zone.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3: Model and migration.**
- [ ] **Step 4: `relief.py`, schemas and routers.**
- [ ] **Step 5: The browse and `alert_needs` changes.**
- [ ] **Step 6:** All checks pass, including `test_matching_bench.py` with no slowdown.
- [ ] **Step 7: Commit** `feat: relief zones widen search and prioritise dry goods`.

### Task 12: Relief zones (web)

**Files:**
- Create: `apps/web/src/routes/AdminRelief.tsx` (route `/admin/relief`), `apps/web/src/components/ReliefBanner.tsx`
- Modify: `apps/web/src/App.tsx` (route, and the banner next to `<OfflineBanner />` at App.tsx:90), `apps/web/src/routes/Admin.tsx` (nav link), `apps/web/src/api/client.ts`, locales

**Interfaces:**
- Consumes: Task 11 routes.

- [ ] **Step 1: `AdminRelief`.**
  - Lists the zones.
  - The create form has titles and messages in both languages, `MapPicker` for the centre, a radius in km and an end date.
  - Each zone has an End button behind a `confirm()`.
- [ ] **Step 2: `ReliefBanner`.**
  - It fetches `/relief-zones/active` once per session after login, and shows the title and message in the current language.
  - It can be dismissed per zone id (`sessionStorage`), and has `role="status"`.
- [ ] **Step 3:** Locales in both files, and web checks pass.
- [ ] **Step 4:** Manual check in the preview: an admin creates a zone around the demo NGO, and logging in as the NGO shows the banner with ingredients first in Browse.
- [ ] **Step 5: Commit** `feat: relief zone admin and banner`.

---

## Notes for the executor

- Tasks 1–4 touch only the web app or small API changes and can ship first. Tasks 5→6, 9→10 and 11→12 are API-then-web pairs. Task 8 can run on its own.
- Commit messages end with the attribution line from the session's reminder.
- Run `RUN_EVAL=1` evals only if an assistant prompt changes. No task here changes one.

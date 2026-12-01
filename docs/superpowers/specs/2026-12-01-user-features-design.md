# User-facing features: design (2026-12-01)

## Why

Udbritto is heading into the Dhaka pilot (PLAN Phase 10). The pilot passes if restaurants post
without help, at least 60% of listings are claimed, and fewer than 10% of pickups are no-shows.
These features make posting faster for restaurants (voice, repeat offers), help recipients find
and judge food (standing alerts, "feeds N", countdown), and cover the big surplus spikes in
Bangladesh (event mode for weddings, iftar and feasts; relief mode for floods).

## Goals

1. Restaurants can post a listing by speaking Bangla.
2. Restaurants can repeat a regular offer in a couple of taps, or get a reminder when it's due.
3. Every listing shows how long is left to pick it up. Restaurants see how much interest each
   listing has.
4. Recipients can save a standing request that keeps matching every day, without posting it again.
5. Recipients see cooked food as "feeds N people".
6. Verified restaurants and caterers can announce a large event surplus ahead of time, so NGOs can
   plan for it.
7. Admins can mark a disaster area. Recipients there get priority for dry goods and a wider
   search radius.

## Non-goals

- QR at pickup. The 4-digit handover code already does this job (`routers/orders.py:482`).
  You decided to skip it.
- Auto-publishing listings. Nothing goes live without a person tapping publish.
- A new "event host" account type. Only verified restaurants post event food.
- Tracking who viewed a listing.
- Server-side speech-to-text and storing audio.

## Anti-goals (fails even if it works)

- Any path that lets food go past its safety cap (`services/safety_rules.py:49`). Event mode
  means posting *earlier*, never keeping food *longer*.
- A listing published with a `cooked_at` nobody entered on the day.
- Recipients being spammed. Every new push type respects `user.muted` and the existing
  30-minute throttle on alerts.
- Status and enum values that drift between the model, the Pydantic schema and the TS client
  (CLAUDE.md "Things that bite").

## Constraints

- `cooked_at` can't be in the future (`safety_rules.py:65`, `cooked_at_future`). Event food can't
  be a real listing before it is cooked.
- Every listing or order write depends on `trading_org`. New error codes go into both
  `locales/bn.json` and `locales/en.json`.
- Scheduled work runs through `/api/jobs/*` endpoints called by Cloud Scheduler
  (`routers/jobs.py`, `docs/RUNBOOK.md`). New jobs get a RUNBOOK entry.
- New notification types go into `NotificationType` and `TEXT` in `services/notify.py`, in
  both languages.
- Bangla-first UI, works at 360 px width, Bangla numerals (`digits()`).

## Decisions you made

| Feature | Decision |
|---|---|
| Repeat offers | Reminder plus a pre-filled form. The manager confirms the quantity and cooked time, then publishes. |
| Voice posting | Browser speech recognition (`bn-BD`). The mic is hidden where it isn't supported. |
| Event hosts | Verified restaurants only. No new org type. |
| Pickup QR | Skip it. |

## Approaches considered

**Repeat offers.** (a) Auto-publish on a schedule: rejected, because it fakes `cooked_at` and
can list food that doesn't exist that day. (b) Only a "post again" button: the smallest option,
but nothing prompts the restaurant. (c) **Chosen:** saved schedules plus a reminder push that
opens a pre-filled form, with "post again" kept as the manual path.

**Voice.** (a) **Chosen:** the Web Speech API in the browser. It is free and good on Android
Chrome, which most pilot users have. (b) Upload audio for server transcription: works on every
phone, but costs money per use and means storing voice data.

**Standing alerts.** (a) A new "saved search" table with its own matcher: duplicates
`alert_needs`. (b) **Chosen:** a *daily repeating need*. A job moves its time window to the next
day once today's has passed, so matching, alerts and the need page work unchanged.

**Event mode.** (a) Allow a future `cooked_at` on event listings: breaks a safety invariant and
lets NGOs order food that doesn't exist yet. (b) **Chosen:** an *event announcement* (date,
approximate quantity, occasion). It notifies nearby NGOs, and they can tap "interested". On the
day, the restaurant turns the announcement into a normal listing (pre-filled), with all safety
rules applied, and interested NGOs are notified first.

**Restaurant-side interest.** (a) Count page views: noisy, less private, and needs a write on
every browse. (b) **Chosen:** count open requests on the listing plus matching open needs
nearby. This is real demand from data the app already has.

## Design per feature

### F1. Bangla voice posting (web only)
- `AiPaste.tsx` gets a hold-to-talk or tap-to-toggle mic button. It uses `SpeechRecognition` /
  `webkitSpeechRecognition` with `lang="bn-BD"` and `interimResults`, and adds the transcript to
  the textarea. The existing Parse button still sends the text, so the user can fix it first.
- Feature-detect it. With no support, there is no button. Handle "mic permission denied" with a
  message.
- The privacy page notes that the browser's speech service (Google on Chrome) processes the
  audio.

### F2. Repeat offers
- **Post again:** a button on each listing in `MyListings`. It opens `/listings/new?copy=<id>`.
  The editor copies kind, title, description, unit, price, storage and allergens. Quantity,
  cooked time, pickup time and deadline are cleared. Photos are not copied (their keys are tied
  to the old listing).
- **Saved schedule:** a new `listing_templates` table (org_id, the copied fields, `weekdays`
  stored as a 7-bit mask, `remind_at` as a Dhaka-local time, `active`, `last_reminded_on`).
  - Create it from "Repeat this" on a listing, and manage it in a section of `MyListings`
    (pause or delete).
  - Job `POST /api/jobs/listing-reminders` runs every 15 minutes. For each active template whose
    weekday and time have arrived and that hasn't been reminded today, it sends a
    `listing_reminder` notification to the org's users. The link goes to
    `/listings/new?template=<id>`.
  - It never publishes anything.
- API: CRUD under `/api/listings/templates`, depending on `restaurant_org`.

### F3. Pickup countdown and interest
- `ListingCard` and the `MyListings` rows show the time left until `deadline` ("১ ঘ. ২০ মি.
  বাকি"), updated every minute. It is green above 2 hours, amber from 30 minutes to 2 hours, and
  red under 30 minutes. It uses text and colour, so it doesn't rely on colour alone.
- `/listings/mine` adds `open_requests` (orders in `requested`) and `nearby_needs` (open needs
  within the match radius with the same kind and unit) to each active listing. `MyListings`
  shows "২টি অনুরোধ · কাছে ৩টি চাহিদা" (2 requests · 3 needs nearby).

### F4. Standing alerts (daily repeating need)
- `Need` gets `repeat_daily: bool`. The need form adds a "repeat every day" checkbox. The time
  window must fit inside one day.
- The order-lifecycle job (already runs on a schedule): for open needs with `repeat_daily` whose
  `window_end` has passed, move `window_start` and `window_end` forward by whole days until
  `window_end` is in the future, and clear `alerted_at`.
- Matching, `alert_needs` and the needs pages don't change. The recipient can close the need
  to stop it.
- Auto-`fulfilled` (`services/needs.py:36`, which adds up linked orders) may close today's
  window. The daily move sets it back to `open`. For a repeating need, `sync_need` counts only
  orders created since the current `window_start`, so yesterday's orders don't count toward
  today.

### F5. "Feeds N people"
- `portion` unit: N equals the quantity remaining. Cooked food in `kg`: N is the kg remaining
  divided by `KG_PER_PERSON`, rounded down. `KG_PER_PERSON` is a setting that defaults to 0.4 and
  is returned by the existing `GET /api/listings/rules`. `pcs`, `pack` and ingredients show no
  label.
- It appears on `ListingCard`, the map popup and assistant result cards: "~৪০ জনের খাবার" (food
  for about 40).
- When a recipient has an open cooked-meal need, show "covers 40 of your 60"
  (`MatchCard`, needs page).

### F6. Event announcements
- A new `event_announcements` table: org_id (a verified restaurant), `occasion` (wedding, iftar,
  feast or other), `title_bn`, `expected_at` (start of pickup), `approx_portions`, `notes`,
  `status` (announced, posted or cancelled), `listing_id` (set once posted), and `created_at`.
  It must be announced 2 hours to 14 days ahead.
- When announced, push `event_announced` to approved recipient orgs (not restaurants) within
  `match_radius_km`. Cooked meals are recipient-only (`PLAN 1`).
- Recipients see upcoming events on the Browse and Home pages, and tap "interested". This is
  stored in an `event_interest` table (event, org), unique per org, and is not an order.
- On the day, the restaurant taps "food is ready" on the announcement. This opens a pre-filled
  `ListingEditor`, the normal listing flow with all safety rules. On publish, the announcement is
  `posted` and interested orgs get `need_match`-style pushes first, before the general
  `alert_needs`.
- If the restaurant cancels, interested orgs get `event_cancelled`.
- Ramadan is not a separate mode. "Iftar" is an occasion, and its time defaults to the hour
  after maghrib.

### F7. Relief zones (disaster mode)
- A new `relief_zones` table: `title_bn`, `title_en`, `message_bn`, `message_en`, `lat`, `lng`,
  `radius_km`, `active`, `ends_at`, `created_by`.
- The admin page creates a zone with `MapPicker` plus a radius, and can end it early. Creating
  or ending a zone is written to the audit log.
- Effects while it is active and before `ends_at`, for a viewer org whose location is inside the
  zone:
  - A dismissible banner on every page, from `GET /api/relief-zones/active`.
  - Browse radius ×2, and `ingredient` listings sorted first.
  - `alert_needs` uses radius ×2 for needs from orgs inside the zone.
- The safety caps, eligibility rules and fees don't change.

## Order of work

1. F5 + F3 countdown (web only, small) → 2. F1 voice (web only) → 3. F2 post again, then
   schedules → 4. F3 interest counts → 5. F4 standing alerts → 6. F6 events → 7. F7 relief zones.

Each step can be shipped on its own and ends with the API checks and web checks from CLAUDE.md
passing.

## Left to the builder

Exact copy and Bangla wording (check `docs/pilot-guide-bn.md`), the component layout, the
migration names, and the test cases beyond those named above.

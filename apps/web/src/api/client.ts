// shortcut: hand-written API types; generate from /api/openapi.json once openapi-typescript
// supports TypeScript 7.
export type User = {
  id: string
  first_name: string
  last_name: string
  username: string
  email: string
  email_verified: boolean
  phone: string | null
  phone_verified: boolean
  locale: string
}
export type SignupIn = Pick<User, 'first_name' | 'last_name' | 'username' | 'email'> & {
  password: string
}
/** A cursor-paginated list (API `app/pagination.py`): pass `next_cursor` back as `?cursor=`. */
export type Page<T> = { items: T[]; next_cursor: string | null }
type TokenOut = { access_token: string; user: User }

export const ORG_TYPES = ['restaurant', 'ngo', 'orphanage', 'community_kitchen'] as const
export const DOC_KINDS = ['trade_licence', 'bfsa_reg', 'ngo_reg', 'social_welfare_reg'] as const
export const ORG_STATUSES = ['pending', 'approved', 'rejected', 'suspended'] as const
export type OrgType = (typeof ORG_TYPES)[number]
export type DocKind = (typeof DOC_KINDS)[number]
export type OrgStatus = (typeof ORG_STATUSES)[number]

export type OrgIn = {
  type: OrgType
  name_bn: string
  name_en?: string
  lat: number
  lng: number
  address: string
  zone?: string
  contact_phone: string
  contact_phone_alt?: string
}
export type Org = Required<OrgIn> & {
  id: string
  name_en: string | null
  zone: string | null
  contact_phone: string | null // null only for orgs created before contact phones existed
  contact_phone_alt: string | null
  verification_status: OrgStatus
  review_note: string | null
  trust_score: number | null
  ratings_count: number
  request_blocked_until: string | null // repeated no-shows: no new requests until then
  created_at: string
}
export type Trust = {
  trust_score: number | null
  ratings_count: number
  completion_rate: number | null // last 90 days
  no_shows_30d: number
  top_tags: RatingTag[]
  // Admins and the rated org only; anonymised.
  comments: { stars: number; tags: RatingTag[]; comment: string | null; created_at: string }[] | null
}
// Recipient rating a donor / donor rating a recipient (server: app/schemas/orders.py).
export const DONOR_TAGS = ['as_described', 'good_packaging', 'on_time', 'quality_issue'] as const
export const RECIPIENT_TAGS = ['on_time', 'polite', 'no_show'] as const
export type RatingTag = (typeof DONOR_TAGS)[number] | (typeof RECIPIENT_TAGS)[number]
export type RatingIn = { stars: number; tags: RatingTag[]; comment: string | null }
export type Doc = {
  id: number
  kind: DocKind
  content_type: string
  created_at: string
}
export type Me = {
  org: Org | null
  role: string | null
  docs: Doc[]
  is_admin: boolean
}
export type Member = {
  id: string
  first_name: string
  last_name: string
  username: string
  role: string | null
  phone: string | null
}
export type AdminOrg = {
  org: Org
  docs: (Doc & { url: string })[]
  trust: Trust
  members: Member[] // each view is audited server-side
}
export type AdminUser = {
  id: string
  first_name: string
  last_name: string
  username: string
  email: string
  email_verified_at: string | null
  phone: string | null
  is_admin: boolean
  org_id: string | null
  org_name_bn: string | null
  role: string | null
  suspended_at: string | null
  suspend_reason: string | null
  deleted_at: string | null
  created_at: string
}
export type AuditEntry = {
  id: number
  actor_id: string | null
  actor_username: string | null
  action: string
  entity_id: string
  detail: Record<string, unknown>
  at: string
}
export type AuditFilter = { actor?: string; entity?: string; action?: string; from?: string; to?: string }
export type ReviewAction = 'approve' | 'reject' | 'suspend'

export const KINDS = ['cooked_meal', 'ingredient'] as const
export const UNITS = ['portion', 'kg', 'pcs', 'pack'] as const
export const STORAGES = [
  'hot_held',
  'ambient_cooked',
  'chilled',
  'sealed',
  'whole_produce',
] as const
export const ALLERGENS = [
  'nuts',
  'dairy',
  'gluten',
  'shellfish',
  'egg',
  'soy',
  'beef',
  'pork',
] as const
export type Kind = (typeof KINDS)[number]
export type Unit = (typeof UNITS)[number]
// Quantity steps per unit (mirrors apps/api/app/qty.py): whole portions/pieces/packs, half kg.
export const UNIT_STEP: Record<Unit, number> = { portion: 1, pcs: 1, pack: 1, kg: 0.5 }
// Spread onto a quantity <input type="number"> so the browser only accepts valid steps.
export const qtyInput = (unit: Unit) =>
  ({
    min: UNIT_STEP[unit],
    step: UNIT_STEP[unit],
    inputMode: unit === 'kg' ? 'decimal' : 'numeric',
  }) as const
export type Storage = (typeof STORAGES)[number]
export type Allergen = (typeof ALLERGENS)[number]
export type SafetyRule = {
  storage: Storage
  max_hours: number
  base: 'cooked_at' | 'expiry_date' | 'posted_at'
  kinds: Kind[]
}
export type ListingIn = {
  kind: Kind
  title_bn: string
  description: string | null
  quantity: number
  unit: Unit
  price_per_unit: number
  storage: Storage
  cooked_at: string | null // ISO with offset
  expiry_date: string | null // YYYY-MM-DD
  allergens: Allergen[]
  photos: string[] // R2 keys
  pickup_from: string
  deadline: string
  hygiene_ok: true
}
export type Listing = Omit<ListingIn, 'hygiene_ok'> & {
  id: string
  org_id: string
  qty_remaining: number
  photo_urls: string[]
  state: 'active' | 'expired' | 'fully_claimed' | 'withdrawn'
  feeds: number | null // people fed by what's left; null when the unit can't say
  created_at: string
}
export type MyListing = Listing & {
  open_requests: number // 0 unless active
  nearby_needs: number // 0 unless active
}
// A regular offer: the 7 repeating fields of a listing plus when to remind (Dhaka time).
export type ListingTemplate = Pick<
  Listing,
  'kind' | 'title_bn' | 'description' | 'unit' | 'price_per_unit' | 'storage' | 'allergens'
> & {
  id: string
  org_id: string
  weekdays: number // bitmask, Mon=1 … Sun=64
  remind_at: string // "HH:MM:SS"
  active: boolean
  last_reminded_on: string | null
  created_at: string
}
export type TemplatePatch = Partial<Pick<ListingTemplate, 'weekdays' | 'remind_at' | 'active'>>
export type AiDraft = {
  kind: Kind
  title_bn: string
  quantity: number | null
  unit: Unit
  price_per_unit: number | null
  storage: Storage
  cooked_at: string | null
  expiry_date: string | null
  deadline: string | null
  allergens: Allergen[]
  notes: string | null
  uncertain_fields: string[]
}
export const MODES = ['rickshaw', 'cng', 'bike', 'van'] as const
export type Mode = (typeof MODES)[number]
export type Estimate = { mode: Mode; minutes: number; cost: number } // cost: round trip, taka
type OrgInfo = {
  org_name_bn: string
  org_type: OrgType
  zone: string | null
  org_trust_score: number | null
  org_ratings_count: number
}
export type BrowseListing = Listing &
  OrgInfo & {
    lat: number // blurred ~300 m
    lng: number
    distance_km: number | null // null in demo mode (no org location)
    transport: Estimate[]
  }
export type NeedIn = {
  category: Kind
  what: string
  quantity: number
  unit: Unit
  max_budget_total: number
  window_start: string
  window_end: string
  transport_modes: Mode[]
  repeat_daily: boolean // window (max 24 h) moves to the next day once it passes
}
export const EVENT_OCCASIONS = ['wedding', 'iftar', 'feast', 'other'] as const
export const EVENT_STATUSES = ['announced', 'posted', 'cancelled'] as const
export type Occasion = (typeof EVENT_OCCASIONS)[number]
export type EventStatus = (typeof EVENT_STATUSES)[number]
export type EventIn = {
  occasion: Occasion
  title_bn: string
  expected_at: string // roughly when the food is ready: now+2 h … now+14 d
  approx_portions: number
  notes: string | null
}
export type FoodEvent = EventIn & {
  id: string
  org_id: string
  status: EventStatus
  listing_id: string | null
  created_at: string
}
export type MyEvent = FoodEvent & { interested: number }
export type UpcomingEvent = FoodEvent & {
  org_name_bn: string
  org_type: OrgType
  zone: string | null
  distance_km: number
  i_am_interested: boolean
}
// An admin-drawn disaster area: inside it, search reaches twice as far and dry goods come first.
export type ReliefZoneIn = {
  title_bn: string
  title_en: string
  message_bn: string
  message_en: string
  lat: number
  lng: number
  radius_km: number // straight-line
  ends_at: string
}
export type ReliefZone = ReliefZoneIn & { id: string; active: boolean; created_at: string }
export const NEED_STATES = ['open', 'fulfilled', 'closed', 'expired'] as const
export type Need = NeedIn & {
  id: string
  org_id: string
  state: (typeof NEED_STATES)[number]
  qty_covered: number // accepted quantity of this need's live orders
  created_at: string
}
export type NeedPatch = Omit<NeedIn, 'category' | 'unit'>
export type NearNeed = Need & OrgInfo & { distance_km: number }
export type MatchPart = {
  listing_id: string
  title_bn: string
  org_name_bn: string
  qty: number
  unit_price: number
  deadline: string
}
export type Match = {
  kind: 'single' | 'pair' | 'partial' // partial: covers 70-99% of the need
  parts: MatchPart[] // two parts = split pickup from two restaurants
  food_cost: number
  transport_mode: Mode
  transport_cost: number
  total_cost: number
  minutes: number
  total_qty: number
  coverage_pct: number
}
export type NeedDraft = Pick<
  NeedIn,
  'category' | 'what' | 'quantity' | 'unit' | 'max_budget_total' | 'window_end'
>
export type ChatCard =
  | { type: 'offers'; unit: Unit; matches: Match[] }
  | {
      type: 'orders'
      orders: {
        id: string
        title: string
        side: string
        status: OrderStatus
        qty: number
        unit: Unit
        deadline: string
      }[]
    }
  | {
      type: 'listings'
      listings: {
        id: string
        title: string
        status: string
        qty_remaining: number
        unit: Unit
        price_per_unit: number
        deadline: string
      }[]
    }
  | {
      type: 'listing_draft'
      parse_id?: number
      draft: AiDraft
      cap: string | null
      clamped: boolean
    }
  | { type: 'need_draft'; draft: NeedDraft }
export type ChatEvent =
  | { type: 'text'; text: string }
  | { type: 'card'; card: ChatCard }
  | { type: 'error'; code: string }
  | { type: 'done' }

export type OrderStatus =
  | 'requested'
  | 'accepted'
  | 'transport_agreed'
  | 'ready_for_pickup'
  | 'picked_up'
  | 'completed'
  | 'declined'
  | 'cancelled'
  | 'disputed'
  | 'resolved'
  | 'expired' // never accepted before the deadline
  | 'no_show' // accepted but not picked up in time
export const DELIVERY_MODES = ['self', 'rider', 'restaurant_delivery'] as const
export const CONDITIONS = ['ok', 'concerns', 'unsafe'] as const
export type DeliveryMode = (typeof DELIVERY_MODES)[number]
export type Condition = (typeof CONDITIONS)[number]
export type Contact = {
  name_bn: string
  address: string
  lat: number
  lng: number
  phones: string[]
}
export type Order = {
  id: string
  listing_id: string
  listing_title: string
  kind: Kind
  unit: Unit
  deadline: string
  donor_org_id: string
  donor_name_bn: string
  recipient_org_id: string
  recipient_name_bn: string
  recipient_trust_score: number | null
  recipient_ratings_count: number
  group_id: string | null // shared by the parts of a split pickup
  need_id: string | null // the recipient's need this order was placed for
  side: 'donor' | 'recipient' | 'admin'
  status: OrderStatus
  no_show_by: 'donor' | 'recipient' | null
  auto_completed: boolean // picked up, never confirmed: completed by the system after 24 h
  qty_requested: number
  qty_accepted: number | null
  unit_price: number
  accepted_at: string | null
  transport_mode: DeliveryMode | null
  transport_cost: number | null
  rider_name: string | null
  rider_phone: string | null
  transport_proposed_by: string | null
  /** Bumped on every proposal; acceptTransport sends it back (409 proposal_changed if stale). */
  transport_version: number
  transport_agreed_at: string | null
  picked_up_at: string | null
  qty_received: number | null
  condition: Condition | null
  received_at: string | null
  cancel_reason: string | null
  cancelled_by: string | null
  resolution_note: string | null
  handover_code: string | null // recipient only: the rider shows it to the donor at pickup
  created_at: string
}
export type OrderEvent = {
  at: string
  actor_kind: 'donor' | 'recipient' | 'admin' | 'system'
  from_status: OrderStatus | null
  to_status: OrderStatus
  data: Record<string, unknown>
}
export type OrderDetail = Order & {
  donor_contact: Contact | null // only while the order is live
  recipient_contact: Contact | null
  receipt_photo_url: string | null
  events: OrderEvent[] // oldest first
  my_rating: number | null // stars the caller's org gave
  can_rate: boolean
}
export type TransportIn = {
  mode: DeliveryMode
  cost: number
  rider_name: string | null
  rider_phone: string | null
}
export type Message = {
  id: number
  side: 'donor' | 'recipient'
  body: string
  created_at: string
}

export const NOTIFICATION_TYPES = [
  'order_requested',
  'order_accepted',
  'order_declined',
  'order_cancelled',
  'transport_proposed',
  'transport_agreed',
  'order_ready',
  'order_picked_up',
  'order_completed',
  'order_disputed',
  'order_resolved',
  'order_expired',
  'order_no_show',
  'order_message',
  'rating_request',
  'listing_removed',
  'deadline_soon',
  'need_match',
  'need_fulfilled',
  'verification',
  'invoice_ready',
  'listing_reminder',
  'event_announced',
  'event_cancelled',
  'event_posted',
] as const
export type NotificationType = (typeof NOTIFICATION_TYPES)[number]
// Named so it doesn't shadow the browser's Notification API.
export type AppNotification = {
  id: number
  type: NotificationType
  title: string
  body: string
  url: string
  read_at: string | null
  created_at: string
}

export type InvoiceStatus = 'open' | 'issued' | 'paid' | 'void'
export type Invoice = {
  id: number | null // null while the month is still open
  org_id: string
  org_name_bn: string
  month: string // YYYY-MM
  orders: number
  food_value: number // taka
  fee_amount: number // taka
  status: InvoiceStatus
  issued_at: string | null
  paid_at: string | null
  paid_ref: string | null
  voided_reason: string | null
  overdue: boolean // issued over 15 days ago, unpaid
}
export type Impact = {
  orders: number
  meals: number
  kg: number
  items: number
  taka_paid: number
  taka_saved: number // estimate
  co2e_kg: number // estimate
  orgs: number
}
export type ImpactMonth = { month: string; orders: number; meals: number; kg: number; co2e_kg: number }
export type MyImpact = Impact & { by_month: ImpactMonth[] }
export type NotificationPrefs = { muted: NotificationType[]; email_fallback: boolean }
export type Metrics = {
  days: number
  listings_posted: number
  listings_claimed: number
  claim_rate: number | null
  median_minutes_to_claim: number | null
  orders_accepted: number
  no_shows: number
  no_show_rate: number | null
  disputes: number
  ai_drafts: number
  ai_edited: number
  ai_edit_rate: number | null
  repeat_no_shows: { org_id: string; name_bn: string; no_shows: number }[]
  ratings: number // given in the period
  avg_stars: number | null
  blocked_orgs: number // request-blocked now for repeated no-shows
}

export class ApiError extends Error {
  readonly code: string
  readonly status: number
  // FastAPI 422s: field name -> pydantic error type (e.g. "missing", "string_too_short").
  readonly fields: Record<string, string>
  constructor(code: string, status: number, fields: Record<string, string> = {}) {
    super(code)
    this.code = code
    this.status = status
    this.fields = fields
  }
}

/** An ApiError from a request the caller cancelled (unmount, tab switch, Stop): show nothing. */
export const isAborted = (e: unknown) => e instanceof ApiError && e.code === 'aborted'

// FastAPI validation detail: [{loc: ["body", "quantity"], type: "greater_than", ...}, ...]
export function fieldErrors(detail: unknown): Record<string, string> {
  const out: Record<string, string> = {}
  if (!Array.isArray(detail)) return out
  for (const d of detail as { loc?: unknown[]; type?: unknown }[]) {
    const name = d.loc?.filter((x) => typeof x === 'string' && x !== 'body').pop()
    if (typeof name === 'string' && !(name in out)) out[name] = String(d.type ?? 'invalid')
  }
  return out
}

async function errorFrom(res: Response): Promise<ApiError> {
  const body = (await res.json().catch(() => ({}))) as { detail?: unknown }
  if (typeof body.detail === 'string') return new ApiError(body.detail, res.status)
  if (res.status === 422) return new ApiError('validation', 422, fieldErrors(body.detail))
  return new ApiError('unknown', res.status)
}

const BASE = import.meta.env.VITE_API_URL ?? ''
export const TIMEOUT_MS = 20_000
let accessToken: string | null = null // kept in memory only; the refresh cookie is httpOnly

// A non-secret hint that this browser holds a refresh cookie (which JS can't see). Without it,
// startup skips the refresh round trip: first visits render ~1 RTT sooner on 3G.
const SESSION_HINT = 'had_session'
export const hadSession = () => localStorage.getItem(SESSION_HINT) === '1'
function setToken(t: string | null): void {
  accessToken = t
  if (t) localStorage.setItem(SESSION_HINT, '1')
  else localStorage.removeItem(SESSION_HINT)
}

// Called once the session is gone for good (refresh failed); AuthProvider logs the user out.
let unauthorized: (() => void) | null = null
export function onUnauthorized(cb: (() => void) | null): void {
  unauthorized = cb
}

// A 401 that means "your token is stale", not "wrong password".
const isStale = (e: ApiError) =>
  e.status === 401 && (e.code === 'invalid_token' || e.code === 'not_authenticated')

async function request<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
  const timeout = AbortSignal.timeout(TIMEOUT_MS)
  const signal = init.signal ? AbortSignal.any([init.signal, timeout]) : timeout

  let res: Response
  try {
    res = await fetch(`${BASE}/api${path}`, {
      ...init,
      headers,
      signal,
      credentials: 'include',
    })
  } catch {
    if (init.signal?.aborted) throw new ApiError('aborted', 0)
    throw new ApiError(timeout.aborted ? 'timeout' : 'network', 0)
  }

  if (!res.ok) {
    const err = await errorFrom(res)
    if (isStale(err) && path !== '/auth/refresh') {
      if (retry && (await refresh())) return request<T>(path, init, false)
      unauthorized?.()
    }
    throw err
  }
  if (res.status === 204) return undefined as T
  // CSV exports come back as a file, everything else as JSON.
  return (res.headers.get('content-type')?.startsWith('text/csv') ? res.blob() : res.json()) as T
}

/** Read `data:` events until `done` or EOF. Tolerates CRLF, multi-line data, a last event
 * without its blank line, and chunks split anywhere; malformed events are skipped. */
export async function readSSE(
  body: ReadableStream<BufferSource>,
  onEvent: (e: ChatEvent) => void,
): Promise<void> {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader()
  let raw = '' // a trailing "\r" waits here: the "\n" of its CRLF may be in the next chunk
  let buf = ''
  // Returns true on `done`.
  const emit = (block: string): boolean => {
    const data = block
      .split('\n')
      .filter((l) => l.startsWith('data:'))
      .map((l) => l.slice(5).replace(/^ /, ''))
      .join('\n')
    if (!data) return false
    let e: ChatEvent
    try {
      e = JSON.parse(data) as ChatEvent
    } catch {
      return false
    }
    if (e?.type === 'done') return true
    if (e && typeof e.type === 'string') onEvent(e)
    return false
  }
  for (;;) {
    const { value, done } = await reader.read()
    raw += value ?? ''
    const cut = !done && raw.endsWith('\r') ? raw.length - 1 : raw.length
    buf += raw.slice(0, cut).replace(/\r\n?/g, '\n')
    raw = raw.slice(cut)
    const blocks = buf.split('\n\n')
    buf = done ? '' : (blocks.pop() ?? '')
    for (const b of blocks) {
      if (emit(b)) {
        await reader.cancel().catch(() => undefined)
        return
      }
    }
    if (done) return
  }
}

// Hand a downloaded Blob to the browser as a file.
export function saveFile(blob: Blob, name: string): void {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  URL.revokeObjectURL(a.href)
}

function post<T>(path: string, body?: unknown, method = 'POST', key?: string): Promise<T> {
  return request<T>(path, {
    method,
    body: body ? JSON.stringify(body) : undefined,
    headers: key ? { 'Idempotency-Key': key } : undefined,
  })
}

const paged = (path: string, cursor?: string | null) =>
  cursor ? `${path}?cursor=${encodeURIComponent(cursor)}` : path
/** `path?a=1&b=2`, leaving out empty values. */
const query = (path: string, params: Record<string, string | null | undefined>) => {
  const qs = new URLSearchParams(Object.entries(params).filter((e): e is [string, string] => !!e[1]))
  return qs.size ? `${path}?${qs}` : path
}

async function putToR2(url: string, body: Blob): Promise<void> {
  const res = await fetch(url, {
    method: 'PUT',
    body,
    headers: { 'Content-Type': body.type },
  }).catch(() => null)
  if (!res?.ok) throw new ApiError(res ? 'upload_failed' : 'network', res?.status ?? 0)
}

// Keep the new access token from a login-like response and hand back its user.
async function session(out: Promise<TokenOut>): Promise<User> {
  const { access_token, user } = await out
  setToken(access_token)
  return user
}

let inflight: Promise<User | null> | null = null

// Concurrent callers share one request, so the refresh token is rotated once.
export function refresh(): Promise<User | null> {
  inflight ??= post<TokenOut>('/auth/refresh')
    .then((out) => {
      setToken(out.access_token)
      return out.user
    })
    .catch(() => {
      setToken(null)
      return null
    })
    .finally(() => {
      inflight = null
    })
  return inflight
}

export const api = {
  signup: (body: SignupIn) => session(post<TokenOut>('/auth/signup', body)),
  login: (login: string, password: string) =>
    session(post<TokenOut>('/auth/login', { login, password })),
  verifyEmail: (token: string) => post<void>('/auth/email/verify', { token }),
  resendVerifyEmail: () => post<void>('/auth/email/resend'),
  forgotPassword: (email: string) => post<void>('/auth/password/forgot', { email }),
  resetPassword: (token: string, password: string) =>
    post<void>('/auth/password/reset', { token, password }),
  changePassword: (current_password: string, new_password: string) =>
    session(post<TokenOut>('/auth/password/change', { current_password, new_password })),
  sendPhoneCode: (phone: string) => post<void>('/auth/me/phone/otp/send', { phone }),
  verifyPhoneCode: (code: string) => post<User>('/auth/me/phone/otp/verify', { code }),
  async logout(push_endpoint?: string): Promise<void> {
    await post<void>('/auth/logout', { push_endpoint: push_endpoint ?? null }).catch(() => undefined)
    setToken(null)
  },
  me: () => request<User>('/auth/me'),
  exportMe: () => request<unknown>('/auth/me/export'),
  async deleteMe(): Promise<void> {
    await post<void>('/auth/me', undefined, 'DELETE')
    setToken(null)
  },

  myOrg: () => request<Me>('/orgs/me'),
  createOrg: (body: OrgIn) => post<Org>('/orgs', body),
  async uploadDoc(kind: DocKind, file: File): Promise<void> {
    const { doc, upload_url } = await post<{ doc: Doc; upload_url: string }>('/orgs/me/docs', {
      kind,
      content_type: file.type,
      size: file.size,
    })
    await putToR2(upload_url, file) // straight to R2: the file never passes through the API
    await post<Doc>(`/orgs/me/docs/${doc.id}/confirm`) // the API checks the stored file
  },

  adminOrgs: (status: OrgStatus | 'all', q: string, cursor?: string | null) =>
    request<Page<Org>>(query('/admin/orgs', { status, q, cursor })),
  adminUsers: (q: string, cursor?: string | null) =>
    request<Page<AdminUser>>(query('/admin/users', { q, cursor })),
  adminSuspendUser: (id: string, reason: string) =>
    post<AdminUser>(`/admin/users/${id}/suspend`, { reason }),
  adminUnsuspendUser: (id: string) => post<AdminUser>(`/admin/users/${id}/unsuspend`),
  adminResetPassword: (id: string) => post<void>(`/admin/users/${id}/password-reset`),
  adminSetAdmin: (id: string, is_admin: boolean) =>
    post<void>(`/admin/users/${id}/admin`, { is_admin }),
  adminAudit: (f: AuditFilter, cursor?: string | null) =>
    request<Page<AuditEntry>>(query('/admin/audit', { ...f, cursor })),
  adminTakedown: (id: string, reason: string) =>
    post<Listing>(`/admin/listings/${id}/takedown`, { reason }),
  adminCancelOrder: (id: string, reason: string) =>
    post<OrderDetail>(`/admin/orders/${id}/cancel`, { reason }),
  adminOrg: (id: string) => request<AdminOrg>(`/admin/orgs/${id}`),
  adminUnblockOrg: (id: string) => post<Org>(`/admin/orgs/${id}/unblock`),
  review: (id: string, action: ReviewAction, note: string) =>
    post<Org>(`/admin/orgs/${id}/review`, { action, note: note || null }),

  safetyRules: () => request<SafetyRule[]>('/listings/rules'),
  browse: (cursor?: string | null) => request<Page<BrowseListing>>(paged('/listings', cursor)),
  myListings: () => request<MyListing[]>('/listings/mine'),
  // `key`: one Idempotency-Key per form, so a double tap or retry creates one listing.
  createListing: (
    body: ListingIn,
    key: string,
    ai_parse_id?: number,
    need_id?: string,
    event_id?: string,
  ) =>
    post<Listing>(
      '/listings',
      {
        ...body,
        ai_parse_id: ai_parse_id ?? null,
        need_id: need_id ?? null,
        event_id: event_id ?? null,
      },
      'POST',
      key,
    ),
  editListing: (id: string, body: ListingIn) => post<Listing>(`/listings/${id}`, body, 'PUT'),
  withdrawListing: (id: string, force = false) =>
    post<Listing>(`/listings/${id}/withdraw`, { force }),
  templates: () => request<ListingTemplate[]>('/listings/templates'),
  createTemplate: (listingId: string, weekdays: number, remindAt: string) =>
    post<ListingTemplate>('/listings/templates', {
      listing_id: listingId,
      weekdays,
      remind_at: remindAt,
    }),
  patchTemplate: (id: string, patch: TemplatePatch) =>
    post<ListingTemplate>(`/listings/templates/${id}`, patch, 'PATCH'),
  deleteTemplate: (id: string) => post<void>(`/listings/templates/${id}`, undefined, 'DELETE'),
  announceEvent: (body: EventIn) => post<FoodEvent>('/events', body),
  myEvents: () => request<MyEvent[]>('/events/mine'),
  upcomingEvents: () => request<UpcomingEvent[]>('/events/upcoming'),
  setInterest: (id: string, on: boolean) =>
    post<void>(`/events/${id}/interest`, undefined, on ? 'POST' : 'DELETE'),
  cancelEvent: (id: string) => post<FoodEvent>(`/events/${id}/cancel`),
  activeReliefZones: () => request<ReliefZone[]>('/relief-zones/active'),
  adminReliefZones: () => request<ReliefZone[]>('/admin/relief-zones'),
  createReliefZone: (body: ReliefZoneIn) => post<ReliefZone>('/admin/relief-zones', body),
  endReliefZone: (id: string) => post<ReliefZone>(`/admin/relief-zones/${id}/end`),
  parseListing: (text: string) =>
    post<{ parse_id: number; draft: AiDraft; cap: string | null; clamped: boolean }>(
      '/ai/parse-listing',
      { text },
    ),
  async uploadPhoto(photo: Blob): Promise<{ key: string; url: string }> {
    const out = await post<{ key: string; url: string; upload_url: string }>('/listings/photos', {
      content_type: photo.type,
      size: photo.size,
    })
    await putToR2(out.upload_url, photo)
    return out
  },

  createNeed: (body: NeedIn) => post<Need>('/needs', body),
  myNeeds: (cursor?: string | null) => request<Page<Need>>(paged('/needs/mine', cursor)),
  editNeed: (id: string, body: NeedPatch) => post<Need>(`/needs/${id}`, body, 'PATCH'),
  closeNeed: (id: string) => post<Need>(`/needs/${id}/close`),
  reopenNeed: (id: string) => post<Need>(`/needs/${id}/reopen`),
  needsNear: (cursor?: string | null) => request<Page<NearNeed>>(paged('/needs/near', cursor)),
  needMatches: (id: string) => request<Match[]>(`/needs/${id}/matches`),

  createOrder: (listing_id: string, qty: number) =>
    post<OrderDetail>('/orders', { listing_id, qty }),
  // need_id links each order to the need it was suggested for (progress + auto-close).
  createGroupOrder: (items: { listing_id: string; qty: number; need_id?: string }[]) =>
    post<OrderDetail[]>('/orders/group', { items }),
  myOrders: () => request<Order[]>('/orders'),
  order: (id: string, signal?: AbortSignal) => request<OrderDetail>(`/orders/${id}`, { signal }),
  acceptOrder: (id: string, qty: number) => post<OrderDetail>(`/orders/${id}/accept`, { qty }),
  declineOrder: (id: string, reason: string) =>
    post<OrderDetail>(`/orders/${id}/decline`, { reason: reason || null }),
  cancelOrder: (id: string, reason: string) =>
    post<OrderDetail>(`/orders/${id}/cancel`, { reason }),
  proposeTransport: (id: string, body: TransportIn) =>
    post<OrderDetail>(`/orders/${id}/transport`, body),
  acceptTransport: (id: string, version: number) =>
    post<OrderDetail>(`/orders/${id}/transport/accept`, { version }),
  markReady: (id: string) => post<OrderDetail>(`/orders/${id}/ready`),
  markPickedUp: (id: string, code?: string) =>
    post<OrderDetail>(`/orders/${id}/picked-up`, code ? { code } : undefined),
  rateOrder: (id: string, body: RatingIn) => post<OrderDetail>(`/orders/${id}/rating`, body),
  setNoShow: (id: string, party: 'donor' | 'recipient') =>
    post<OrderDetail>(`/orders/${id}/no-show`, { party }),
  async receive(
    id: string,
    body: { qty_received: number; condition: Condition },
    photo: Blob | null,
  ): Promise<OrderDetail> {
    let key: string | null = null
    if (photo) {
      const up = await post<{ key: string; upload_url: string }>(`/orders/${id}/photo`, {
        content_type: photo.type,
        size: photo.size,
      })
      await putToR2(up.upload_url, photo)
      key = up.key
    }
    return post<OrderDetail>(`/orders/${id}/receive`, { ...body, photo: key })
  },
  messages: (id: string, after: number, signal?: AbortSignal) =>
    request<Message[]>(`/orders/${id}/messages?after=${after}`, { signal }),
  sendMessage: (id: string, body: string) => post<Message>(`/orders/${id}/messages`, { body }),

  // Server-sent events over a POST, so fetch + a stream reader instead of EventSource.
  // No client timeout: the server ends every answer within 45 s; `signal` is the Stop button.
  async assistantChat(
    text: string,
    onEvent: (e: ChatEvent) => void,
    signal?: AbortSignal,
    retry = true,
  ): Promise<void> {
    try {
      const res = await fetch(`${BASE}/api/assistant/chat`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        },
        body: JSON.stringify({ text }),
        credentials: 'include',
        signal,
      })
      if (!res.ok || !res.body) {
        const err = await errorFrom(res)
        if (isStale(err)) {
          if (retry && (await refresh())) return api.assistantChat(text, onEvent, signal, false)
          unauthorized?.()
        }
        throw err
      }
      await readSSE(res.body, onEvent)
    } catch (e) {
      if (e instanceof ApiError) throw e
      throw new ApiError(signal?.aborted ? 'aborted' : 'network', 0)
    }
  },

  adminOrders: (status: OrderStatus, cursor?: string | null) =>
    request<Page<Order>>(query('/admin/orders', { status, cursor })),
  resolveOrder: (id: string, note: string, billable_qty: number | null) =>
    post<OrderDetail>(`/admin/orders/${id}/resolve`, { note, billable_qty }),

  myInvoices: () => request<Invoice[]>('/fees/invoices'),
  myInvoiceCsv: (month: string) => request<Blob>(`/fees/invoices/${month}/csv`),
  adminInvoices: (month: string, signal?: AbortSignal) =>
    request<Invoice[]>(`/admin/invoices?month=${month}`, { signal }),
  adminInvoiceCsv: (org: string, month: string) =>
    request<Blob>(`/admin/invoices/${org}/${month}/csv`),
  markInvoicePaid: (id: number, paid_ref: string) =>
    post<Invoice>(`/admin/invoices/${id}/paid`, { paid_ref }),
  markInvoiceUnpaid: (id: number, reason: string) =>
    post<Invoice>(`/admin/invoices/${id}/unpaid`, { reason }),
  voidInvoice: (id: number, reason: string) =>
    post<Invoice>(`/admin/invoices/${id}/void`, { reason }),
  impact: () => request<Impact>('/impact'),
  myImpact: () => request<MyImpact>('/impact/me'),
  metrics: (days: number, signal?: AbortSignal) =>
    request<Metrics>(`/admin/metrics?days=${days}`, { signal }),

  notifications: (lang: string, cursor?: string | null) =>
    request<Page<AppNotification>>(
      `/notifications?lang=${lang === 'en' ? 'en' : 'bn'}` +
        (cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''),
    ),
  unreadCount: () => request<{ count: number }>('/notifications/unread-count'),
  markNotificationRead: (id: number) => post<void>(`/notifications/${id}/read`),
  markNotificationsRead: () => post<void>('/notifications/read-all'),
  pushConfig: () => request<{ vapid_public_key: string }>('/notifications/push-config'),
  subscribePush: (sub: PushSubscriptionJSON) => post<void>('/notifications/subscriptions', sub),
  notificationPrefs: () => request<NotificationPrefs>('/notifications/prefs'),
  setNotificationPrefs: (prefs: NotificationPrefs) =>
    post<NotificationPrefs>('/notifications/prefs', prefs, 'PUT'),
}

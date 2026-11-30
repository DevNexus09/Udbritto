// shortcut: hand-written types for the few auth endpoints; generate from /api/openapi.json
// once openapi-typescript supports TypeScript 7 (or when the API surface grows in Phase 1).
export type User = { id: string; phone: string; locale: string }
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
}
export type Org = Required<OrgIn> & {
  id: string
  name_en: string | null
  zone: string | null
  verification_status: OrgStatus
  review_note: string | null
  created_at: string
}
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
export type AdminOrg = {
  org: Org
  docs: (Doc & { url: string })[]
  member_phones: string[]
}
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
  created_at: string
}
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
type OrgInfo = { org_name_bn: string; org_type: OrgType; zone: string | null }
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
}
export type Need = NeedIn & {
  id: string
  org_id: string
  state: 'open' | 'closed' | 'expired'
  created_at: string
}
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
  parts: MatchPart[] // two parts = split pickup from two restaurants
  food_cost: number
  transport_mode: Mode
  transport_cost: number
  total_cost: number
  minutes: number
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
  group_id: string | null // shared by the parts of a split pickup
  side: 'donor' | 'recipient' | 'admin'
  status: OrderStatus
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
  created_at: string
}
export type OrderDetail = Order & {
  donor_contact: Contact | null // null until the donor accepts
  recipient_contact: Contact | null
  receipt_photo_url: string | null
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
  'transport_proposed',
  'deadline_soon',
  'need_match',
  'verification',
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

export type Invoice = {
  org_id: string
  org_name_bn: string
  month: string // YYYY-MM
  orders: number
  food_value: number // taka
  fee_amount: number // taka
  paid: boolean
  paid_at: string | null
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
}

export class ApiError extends Error {
  readonly code: string
  readonly status: number
  constructor(code: string, status: number) {
    super(code)
    this.code = code
    this.status = status
  }
}

const BASE = import.meta.env.VITE_API_URL ?? ''
let accessToken: string | null = null // kept in memory only; the refresh cookie is httpOnly

async function request<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)

  let res: Response
  try {
    res = await fetch(`${BASE}/api${path}`, {
      ...init,
      headers,
      credentials: 'include',
    })
  } catch {
    throw new ApiError('network', 0)
  }

  if (res.status === 401 && retry && !path.startsWith('/auth/')) {
    if (await refresh()) return request<T>(path, init, false)
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { detail?: unknown }
    throw new ApiError(typeof body.detail === 'string' ? body.detail : 'unknown', res.status)
  }
  if (res.status === 204) return undefined as T
  // CSV exports come back as a file, everything else as JSON.
  return (res.headers.get('content-type')?.startsWith('text/csv') ? res.blob() : res.json()) as T
}

// Hand a downloaded Blob to the browser as a file.
export function saveFile(blob: Blob, name: string): void {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  URL.revokeObjectURL(a.href)
}

function post<T>(path: string, body?: unknown, method = 'POST'): Promise<T> {
  return request<T>(path, {
    method,
    body: body ? JSON.stringify(body) : undefined,
  })
}

async function putToR2(url: string, body: Blob): Promise<void> {
  const res = await fetch(url, {
    method: 'PUT',
    body,
    headers: { 'Content-Type': body.type },
  }).catch(() => null)
  if (!res?.ok) throw new ApiError(res ? 'upload_failed' : 'network', res?.status ?? 0)
}

let inflight: Promise<User | null> | null = null

// Concurrent callers share one request, so the refresh token is rotated once.
export function refresh(): Promise<User | null> {
  inflight ??= post<TokenOut>('/auth/refresh')
    .then((out) => {
      accessToken = out.access_token
      return out.user
    })
    .catch(() => {
      accessToken = null
      return null
    })
    .finally(() => {
      inflight = null
    })
  return inflight
}

export const api = {
  sendOtp: (phone: string) => post<void>('/auth/otp/send', { phone }),
  async verifyOtp(phone: string, code: string): Promise<User> {
    const out = await post<TokenOut>('/auth/otp/verify', { phone, code })
    accessToken = out.access_token
    return out.user
  },
  async logout(): Promise<void> {
    await post<void>('/auth/logout').catch(() => undefined)
    accessToken = null
  },
  me: () => request<User>('/auth/me'),
  exportMe: () => request<unknown>('/auth/me/export'),
  async deleteMe(): Promise<void> {
    await post<void>('/auth/me', undefined, 'DELETE')
    accessToken = null
  },

  myOrg: () => request<Me>('/orgs/me'),
  createOrg: (body: OrgIn) => post<Org>('/orgs', body),
  async uploadDoc(kind: DocKind, file: File): Promise<void> {
    const { upload_url } = await post<{ upload_url: string }>('/orgs/me/docs', {
      kind,
      content_type: file.type,
    })
    await putToR2(upload_url, file) // straight to R2: the file never passes through the API
  },

  adminOrgs: (status: OrgStatus) => request<Org[]>(`/admin/orgs?status=${status}`),
  adminOrg: (id: string) => request<AdminOrg>(`/admin/orgs/${id}`),
  review: (id: string, action: ReviewAction, note: string) =>
    post<Org>(`/admin/orgs/${id}/review`, { action, note: note || null }),

  safetyRules: () => request<SafetyRule[]>('/listings/rules'),
  browse: () => request<BrowseListing[]>('/listings'),
  myListings: () => request<Listing[]>('/listings/mine'),
  createListing: (body: ListingIn, ai_parse_id?: number) =>
    post<Listing>('/listings', { ...body, ai_parse_id: ai_parse_id ?? null }),
  editListing: (id: string, body: ListingIn) => post<Listing>(`/listings/${id}`, body, 'PUT'),
  withdrawListing: (id: string) => post<Listing>(`/listings/${id}/withdraw`),
  parseListing: (text: string) =>
    post<{ parse_id: number; draft: AiDraft; cap: string | null; clamped: boolean }>(
      '/ai/parse-listing',
      { text },
    ),
  async uploadPhoto(photo: Blob): Promise<{ key: string; url: string }> {
    const out = await post<{ key: string; url: string; upload_url: string }>('/listings/photos', {
      content_type: photo.type,
    })
    await putToR2(out.upload_url, photo)
    return out
  },

  createNeed: (body: NeedIn) => post<Need>('/needs', body),
  myNeeds: () => request<Need[]>('/needs/mine'),
  closeNeed: (id: string) => post<Need>(`/needs/${id}/close`),
  needsNear: () => request<NearNeed[]>('/needs/near'),
  needMatches: (id: string) => request<Match[]>(`/needs/${id}/matches`),

  createOrder: (listing_id: string, qty: number) =>
    post<OrderDetail>('/orders', { listing_id, qty }),
  createGroupOrder: (items: { listing_id: string; qty: number }[]) =>
    post<OrderDetail[]>('/orders/group', { items }),
  myOrders: () => request<Order[]>('/orders'),
  order: (id: string) => request<OrderDetail>(`/orders/${id}`),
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
  markPickedUp: (id: string) => post<OrderDetail>(`/orders/${id}/picked-up`),
  async receive(
    id: string,
    body: { qty_received: number; condition: Condition },
    photo: Blob | null,
  ): Promise<OrderDetail> {
    let key: string | null = null
    if (photo) {
      const up = await post<{ key: string; upload_url: string }>(`/orders/${id}/photo`, {
        content_type: photo.type,
      })
      await putToR2(up.upload_url, photo)
      key = up.key
    }
    return post<OrderDetail>(`/orders/${id}/receive`, { ...body, photo: key })
  },
  messages: (id: string, after: number) =>
    request<Message[]>(`/orders/${id}/messages?after=${after}`),
  sendMessage: (id: string, body: string) => post<Message>(`/orders/${id}/messages`, { body }),

  // Server-sent events over a POST, so fetch + a stream reader instead of EventSource.
  async assistantChat(text: string, onEvent: (e: ChatEvent) => void, retry = true): Promise<void> {
    let res: Response
    try {
      res = await fetch(`${BASE}/api/assistant/chat`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        },
        body: JSON.stringify({ text }),
        credentials: 'include',
      })
    } catch {
      throw new ApiError('network', 0)
    }
    if (res.status === 401 && retry && (await refresh()))
      return api.assistantChat(text, onEvent, false)
    if (!res.ok || !res.body) {
      const body = (await res.json().catch(() => ({}))) as { detail?: unknown }
      throw new ApiError(typeof body.detail === 'string' ? body.detail : 'unknown', res.status)
    }
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
    let buf = ''
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buf += value
      const chunks = buf.split('\n\n')
      buf = chunks.pop() ?? ''
      for (const c of chunks)
        if (c.startsWith('data: ')) onEvent(JSON.parse(c.slice(6)) as ChatEvent)
    }
  },

  adminOrders: (status: OrderStatus) => request<Order[]>(`/admin/orders?status=${status}`),
  resolveOrder: (id: string, note: string, billable_qty: number | null) =>
    post<OrderDetail>(`/admin/orders/${id}/resolve`, { note, billable_qty }),

  myInvoices: () => request<Invoice[]>('/fees/invoices'),
  myInvoiceCsv: (month: string) => request<Blob>(`/fees/invoices/${month}/csv`),
  adminInvoices: (month: string) => request<Invoice[]>(`/admin/invoices?month=${month}`),
  adminInvoiceCsv: (org: string, month: string) =>
    request<Blob>(`/admin/invoices/${org}/${month}/csv`),
  markInvoicePaid: (org: string, month: string) =>
    post<Invoice>(`/admin/invoices/${org}/${month}/paid`),
  impact: () => request<Impact>('/impact'),
  myImpact: () => request<Impact>('/impact/me'),
  metrics: (days: number) => request<Metrics>(`/admin/metrics?days=${days}`),

  notifications: (lang: string) =>
    request<AppNotification[]>(`/notifications?lang=${lang === 'en' ? 'en' : 'bn'}`),
  markNotificationsRead: () => post<void>('/notifications/read'),
  pushConfig: () => request<{ vapid_public_key: string }>('/notifications/push-config'),
  subscribePush: (sub: PushSubscriptionJSON) => post<void>('/notifications/subscriptions', sub),
  notificationPrefs: () => request<{ muted: NotificationType[] }>('/notifications/prefs'),
  setNotificationPrefs: (muted: NotificationType[]) =>
    post<{ muted: NotificationType[] }>('/notifications/prefs', { muted }, 'PUT'),
}

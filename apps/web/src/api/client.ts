// shortcut: hand-written types for the few auth endpoints; generate from /api/openapi.json
// once openapi-typescript supports TypeScript 7 (or when the API surface grows in Phase 1).
export type User = { id: string; phone: string; locale: string }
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
  return (res.status === 204 ? undefined : await res.json()) as T
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    body: body ? JSON.stringify(body) : undefined,
  })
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

  myOrg: () => request<Me>('/orgs/me'),
  createOrg: (body: OrgIn) => post<Org>('/orgs', body),
  async uploadDoc(kind: DocKind, file: File): Promise<void> {
    const { upload_url } = await post<{ upload_url: string }>('/orgs/me/docs', {
      kind,
      content_type: file.type,
    })
    // Straight to R2: the file never passes through the API.
    const res = await fetch(upload_url, {
      method: 'PUT',
      body: file,
      headers: { 'Content-Type': file.type },
    }).catch(() => null)
    if (!res?.ok) throw new ApiError(res ? 'upload_failed' : 'network', res?.status ?? 0)
  },

  adminOrgs: (status: OrgStatus) => request<Org[]>(`/admin/orgs?status=${status}`),
  adminOrg: (id: string) => request<AdminOrg>(`/admin/orgs/${id}`),
  review: (id: string, action: ReviewAction, note: string) =>
    post<Org>(`/admin/orgs/${id}/review`, { action, note: note || null }),
}

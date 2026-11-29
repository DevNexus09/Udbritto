// shortcut: hand-written types for the few auth endpoints; generate from /api/openapi.json
// once openapi-typescript supports TypeScript 7 (or when the API surface grows in Phase 1).
export type User = { id: string; phone: string; locale: string }
type TokenOut = { access_token: string; user: User }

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
    res = await fetch(`${BASE}/api${path}`, { ...init, headers, credentials: 'include' })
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
  return request<T>(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined })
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
}

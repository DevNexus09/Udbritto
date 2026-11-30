import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, fieldErrors, hadSession, onUnauthorized, readSSE, type ChatEvent } from './client'

// Node has no localStorage; the client keeps its session hint there.
const store = new Map<string, string>()
vi.stubGlobal('localStorage', {
  getItem: (k: string) => store.get(k) ?? null,
  setItem: (k: string, v: string) => void store.set(k, v),
  removeItem: (k: string) => void store.delete(k),
})

const enc = new TextEncoder()
const stream = (...chunks: string[]) =>
  new ReadableStream<Uint8Array<ArrayBuffer>>({
    start(c) {
      for (const x of chunks) c.enqueue(enc.encode(x))
      c.close()
    },
  })
async function events(...chunks: string[]): Promise<ChatEvent[]> {
  const out: ChatEvent[] = []
  await readSSE(stream(...chunks), (e) => out.push(e))
  return out
}
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

afterEach(() => {
  vi.restoreAllMocks()
  onUnauthorized(null)
})

describe('readSSE', () => {
  it('reads LF events split across chunks', async () => {
    expect(await events('data: {"type":"te', 'xt","text":"a"}\n\ndata: {"type":"text","text":"b"}\n\n')).toEqual([
      { type: 'text', text: 'a' },
      { type: 'text', text: 'b' },
    ])
  })

  it('handles CRLF, even when the CR and LF land in different chunks', async () => {
    expect(await events('data: {"type":"text","text":"a"}\r', '\n\r\n', 'data: {"type":"text","text":"b"}\r\n\r\n')).toEqual([
      { type: 'text', text: 'a' },
      { type: 'text', text: 'b' },
    ])
  })

  it('joins multi-line data and flushes the last event at EOF', async () => {
    expect(await events('data: {"type":"text",\ndata: "text":"x"}\n\n', 'data: {"type":"error","code":"ai_failed"}')).toEqual([
      { type: 'text', text: 'x' },
      { type: 'error', code: 'ai_failed' },
    ])
  })

  it('skips malformed events and comments instead of throwing', async () => {
    expect(await events(': ping\n\ndata: {nope\n\ndata: {"type":"text","text":"ok"}\n\n')).toEqual([
      { type: 'text', text: 'ok' },
    ])
  })

  it('stops at done', async () => {
    expect(await events('data: {"type":"done"}\n\ndata: {"type":"text","text":"late"}\n\n')).toEqual([])
  })

  it('keeps multi-byte Bangla split mid-character', async () => {
    const bytes = enc.encode('data: {"type":"text","text":"খাবার"}\n\n')
    const s = new ReadableStream<Uint8Array<ArrayBuffer>>({
      start(c) {
        c.enqueue(bytes.slice(0, 30))
        c.enqueue(bytes.slice(30))
        c.close()
      },
    })
    const out: ChatEvent[] = []
    await readSSE(s, (e) => out.push(e))
    expect(out).toEqual([{ type: 'text', text: 'খাবার' }])
  })
})

describe('error mapping', () => {
  it('maps FastAPI 422 detail to field errors', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      json(422, {
        detail: [
          { loc: ['body', 'quantity'], type: 'greater_than', msg: 'x' },
          { loc: ['body', 'items', 0, 'qty'], type: 'missing', msg: 'x' },
        ],
      }),
    )
    const e = await api.createNeed({} as never).catch((x: unknown) => x)
    expect(e).toBeInstanceOf(ApiError)
    expect((e as ApiError).code).toBe('validation')
    expect((e as ApiError).fields).toEqual({ quantity: 'greater_than', qty: 'missing' })
  })

  it('keeps string codes', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(409, { detail: 'invalid_transition' }))
    await expect(api.markReady('o1')).rejects.toMatchObject({ code: 'invalid_transition', status: 409 })
  })

  it('fieldErrors ignores non-arrays', () => {
    expect(fieldErrors('nope')).toEqual({})
  })
})

describe('session refresh', () => {
  it('refreshes once for concurrent 401s, then retries both', async () => {
    let refreshes = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
      if (String(url).endsWith('/auth/refresh')) {
        refreshes++
        await new Promise((r) => setTimeout(r, 5))
        return json(200, { access_token: 'new', user: { id: 'u' } })
      }
      const auth = new Headers(init?.headers).get('Authorization')
      return auth === 'Bearer new' ? json(200, { count: 1 }) : json(401, { detail: 'invalid_token' })
    })
    const [a, b] = await Promise.all([api.unreadCount(), api.unreadCount()])
    expect([a, b]).toEqual([{ count: 1 }, { count: 1 }])
    expect(refreshes).toBe(1)
    expect(hadSession()).toBe(true) // startup will restore this session next time
  })

  it('tells the app when the session is gone for good', async () => {
    const gone = vi.fn()
    onUnauthorized(gone)
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => json(401, { detail: 'not_authenticated' }))
    await expect(api.myOrders()).rejects.toMatchObject({ code: 'not_authenticated' })
    expect(gone).toHaveBeenCalledOnce()
    expect(hadSession()).toBe(false) // nothing left to restore
  })

  it('does not log out on a wrong password', async () => {
    const gone = vi.fn()
    onUnauthorized(gone)
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(401, { detail: 'invalid_credentials' }))
    await expect(api.login('a', 'b')).rejects.toMatchObject({ code: 'invalid_credentials' })
    expect(gone).not.toHaveBeenCalled()
  })
})

describe('timeouts and cancellation', () => {
  // fetch that only ends when its signal aborts, like a hung server.
  const hang = (_: unknown, init?: RequestInit) =>
    new Promise<Response>((_, reject) =>
      init?.signal?.addEventListener('abort', () => reject(new DOMException('', 'AbortError'))),
    )

  it('gives up with "timeout"', async () => {
    // The 20 s timer, shortened: fires 5 ms into the hung request.
    vi.spyOn(AbortSignal, 'timeout').mockImplementation(() => {
      const c = new AbortController()
      setTimeout(() => c.abort(), 5)
      return c.signal
    })
    vi.spyOn(globalThis, 'fetch').mockImplementation(hang as typeof fetch)
    await expect(api.myOrders()).rejects.toMatchObject({ code: 'timeout' })
  })

  it('reports a caller abort as "aborted"', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(hang as typeof fetch)
    const ctl = new AbortController()
    const p = api.order('o1', ctl.signal)
    ctl.abort()
    await expect(p).rejects.toMatchObject({ code: 'aborted' })
  })
})

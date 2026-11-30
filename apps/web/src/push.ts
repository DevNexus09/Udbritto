import { api } from './api/client'

export type PushState = 'unsupported' | 'denied' | 'off' | 'on'

const supported = () =>
  'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window

export async function pushState(): Promise<PushState> {
  if (!supported()) return 'unsupported'
  if (Notification.permission === 'denied') return 'denied'
  const reg = await navigator.serviceWorker.getRegistration()
  return (await reg?.pushManager.getSubscription()) ? 'on' : 'off'
}

function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const b64 = (base64url + '='.repeat((4 - (base64url.length % 4)) % 4))
    .replace(/-/g, '+')
    .replace(/_/g, '/')
  return Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))
}

// "<user id> <endpoint>" last sent to the API from this browser, so syncPush can skip repeats.
const SENT_KEY = 'push_sent'

async function currentEndpoint(): Promise<string | undefined> {
  if (!supported()) return undefined
  const reg = await navigator.serviceWorker.getRegistration()
  return (await reg?.pushManager.getSubscription())?.endpoint
}

/** Ask permission (if needed), subscribe this device and tell the API. Returns the new state. */
export async function enablePush(userId: string): Promise<PushState> {
  if (!supported()) return 'unsupported'
  if ((await Notification.requestPermission()) !== 'granted') return pushState()
  const { vapid_public_key } = await api.pushConfig()
  if (!vapid_public_key) return 'off' // server has push turned off (dev)
  const reg = await navigator.serviceWorker.ready
  const sub =
    (await reg.pushManager.getSubscription()) ??
    (await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: keyBytes(vapid_public_key),
    }))
  await api.subscribePush(sub.toJSON())
  localStorage.setItem(SENT_KEY, `${userId} ${sub.endpoint}`)
  return 'on'
}

/** After login or a browser-side endpoint change, bind this device to the user. Only calls the
 * API when the user or endpoint differs from what was last sent. */
export async function syncPush(userId: string): Promise<void> {
  if (!supported() || Notification.permission !== 'granted') return
  const endpoint = await currentEndpoint()
  if (endpoint && localStorage.getItem(SENT_KEY) === `${userId} ${endpoint}`) return
  await enablePush(userId).catch(() => {})
}

/** The endpoint to drop server-side on logout; forgets the "sent" marker either way. */
export async function forgetPush(): Promise<string | undefined> {
  localStorage.removeItem(SENT_KEY)
  return currentEndpoint().catch(() => undefined)
}

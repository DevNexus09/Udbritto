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

/** Ask permission (if needed), subscribe this device and tell the API. Returns the new state. */
export async function enablePush(): Promise<PushState> {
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
  return 'on'
}

/** Re-send an existing subscription after login, so the device is bound to this user. */
export async function syncPush(): Promise<void> {
  if (supported() && Notification.permission === 'granted') await enablePush().catch(() => {})
}

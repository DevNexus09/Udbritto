// Imported into the Workbox service worker (vite.config.ts → workbox.importScripts).
self.addEventListener('push', (event) => {
  const data = event.data ? event.data.json() : {}
  event.waitUntil(
    self.registration.showNotification(data.title || 'উদ্বৃত্ত', {
      body: data.body,
      tag: data.tag,
      icon: '/favicon.svg',
      data: { url: data.url || '/' },
    }),
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const url = new URL(event.notification.data.url, self.location.origin).href
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((wins) => {
      const win = wins.find((w) => w.url.startsWith(self.location.origin))
      return win ? win.navigate(url).then((w) => w && w.focus()) : self.clients.openWindow(url)
    }),
  )
})

// The browser rotated or dropped the subscription: make a new one and let open pages tell the API
// (the worker has no access token). With no page open, syncPush sends it on the next visit.
self.addEventListener('pushsubscriptionchange', (event) => {
  const options = event.oldSubscription?.options
  if (!options?.applicationServerKey) return
  event.waitUntil(
    self.registration.pushManager
      .subscribe(options)
      .then(() => self.clients.matchAll({ type: 'window' }))
      .then((wins) => wins.forEach((w) => w.postMessage('push-changed'))),
  )
})

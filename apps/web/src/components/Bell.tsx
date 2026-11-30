import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from './Icon'
import { Link, useLocation } from 'react-router'
import { api } from '../api/client'
import { useAuth } from '../auth'
import { digits } from '../i18n'
import { enablePush, syncPush } from '../push'

// Fired by the notifications page after marking items read, so the badge updates at once.
export const UNREAD_CHANGED = 'unread-changed'

// shortcut: polls the count every 60 s while visible (and on navigation); push covers urgency.
export function Bell() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { pathname } = useLocation()
  const [unread, setUnread] = useState(0)

  useEffect(() => {
    if (!user) return
    void syncPush(user.id)
    // Installing the PWA is the natural moment to offer push (PLAN Phase 7).
    const onInstall = () => void enablePush(user.id).catch(() => {})
    // The service worker re-subscribed (pushsubscriptionchange): send the new endpoint.
    const onMessage = (e: MessageEvent) => e.data === 'push-changed' && void syncPush(user.id)
    window.addEventListener('appinstalled', onInstall)
    navigator.serviceWorker?.addEventListener('message', onMessage)
    return () => {
      window.removeEventListener('appinstalled', onInstall)
      navigator.serviceWorker?.removeEventListener('message', onMessage)
    }
  }, [user])

  useEffect(() => {
    if (!user) return
    const load = () => {
      if (document.visibilityState !== 'visible') return // no polling in a background tab
      api.unreadCount().then(
        (r) => setUnread(r.count),
        () => {},
      )
    }
    load()
    const id = setInterval(load, 60_000)
    document.addEventListener('visibilitychange', load)
    window.addEventListener(UNREAD_CHANGED, load) // the list page just marked items read
    return () => {
      clearInterval(id)
      document.removeEventListener('visibilitychange', load)
      window.removeEventListener(UNREAD_CHANGED, load)
    }
  }, [user, pathname])

  if (!user) return null
  return (
    <Link
      to="/notifications"
      aria-label={t('notif.bell', { count: unread })}
      className="relative rounded-full p-2 text-gray-600 hover:bg-gray-100 hover:text-gray-900"
    >
      <Icon name="bell" className="size-6" />
      {unread > 0 && (
        <span className="absolute -top-0.5 -right-0.5 min-w-5 rounded-full bg-red-600 px-1.5 text-center text-[11px] leading-5 font-semibold text-white ring-2 ring-white">
          {digits(String(Math.min(unread, 99)))}
        </span>
      )}
    </Link>
  )
}

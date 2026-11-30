import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from './Icon'
import { Link, useLocation } from 'react-router'
import { api } from '../api/client'
import { useAuth } from '../auth'
import { digits } from '../i18n'
import { enablePush, syncPush } from '../push'

// shortcut: polls every 60 s (and on navigation); push covers the urgent cases.
export function Bell() {
  const { t, i18n } = useTranslation()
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
    const load = () =>
      api.notifications(i18n.language).then(
        (ns) => setUnread(ns.filter((n) => !n.read_at).length),
        () => {},
      )
    load()
    const id = setInterval(load, 60_000)
    return () => clearInterval(id)
  }, [user, pathname, i18n.language])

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

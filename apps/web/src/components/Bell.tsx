import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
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
    void syncPush()
    // Installing the PWA is the natural moment to offer push (PLAN Phase 7).
    const onInstall = () => void enablePush().catch(() => {})
    window.addEventListener('appinstalled', onInstall)
    return () => window.removeEventListener('appinstalled', onInstall)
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
      className="relative rounded-lg border border-green-700 px-3 py-1.5 text-sm text-green-800"
    >
      <span aria-hidden>🔔</span>
      {unread > 0 && (
        <span className="absolute -top-2 -right-2 rounded-full bg-red-600 px-1.5 text-xs text-white">
          {digits(String(Math.min(unread, 99)))}
        </span>
      )}
    </Link>
  )
}

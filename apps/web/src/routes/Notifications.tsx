import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import {
  api,
  ApiError,
  NOTIFICATION_TYPES,
  type AppNotification,
  type NotificationType,
} from '../api/client'
import { useAuth } from '../auth'
import { fmtTime } from '../i18n'
import { enablePush, pushState, type PushState } from '../push'
import { errorBox, primaryBtn } from '../ui'

export function Notifications() {
  const { t, i18n } = useTranslation()
  const { user } = useAuth()
  const [items, setItems] = useState<AppNotification[] | null>(null)
  const [muted, setMuted] = useState<NotificationType[] | null>(null)
  const [push, setPush] = useState<PushState | null>(null)
  const [error, setError] = useState<string | null>(null)
  const fail = (e: unknown) => setError(e instanceof ApiError ? e.code : 'unknown')

  useEffect(() => {
    if (!user) return
    api.notifications(i18n.language).then((ns) => {
      setItems(ns)
      if (ns.some((n) => !n.read_at)) void api.markNotificationsRead().catch(() => {})
    }, fail)
    api.notificationPrefs().then((p) => setMuted(p.muted), fail)
    void pushState().then(setPush)
  }, [user, i18n.language])

  if (!user) return <Navigate to="/login" replace />

  const toggle = (type: NotificationType) => {
    if (!muted) return
    const next = muted.includes(type) ? muted.filter((m) => m !== type) : [...muted, type]
    setMuted(next) // optimistic; the server's answer wins
    api.setNotificationPrefs(next).then((p) => setMuted(p.muted), fail)
  }

  return (
    <div className="space-y-5">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('notif.title')}</h2>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}

      {push === 'off' && (
        <button
          type="button"
          className={primaryBtn}
          onClick={() => void enablePush(user.id).then(setPush, fail)}
        >
          {t('notif.enablePush')}
        </button>
      )}
      {push && push !== 'off' && <p className="text-sm text-gray-600">{t(`notif.push_${push}`)}</p>}

      {items === null && !error && <p className="text-gray-500">{t('loading')}</p>}
      {items?.length === 0 && <p className="text-gray-600">{t('notif.empty')}</p>}
      <ul className="space-y-2">
        {items?.map((n) => (
          <li key={n.id}>
            <Link
              to={n.url}
              className={`block rounded-xl border px-4 py-3 shadow-sm transition hover:shadow-md ${n.read_at ? 'border-gray-200 bg-white' : 'border-green-600 bg-green-50'}`}
            >
              <p className="font-semibold">{n.title}</p>
              <p className="text-gray-700">{n.body}</p>
              <p className="text-xs text-gray-500">{fmtTime(n.created_at)}</p>
            </Link>
          </li>
        ))}
      </ul>

      {muted && (
        <fieldset className="space-y-2 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
          <legend className="px-1 font-semibold">{t('notif.prefs')}</legend>
          <p className="text-sm text-gray-600">{t('notif.prefsHelp')}</p>
          {NOTIFICATION_TYPES.map((type) => (
            <label key={type} className="flex min-h-11 items-center gap-3">
              <input
                type="checkbox"
                className="size-5 accent-green-700"
                checked={!muted.includes(type)}
                onChange={() => toggle(type)}
              />
              {t(`notif.type.${type}`)}
            </label>
          ))}
        </fieldset>
      )}
    </div>
  )
}

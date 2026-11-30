import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import {
  api,
  ApiError,
  NOTIFICATION_TYPES,
  type NotificationPrefs,
  type NotificationType,
} from '../api/client'
import { useAuth } from '../auth'
import { UNREAD_CHANGED } from '../components/Bell'
import { usePaged } from '../paged'
import { fmtTime } from '../i18n'
import { enablePush, pushState, type PushState } from '../push'
import { errorBox, outlineBtn, primaryBtn } from '../ui'

export function Notifications() {
  const { t, i18n } = useTranslation()
  const { user } = useAuth()
  const lang = i18n.language
  const load = useCallback((cursor?: string | null) => api.notifications(lang, cursor), [lang])
  const { items, error: loadError, reload, more, hasMore } = usePaged(load)
  const [prefs, setPrefs] = useState<NotificationPrefs | null>(null)
  const [push, setPush] = useState<PushState | null>(null)
  const [error, setError] = useState<string | null>(null)
  const fail = (e: unknown) => setError(e instanceof ApiError ? e.code : 'unknown')

  useEffect(() => {
    if (!user) return
    void reload()
    api.notificationPrefs().then(setPrefs, fail)
    void pushState().then(setPush)
  }, [user, reload])

  // Opening the list marks what's shown as read; the bell's badge follows at once.
  const unreadShown = items?.filter((n) => !n.read_at).map((n) => n.id) ?? []
  const unreadKey = unreadShown.join(',')
  useEffect(() => {
    if (!unreadKey) return
    void Promise.all(unreadKey.split(',').map((id) => api.markNotificationRead(Number(id))))
      .catch(() => {})
      .then(() => window.dispatchEvent(new Event(UNREAD_CHANGED)))
  }, [unreadKey])

  if (!user) return <Navigate to="/login" replace />

  const save = (next: NotificationPrefs) => {
    setPrefs(next) // optimistic; the server's answer wins
    api.setNotificationPrefs(next).then(setPrefs, fail)
  }
  const toggle = (type: NotificationType) => {
    if (!prefs) return
    const { muted } = prefs
    save({
      ...prefs,
      muted: muted.includes(type) ? muted.filter((m) => m !== type) : [...muted, type],
    })
  }
  const shownError = error ?? loadError

  return (
    <div className="space-y-5">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('notif.title')}</h2>
      {shownError && (
        <p role="alert" className={errorBox}>
          {t(`errors.${shownError}`, { defaultValue: t('errors.unknown') })}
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

      {items === null && !shownError && <p className="text-gray-500">{t('loading')}</p>}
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
      {hasMore && (
        <button type="button" onClick={() => void more()} className={outlineBtn}>
          {t('showMore')}
        </button>
      )}

      {prefs && (
        <fieldset className="space-y-2 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
          <legend className="px-1 font-semibold">{t('notif.prefs')}</legend>
          <p className="text-sm text-gray-600">{t('notif.prefsHelp')}</p>
          {NOTIFICATION_TYPES.map((type) => (
            <label key={type} className="flex min-h-11 items-center gap-3">
              <input
                type="checkbox"
                className="size-5 accent-green-700"
                checked={!prefs.muted.includes(type)}
                onChange={() => toggle(type)}
              />
              {t(`notif.type.${type}`)}
            </label>
          ))}
          <label className="flex min-h-11 items-center gap-3 border-t border-gray-100 pt-2">
            <input
              type="checkbox"
              className="size-5 accent-green-700"
              checked={prefs.email_fallback}
              onChange={() => save({ ...prefs, email_fallback: !prefs.email_fallback })}
            />
            {t('notif.emailFallback')}
          </label>
        </fieldset>
      )}
    </div>
  )
}

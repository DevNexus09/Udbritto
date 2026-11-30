import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useSearchParams } from 'react-router'
import { api } from '../api/client'
import { useAuth } from '../auth'
import { fmtTime, fromLocal, toLocal } from '../i18n'
import { usePaged } from '../paged'
import { errorBox, input, outlineBtn } from '../ui'

const FIELDS = ['action', 'entity', 'actor'] as const

function toDraft(key: string): Record<string, string> {
  const d = Object.fromEntries(new URLSearchParams(key))
  for (const k of ['from', 'to']) if (d[k]) d[k] = toLocal(d[k])
  return d
}

/** PLAN AD3: every audited admin and org action, newest first, with filters in the URL. */
export function AdminAudit() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [params, setParams] = useSearchParams()
  const key = params.toString()
  const load = useCallback(
    (cursor?: string | null) => api.adminAudit(Object.fromEntries(new URLSearchParams(key)), cursor),
    [key],
  )
  const { items, setItems, error, reload, more, hasMore } = usePaged(load)
  useEffect(() => {
    setItems(null)
    void reload()
  }, [reload, setItems])
  // The form mirrors the URL; reset it when the URL changes (an entity link, "clear").
  const [draft, setDraft] = useState(() => toDraft(key))
  const [draftKey, setDraftKey] = useState(key)
  if (draftKey !== key) {
    setDraftKey(key)
    setDraft(toDraft(key))
  }

  if (!user) return <Navigate to="/login" replace />
  const apply = (e: FormEvent) => {
    e.preventDefault()
    const next = new URLSearchParams()
    for (const [k, v] of Object.entries(draft)) {
      const val = k === 'from' || k === 'to' ? fromLocal(v) : v.trim()
      if (val) next.set(k, val)
    }
    setParams(next)
  }
  return (
    <div className="space-y-4">
      <Link
        to="/admin"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('audit.title')}</h2>
      <form onSubmit={apply} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {FIELDS.map((f) => (
          <label key={f} className="block space-y-1 text-sm">
            <span>{t(`audit.${f}`)}</span>
            <input
              className={input}
              maxLength={40}
              value={draft[f] ?? ''}
              onChange={(e) => setDraft({ ...draft, [f]: e.target.value })}
            />
          </label>
        ))}
        {(['from', 'to'] as const).map((f) => (
          <label key={f} className="block space-y-1 text-sm">
            <span>{t(`audit.${f}`)}</span>
            <input
              className={input}
              type="datetime-local"
              value={draft[f] ?? ''}
              onChange={(e) => setDraft({ ...draft, [f]: e.target.value })}
            />
          </label>
        ))}
        <div className="flex items-end gap-2">
          <button type="submit" className="rounded-xl bg-green-700 px-4 py-3 font-semibold text-white">
            {t('admin.search')}
          </button>
          <button type="button" className="px-2 py-3 underline" onClick={() => setParams({})}>
            {t('audit.clear')}
          </button>
        </div>
      </form>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!items && !error && <p className="text-gray-500">{t('loading')}</p>}
      {items?.length === 0 && <p className="text-gray-500">{t('admin.empty')}</p>}
      {items && items.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-gray-200 bg-white shadow-sm">
          <table className="w-full text-left text-sm">
            <thead className="bg-gray-50 text-gray-700">
              <tr>
                <th className="px-3 py-2">{t('audit.at')}</th>
                <th className="px-3 py-2">{t('audit.action')}</th>
                <th className="px-3 py-2">{t('audit.actor')}</th>
                <th className="px-3 py-2">{t('audit.entity')}</th>
                <th className="px-3 py-2">{t('audit.detail')}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((a) => (
                <tr key={a.id} className="border-t border-gray-100 align-top">
                  <td className="whitespace-nowrap px-3 py-2">{fmtTime(a.at)}</td>
                  <td className="px-3 py-2 font-mono">{a.action}</td>
                  <td className="px-3 py-2">{a.actor_username ?? t('audit.system')}</td>
                  <td className="px-3 py-2 font-mono text-xs">
                    <Link to={`/admin/audit?entity=${a.entity_id}`} className="underline">
                      {a.entity_id}
                    </Link>
                  </td>
                  <td className="max-w-xs break-words px-3 py-2 font-mono text-xs text-gray-700">
                    {Object.keys(a.detail).length > 0 ? JSON.stringify(a.detail) : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {hasMore && (
        <button type="button" onClick={() => void more()} className={outlineBtn}>
          {t('showMore')}
        </button>
      )}
    </div>
  )
}

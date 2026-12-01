import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ORG_STATUSES, type OrgStatus } from '../api/client'
import { useAuth } from '../auth'
import { digits } from '../i18n'
import { usePaged } from '../paged'
import { errorBox, input, outlineBtn } from '../ui'

const TABS = [...ORG_STATUSES, 'all'] as const
const navLink =
  'rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:border-green-700 hover:text-green-800'

export function AdminNav() {
  const { t } = useTranslation()
  return (
    <nav className="flex flex-wrap gap-x-5 gap-y-2">
      <Link to="/admin/users" className={navLink}>
        {t('adminUsers.title')}
      </Link>
      <Link to="/admin/disputes" className={navLink}>
        {t('admin.disputes')}
      </Link>
      <Link to="/admin/invoices" className={navLink}>
        {t('invoice.adminTitle')}
      </Link>
      <Link to="/admin/metrics" className={navLink}>
        {t('metrics.title')}
      </Link>
      <Link to="/admin/audit" className={navLink}>
        {t('audit.title')}
      </Link>
      <Link to="/admin/relief" className={navLink}>
        {t('relief.title')}
      </Link>
    </nav>
  )
}

export function Admin() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [status, setStatus] = useState<(typeof TABS)[number]>('pending')
  const [draft, setDraft] = useState('')
  const [q, setQ] = useState('')
  const load = useCallback(
    (cursor?: string | null) => api.adminOrgs(status, q, cursor),
    [status, q],
  )
  const { items: orgs, setItems, error, reload, more, hasMore } = usePaged(load)
  useEffect(() => {
    setItems(null)
    void reload()
  }, [reload, setItems])

  if (!user) return <Navigate to="/login" replace />
  const search = (e: FormEvent) => {
    e.preventDefault()
    setQ(draft.trim())
  }
  return (
    <div className="space-y-4">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('admin.title')}</h2>
      <AdminNav />
      <form role="search" onSubmit={search} className="flex gap-2">
        <input
          className={input}
          type="search"
          aria-label={t('admin.searchOrgs')}
          placeholder={t('admin.searchOrgs')}
          maxLength={100}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <button type="submit" className="rounded-xl bg-green-700 px-4 font-semibold text-white">
          {t('admin.search')}
        </button>
      </form>
      <div role="tablist" className="flex flex-wrap gap-2">
        {TABS.map((s) => (
          <button
            key={s}
            role="tab"
            aria-selected={s === status}
            onClick={() => setStatus(s)}
            className={`rounded-full px-3 py-1 text-sm ${s === status ? 'bg-green-700 text-white shadow-sm' : 'border border-gray-300 bg-white text-gray-700 hover:border-green-700'}`}
          >
            {s === 'all' ? t('admin.all') : t(`orgStatus.${s as OrgStatus}`)}
          </button>
        ))}
      </div>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!orgs && !error && <p className="text-gray-500">{t('loading')}</p>}
      {orgs?.length === 0 && <p className="text-gray-500">{t('admin.empty')}</p>}
      <ul className="space-y-2">
        {orgs?.map((o) => (
          <li key={o.id}>
            <Link
              to={`/admin/orgs/${o.id}`}
              className="block rounded-xl border border-gray-200 bg-white px-4 py-3 shadow-sm transition hover:border-green-600 hover:shadow-md"
            >
              <p className="font-semibold">{o.name_bn}</p>
              <p className="text-sm text-gray-600">
                {t(`orgType.${o.type}`)} · {t(`orgStatus.${o.verification_status}`)} ·{' '}
                {digits(new Date(o.created_at).toLocaleDateString())}
              </p>
            </Link>
          </li>
        ))}
      </ul>
      {hasMore && (
        <button type="button" onClick={() => void more()} className={outlineBtn}>
          {t('showMore')}
        </button>
      )}
    </div>
  )
}

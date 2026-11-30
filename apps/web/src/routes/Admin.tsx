import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, isAborted, ORG_STATUSES, type Org, type OrgStatus } from '../api/client'
import { useAuth } from '../auth'
import { digits } from '../i18n'
import { errorBox } from '../ui'

export function Admin() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [status, setStatus] = useState<OrgStatus>('pending')
  const [orgs, setOrgs] = useState<Org[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    // Aborted on tab switch, so a slow answer for the old tab can't overwrite the new one.
    const ctl = new AbortController()
    api
      .adminOrgs(status, ctl.signal)
      .then(setOrgs, (e) => isAborted(e) || setError(e instanceof ApiError ? e.code : 'unknown'))
    return () => ctl.abort()
  }, [status])

  if (!user) return <Navigate to="/login" replace />
  return (
    <div className="space-y-4">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('admin.title')}</h2>
      <nav className="flex flex-wrap gap-x-5 gap-y-2">
        <Link
          to="/admin/disputes"
          className="rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:border-green-700 hover:text-green-800"
        >
          {t('admin.disputes')}
        </Link>
        <Link
          to="/admin/invoices"
          className="rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:border-green-700 hover:text-green-800"
        >
          {t('invoice.adminTitle')}
        </Link>
        <Link
          to="/admin/metrics"
          className="rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:border-green-700 hover:text-green-800"
        >
          {t('metrics.title')}
        </Link>
      </nav>
      <div role="tablist" className="flex flex-wrap gap-2">
        {ORG_STATUSES.map((s) => (
          <button
            key={s}
            role="tab"
            aria-selected={s === status}
            onClick={() => {
              setStatus(s)
              setOrgs(null)
              setError(null)
            }}
            className={`rounded-full px-3 py-1 text-sm ${s === status ? 'bg-green-700 text-white shadow-sm' : 'border border-gray-300 bg-white text-gray-700 hover:border-green-700'}`}
          >
            {t(`orgStatus.${s}`)}
          </button>
        ))}
      </div>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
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
                {t(`orgType.${o.type}`)} · {digits(new Date(o.created_at).toLocaleDateString())}
              </p>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}

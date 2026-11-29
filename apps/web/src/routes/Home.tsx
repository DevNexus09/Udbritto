import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, type Me } from '../api/client'
import { useAuth } from '../auth'
import { DocUpload } from '../components/DocUpload'
import { digits } from '../i18n'
import { errorBox, primaryBtn } from '../ui'

const STATUS_STYLE = {
  pending: 'bg-amber-50 text-amber-900',
  approved: 'bg-green-50 text-green-900',
  rejected: 'bg-red-50 text-red-900',
  suspended: 'bg-red-50 text-red-900',
} as const

const secondaryLink =
  'block rounded-xl border border-green-700 py-3 text-center text-lg text-green-800'

export function Home() {
  const { t } = useTranslation()
  const { user, logout } = useAuth()
  const [me, setMe] = useState<Me | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    api.myOrg().then(setMe, (e) => setError(e instanceof ApiError ? e.code : 'unknown'))
  }, [])
  useEffect(() => {
    if (user) load()
  }, [user, load])

  if (!user) return <Navigate to="/login" replace />

  const org = me?.org
  return (
    <div className="space-y-5">
      <p className="text-xl font-semibold text-green-800">{t('home.loggedIn')}</p>
      <p className="text-gray-700">{t('home.phone', { phone: digits(user.phone) })}</p>

      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!me && !error && <p className="text-gray-500">{t('loading')}</p>}

      {me && !org && (
        <div className="space-y-3 rounded-xl border border-gray-200 p-4">
          <p>{t('org.none')}</p>
          <Link to="/onboarding" className={`${primaryBtn} block text-center`}>
            {t('org.register')}
          </Link>
        </div>
      )}

      {org && (
        <section className="space-y-3">
          <h2 className="text-lg font-semibold">{org.name_bn}</h2>
          <p className="text-sm text-gray-600">{t(`orgType.${org.type}`)}</p>
          <div className={`rounded-xl px-4 py-3 ${STATUS_STYLE[org.verification_status]}`}>
            <p className="font-semibold">{t(`orgStatus.${org.verification_status}`)}</p>
            <p className="text-sm">{t(`orgStatusHelp.${org.verification_status}`)}</p>
            {org.review_note && org.verification_status !== 'approved' && (
              <p className="mt-2 text-sm">{t('org.adminNote', { note: org.review_note })}</p>
            )}
          </div>

          {me.docs.length > 0 && (
            <ul className="list-inside list-disc text-sm text-gray-700">
              {me.docs.map((d) => (
                <li key={d.id}>{t(`docKind.${d.kind}`)}</li>
              ))}
            </ul>
          )}
          {me.role === 'manager' &&
            org.verification_status !== 'suspended' &&
            org.verification_status !== 'approved' && <DocUpload onUploaded={load} />}
        </section>
      )}

      {me && (
        <nav className="space-y-2">
          {org?.type === 'restaurant' && org.verification_status === 'approved' && (
            <Link to="/listings/mine" className={`${primaryBtn} block text-center`}>
              {t('listing.mine')}
            </Link>
          )}
          <Link to="/browse" className={secondaryLink}>
            {t('browse.title')}
          </Link>
          {org?.verification_status === 'approved' && (
            <Link to="/orders" className={secondaryLink}>
              {t('order.mine')}
            </Link>
          )}
          {org?.verification_status === 'approved' && (
            <Link to="/needs" className={secondaryLink}>
              {t('need.title')}
            </Link>
          )}
          {org?.type === 'restaurant' && org.verification_status === 'approved' && (
            <Link to="/needs/near" className={secondaryLink}>
              {t('need.near')}
            </Link>
          )}
          {org?.type === 'restaurant' && org.verification_status === 'approved' && (
            <Link to="/invoices" className={secondaryLink}>
              {t('invoice.title')}
            </Link>
          )}
          <Link to="/impact" className={secondaryLink}>
            {t('impact.title')}
          </Link>
        </nav>
      )}

      {me?.is_admin && (
        <Link to="/admin" className="block text-green-800 underline">
          {t('admin.title')}
        </Link>
      )}

      <div className="flex flex-wrap items-center gap-4">
        <button
          type="button"
          onClick={() => void logout()}
          className="rounded-xl border border-gray-300 px-4 py-3"
        >
          {t('home.logout')}
        </button>
        <Link to="/account" className="py-3 text-green-800 underline">
          {t('account.title')}
        </Link>
      </div>
    </div>
  )
}

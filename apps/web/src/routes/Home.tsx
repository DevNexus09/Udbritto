import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, type Me } from '../api/client'
import { useAuth } from '../auth'
import { DocUpload } from '../components/DocUpload'
import { Icon } from '../components/Icon'
import { UpcomingEvents } from '../components/UpcomingEvents'
import { navItems } from '../layout'
import { card, errorBox, primaryBtn } from '../ui'

const STATUS_STYLE = {
  pending: 'bg-amber-50 text-amber-900',
  approved: 'bg-green-50 text-green-900',
  rejected: 'bg-red-50 text-red-900',
  suspended: 'bg-red-50 text-red-900',
} as const

export function Home() {
  const { t } = useTranslation()
  const { user } = useAuth()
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
  const { main, admin } = navItems(me, t)
  const actions = [...main.filter((n) => n.to !== '/' && n.to !== '/notifications'), ...admin]
  return (
    <div className="space-y-6">
      <section className="rounded-2xl bg-gradient-to-br from-green-700 to-emerald-600 p-6 text-white shadow-sm lg:p-8">
        <p className="text-sm text-green-100">{t('nav.welcome')}</p>
        <p className="mt-1 text-2xl font-semibold lg:text-3xl">
          {org?.name_bn ?? t('home.loggedIn')}
        </p>
        <p className="mt-1 text-green-100">
          {org ? `${t(`orgType.${org.type}`)} · ` : ''}
          {`${user.first_name} ${user.last_name} · @${user.username}`}
        </p>
      </section>

      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!me && !error && <p className="text-gray-500">{t('loading')}</p>}

      {me && !org && (
        <div className={`${card} space-y-4`}>
          <p className="text-lg">{t('org.none')}</p>
          <Link
            to="/onboarding"
            className={`${primaryBtn} block text-center sm:inline-block sm:w-auto`}
          >
            {t('org.register')}
          </Link>
        </div>
      )}

      {org && org.verification_status !== 'approved' && (
        <section className={`${card} space-y-3`}>
          <div className={`rounded-xl px-4 py-3 ${STATUS_STYLE[org.verification_status]}`}>
            <p className="font-semibold">{t(`orgStatus.${org.verification_status}`)}</p>
            <p className="text-sm">{t(`orgStatusHelp.${org.verification_status}`)}</p>
            {org.review_note && (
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
          {me.role === 'manager' && org.verification_status !== 'suspended' && (
            <DocUpload onUploaded={load} />
          )}
        </section>
      )}

      {org?.verification_status === 'approved' && org.type !== 'restaurant' && <UpcomingEvents />}

      {me && (
        <section>
          <h2 className="mb-3 text-sm font-semibold tracking-wide text-gray-500 uppercase">
            {t('nav.quick')}
          </h2>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 lg:gap-4">
            {actions.map((n) => (
              <Link
                key={n.to}
                to={n.to}
                className="group flex flex-col gap-3 rounded-2xl bg-white p-4 shadow-sm ring-1 ring-gray-200 transition hover:-translate-y-0.5 hover:shadow-md hover:ring-green-600 lg:p-5"
              >
                <span className="grid size-11 place-items-center rounded-xl bg-green-50 text-green-700 group-hover:bg-green-700 group-hover:text-white">
                  <Icon name={n.icon} className="size-6" />
                </span>
                <span className="font-semibold text-gray-900">{n.label}</span>
              </Link>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}

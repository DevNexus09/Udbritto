import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Landing } from './Landing'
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

  if (!user) return <Landing />

  const org = me?.org
  const { main, admin } = navItems(me, t)
  const actions = [...main.filter((n) => n.to !== '/' && n.to !== '/notifications'), ...admin]
  return (
    <div className="space-y-6">
      <section className="forest relative overflow-hidden rounded-[2rem] p-6 text-white shadow-lift sm:p-8 lg:p-10">
        <p className="text-green-200/80">{t('nav.welcome')}</p>
        <p className="mt-1 font-display text-3xl font-semibold lg:text-4xl">
          {org?.name_bn ?? t('home.loggedIn')}
        </p>
        <p className="glass-dark mt-5 inline-flex max-w-full flex-wrap items-center gap-x-2 rounded-full border px-4 py-1.5 text-sm text-green-50/90">
          {org && <span className="font-semibold text-green-300">{t(`orgType.${org.type}`)}</span>}
          <span className="truncate">{`${user.first_name} ${user.last_name} · @${user.username}`}</span>
        </p>
        <div aria-hidden className="absolute -top-20 -right-16 size-72 rounded-full bg-green-400/20 blur-3xl" />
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
          <h2 className="mb-3 font-display text-lg font-semibold text-gray-800">
            {t('nav.quick')}
          </h2>
          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
            {actions.map((n) => (
              <Link
                key={n.to}
                to={n.to}
                className="group flex items-center gap-3 rounded-full bg-white py-2 pr-5 pl-2 shadow-soft ring-1 ring-gray-200/70 transition hover:bg-green-900 hover:ring-green-900"
              >
                <span className="grid size-11 shrink-0 place-items-center rounded-full bg-green-100 text-green-800 transition-colors group-hover:bg-green-400 group-hover:text-green-950">
                  <Icon name={n.icon} className="size-5" />
                </span>
                <span className="flex-1 truncate font-semibold text-gray-900 group-hover:text-white">{n.label}</span>
                <Icon name="arrow" className="size-4 text-gray-400 transition group-hover:translate-x-0.5 group-hover:text-green-300" />
              </Link>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}

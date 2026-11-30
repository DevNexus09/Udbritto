import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api } from '../api/client'
import { useAuth } from '../auth'
import { digits } from '../i18n'
import { usePaged } from '../paged'
import { errorBox, outlineBtn } from '../ui'
import { NeedCard } from './Needs'

// Restaurants: open needs from verified orgs nearby, nearest first.
export function NeedsNear() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { items: needs, error, reload, more, hasMore } = usePaged(api.needsNear)

  useEffect(() => {
    if (user) void reload()
  }, [user, reload])

  if (!user) return <Navigate to="/login" replace />
  return (
    <div className="space-y-4">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('need.near')}</h2>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!needs && !error && <p className="text-gray-500">{t('loading')}</p>}
      {needs?.length === 0 && <p className="text-gray-600">{t('need.noneNear')}</p>}
      <div className="grid items-start gap-3 lg:grid-cols-2">
        {needs?.map((n) => (
          <NeedCard key={n.id} need={n}>
            <p className="text-sm text-gray-600">
              {n.org_name_bn}
              {n.zone && ` · ${n.zone}`} · {t('browse.km', { km: digits(String(n.distance_km)) })}
            </p>
            <Link
              to="/listings/new"
              state={{ offerFor: n }}
              className="inline-block font-semibold text-green-800 underline"
            >
              {t('need.offer')}
            </Link>
          </NeedCard>
        ))}
      </div>
      {hasMore && (
        <button type="button" onClick={() => void more()} className={outlineBtn}>
          {t('showMore')}
        </button>
      )}
    </div>
  )
}

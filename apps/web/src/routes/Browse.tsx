import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, type BrowseListing } from '../api/client'
import { useAuth } from '../auth'
import { ListingCard } from '../components/ListingCard'
import { errorBox } from '../ui'

// shortcut: plain list. Phase 4 adds the map, filters and transport estimates.
export function Browse() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [listings, setListings] = useState<BrowseListing[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (user)
      api.browse().then(setListings, (e) => setError(e instanceof ApiError ? e.code : 'unknown'))
  }, [user])

  if (!user) return <Navigate to="/login" replace />
  return (
    <div className="space-y-4">
      <Link to="/" className="text-green-800">
        {t('nav.back')}
      </Link>
      <h2 className="text-xl font-semibold">{t('browse.title')}</h2>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!listings && !error && <p className="text-gray-500">{t('loading')}</p>}
      {listings?.length === 0 && <p className="text-gray-600">{t('browse.empty')}</p>}
      {listings?.map((l) => (
        <ListingCard key={l.id} listing={l}>
          <p className="text-sm text-gray-600">
            {l.org_name_bn}
            {l.zone && ` · ${l.zone}`}
          </p>
        </ListingCard>
      ))}
    </div>
  )
}

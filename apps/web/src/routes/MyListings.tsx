import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, type Listing } from '../api/client'
import { useAuth } from '../auth'
import { ListingCard } from '../components/ListingCard'
import { errorBox, primaryBtn } from '../ui'

const GROUPS = ['active', 'fully_claimed', 'expired', 'withdrawn'] as const

export function MyListings() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [listings, setListings] = useState<Listing[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    api.myListings().then(setListings, (e) => setError(e instanceof ApiError ? e.code : 'unknown'))
  }, [])
  useEffect(() => {
    if (user) load()
  }, [user, load])

  if (!user) return <Navigate to="/login" replace />

  async function withdraw(id: string) {
    if (!confirm(t('listing.withdrawConfirm'))) return
    try {
      await api.withdrawListing(id).catch(async (e: unknown) => {
        // Accepted orders are cancelled only on a second, explicit yes.
        if (!(e instanceof ApiError && e.code === 'listing_has_active_orders')) throw e
        if (confirm(t('listing.withdrawForceConfirm'))) await api.withdrawListing(id, true)
      })
      load()
    } catch (e) {
      setError(e instanceof ApiError ? e.code : 'unknown')
    }
  }

  return (
    <div className="space-y-5">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <Link to="/listings/new" className={`${primaryBtn} block text-center`}>
        {t('listing.newTitle')}
      </Link>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!listings && !error && <p className="text-gray-500">{t('loading')}</p>}
      {listings?.length === 0 && <p className="text-gray-600">{t('listing.noneMine')}</p>}
      {GROUPS.map((g) => {
        const ls = listings?.filter((l) => l.state === g) ?? []
        if (ls.length === 0) return null
        return (
          <section key={g} className="space-y-3">
            <h2 className="text-sm font-semibold tracking-wide text-gray-500 uppercase">
              {t(`listingState.${g}`)}
            </h2>
            <div className="grid items-start gap-3 lg:grid-cols-2">
              {ls.map((l) => (
                <ListingCard key={l.id} listing={l}>
                  {g === 'active' && (
                    <div className="flex gap-2">
                      <Link
                        to={`/listings/${l.id}/edit`}
                        className="flex-1 rounded-lg border border-gray-300 py-2 text-center font-medium hover:border-green-700 hover:text-green-800"
                      >
                        {t('listing.edit')}
                      </Link>
                      <button
                        type="button"
                        onClick={() => void withdraw(l.id)}
                        className="flex-1 rounded-lg border border-red-300 py-2 font-medium text-red-800 hover:bg-red-50"
                      >
                        {t('listing.withdraw')}
                      </button>
                    </div>
                  )}
                </ListingCard>
              ))}
            </div>
          </section>
        )
      })}
    </div>
  )
}

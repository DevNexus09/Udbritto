import { lazy, Suspense, useEffect, useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useNavigate } from 'react-router'
import {
  ALLERGENS,
  api,
  ApiError,
  KINDS,
  MODES,
  qtyInput,
  type Allergen,
  type BrowseListing,
  type Kind,
  type Me,
  type Mode,
} from '../api/client'
import { useAuth } from '../auth'
import { ListingCard } from '../components/ListingCard'
import { TrustBadge } from '../components/TrustBadge'
import { UpcomingEvents } from '../components/UpcomingEvents'
import { digits } from '../i18n'
import { usePaged } from '../paged'
import { errorBox, input, outlineBtn } from '../ui'

// MapLibre is ~250 KB gzipped: load it only when the map tab opens, so the list is fast on 3G.
const BrowseMap = lazy(() => import('../components/BrowseMap'))

const field = 'w-full rounded-xl border border-gray-300 px-3 py-2'

type Price = 'any' | 'donation' | 'sale'

// Quantity box + request button. The API re-checks eligibility and claims atomically.
function RequestForm({ listing: l }: { listing: BrowseListing }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [qty, setQty] = useState(String(l.qty_remaining))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const o = await api.createOrder(l.id, Number(qty))
      void navigate(`/orders/${o.id}`)
    } catch (err) {
      setError(err instanceof ApiError ? err.code : 'unknown')
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="space-y-2">
      <div className="flex gap-2">
        <label className="flex-1">
          <span className="sr-only">{t('listing.quantity')}</span>
          <input
            className={input}
            type="number"
            {...qtyInput(l.unit)}
            max={l.qty_remaining}
            required
            value={qty}
            onChange={(e) => setQty(e.target.value)}
          />
        </label>
        <button
          type="submit"
          disabled={busy}
          className="rounded-full bg-green-700 px-4 font-semibold text-white transition hover:bg-green-800 disabled:opacity-60"
        >
          {t('order.request')}
        </button>
      </div>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
    </form>
  )
}

export function Browse() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { items: listings, error, reload, more, hasMore } = usePaged(api.browse)
  const [view, setView] = useState<'list' | 'map'>('list')
  const [selected, setSelected] = useState<string | null>(null)

  const [kind, setKind] = useState<Kind | ''>('')
  const [price, setPrice] = useState<Price>('any')
  const [maxPrice, setMaxPrice] = useState('')
  const [mode, setMode] = useState<Mode>('rickshaw')
  const [maxMinutes, setMaxMinutes] = useState('')
  const [exclude, setExclude] = useState<Allergen[]>([])

  const [me, setMe] = useState<Me | null>(null)

  useEffect(() => {
    if (!user) return
    void reload()
    api.myOrg().then(setMe, () => undefined) // only decides whether to show request buttons
  }, [user, reload])
  const myOrg = me?.org?.verification_status === 'approved' ? me.org : null

  const shown = useMemo(
    () =>
      (listings ?? []).filter((l) => {
        const est = l.transport.find((e) => e.mode === mode)
        return (
          (!kind || l.kind === kind) &&
          (price !== 'donation' || l.price_per_unit === 0) &&
          (price !== 'sale' || l.price_per_unit > 0) &&
          (!maxPrice || l.price_per_unit <= Number(maxPrice)) &&
          (!maxMinutes || !est || est.minutes <= Number(maxMinutes)) &&
          !l.allergens.some((a) => exclude.includes(a))
        )
      }),
    [listings, kind, price, maxPrice, mode, maxMinutes, exclude],
  )

  if (!user) return <Navigate to="/login" replace />

  const card = (l: BrowseListing) => (
    <ListingCard key={l.id} listing={l}>
      <p className="text-sm text-gray-600">
        {l.org_name_bn}
        {l.zone && ` · ${l.zone}`}
        {l.distance_km !== null && ` · ${t('browse.km', { km: digits(String(l.distance_km)) })}`}{' '}
        <TrustBadge score={l.org_trust_score} count={l.org_ratings_count} />
      </p>
      {l.transport.length > 0 && (
        <ul className="flex flex-wrap gap-x-3 gap-y-1 text-sm" aria-label={t('browse.transport')}>
          {l.transport.map((e) => (
            <li
              key={e.mode}
              className={e.mode === mode ? 'font-semibold text-green-800' : 'text-gray-600'}
            >
              {t(`mode.${e.mode}`)} {digits(`৳${e.cost}`)} ·{' '}
              {t('browse.minutes', { n: digits(String(e.minutes)) })}
            </li>
          ))}
        </ul>
      )}
      {myOrg && myOrg.id !== l.org_id && <RequestForm listing={l} />}
    </ListingCard>
  )

  const tab = (v: 'list' | 'map') =>
    `flex-1 rounded-xl py-2 ${view === v ? 'bg-green-700 text-white' : 'text-green-800'}`

  return (
    <div className="space-y-4">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <h2 className="font-display text-3xl font-semibold text-green-900">{t('browse.title')}</h2>
      {myOrg && myOrg.type !== 'restaurant' && <UpcomingEvents />}

      <details className="rounded-xl border border-gray-200 p-3">
        <summary className="cursor-pointer font-semibold">{t('browse.filters')}</summary>
        <div className="mt-3 grid grid-cols-2 gap-3 text-sm">
          <label className="space-y-1">
            <span>{t('listing.kind')}</span>
            <select
              className={field}
              value={kind}
              onChange={(e) => setKind(e.target.value as Kind | '')}
            >
              <option value="">{t('browse.any')}</option>
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`kind.${k}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span>{t('browse.price')}</span>
            <select
              className={field}
              value={price}
              onChange={(e) => setPrice(e.target.value as Price)}
            >
              <option value="any">{t('browse.any')}</option>
              <option value="donation">{t('listing.free')}</option>
              <option value="sale">{t('browse.sale')}</option>
            </select>
          </label>
          <label className="space-y-1">
            <span>{t('browse.maxPrice')}</span>
            <input
              className={field}
              type="number"
              inputMode="numeric"
              min="0"
              value={maxPrice}
              onChange={(e) => setMaxPrice(e.target.value)}
            />
          </label>
          <label className="space-y-1">
            <span>{t('browse.mode')}</span>
            <select
              className={field}
              value={mode}
              onChange={(e) => setMode(e.target.value as Mode)}
            >
              {MODES.map((m) => (
                <option key={m} value={m}>
                  {t(`mode.${m}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="col-span-2 space-y-1">
            <span>{t('browse.maxMinutes')}</span>
            <input
              className={field}
              type="number"
              inputMode="numeric"
              min="1"
              value={maxMinutes}
              onChange={(e) => setMaxMinutes(e.target.value)}
            />
          </label>
          <fieldset className="col-span-2">
            <legend className="mb-1">{t('browse.excludeAllergens')}</legend>
            <div className="flex flex-wrap gap-2">
              {ALLERGENS.map((a) => (
                <label key={a} className="flex items-center gap-1 rounded-xl border px-2 py-1">
                  <input
                    type="checkbox"
                    checked={exclude.includes(a)}
                    onChange={(e) =>
                      setExclude((x) => (e.target.checked ? [...x, a] : x.filter((y) => y !== a)))
                    }
                  />
                  {t(`allergen.${a}`)}
                </label>
              ))}
            </div>
          </fieldset>
        </div>
      </details>

      <div className="flex gap-2 rounded-xl border border-green-700 p-1" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={view === 'list'}
          className={tab('list')}
          onClick={() => setView('list')}
        >
          {t('browse.list')}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={view === 'map'}
          className={tab('map')}
          onClick={() => setView('map')}
        >
          {t('browse.map')}
        </button>
      </div>

      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!listings && !error && <p className="text-gray-500">{t('loading')}</p>}
      {listings && shown.length === 0 && <p className="text-gray-600">{t('browse.empty')}</p>}

      {view === 'list' && (
        <div className="grid items-start gap-3 lg:grid-cols-2">{shown.map(card)}</div>
      )}
      {hasMore && (
        <button type="button" onClick={() => void more()} className={outlineBtn}>
          {t('showMore')}
        </button>
      )}
      {view === 'map' && listings && (
        <>
          <Suspense fallback={<p className="text-gray-500">{t('loading')}</p>}>
            <BrowseMap listings={shown} onSelect={setSelected} />
          </Suspense>
          <p className="text-xs text-gray-500">{t('browse.blurNote')}</p>
          {/* One pin per restaurant: show everything it offers. */}
          <div className="grid items-start gap-3 lg:grid-cols-2">
            {shown
              .filter((l) => l.org_id === shown.find((x) => x.id === selected)?.org_id)
              .map(card)}
          </div>
        </>
      )}
    </div>
  )
}

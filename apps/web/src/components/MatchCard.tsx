import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { api, ApiError, type Match } from '../api/client'
import { digits, fmtTime } from '../i18n'
import { errorBox } from '../ui'

/** One suggested match: a single offer or a two-restaurant split pickup, requested in one tap.
 * `needId` links the orders to that need, so they count towards it. */
/** `of`: the need's quantity, for the "covers N of your M" headcount on portion needs. */
export function MatchCard({
  match: m,
  unit,
  needId,
  of,
}: {
  match: Match
  unit: string
  needId?: string
  of?: number
}) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const taka = (n: number) => digits(`৳${n}`)

  async function request() {
    setBusy(true)
    setError(null)
    try {
      const orders = await api.createGroupOrder(
        m.parts.map((p) => ({ listing_id: p.listing_id, qty: p.qty, need_id: needId })),
      )
      navigate(orders.length === 1 ? `/orders/${orders[0].id}` : '/orders')
    } catch (e) {
      setError(e instanceof ApiError ? e.code : 'unknown')
      setBusy(false)
    }
  }

  return (
    <article className="space-y-2 rounded-xl border border-green-200 bg-green-50/40 p-3">
      {m.kind === 'pair' && <p className="text-sm font-semibold text-green-900">{t('match.split')}</p>}
      {m.kind === 'partial' && (
        <p className="text-sm font-semibold text-amber-800">
          {t('match.partial', { pct: digits(String(m.coverage_pct)) })}
        </p>
      )}
      {unit === 'portion' && of != null && (
        <p className="text-sm text-green-900">
          {t('match.covers', { n: digits(String(m.total_qty)), of: digits(String(of)) })}
        </p>
      )}
      {m.parts.map((p) => (
        <div key={p.listing_id} className="text-sm">
          <p className="font-semibold">
            {p.title_bn} · {p.org_name_bn}
          </p>
          <p className="text-gray-700">
            {digits(String(p.qty))} {t(`unit.${unit}`)} ×{' '}
            {p.unit_price === 0 ? t('need.donationOnly') : taka(p.unit_price)} ·{' '}
            {fmtTime(p.deadline)}
          </p>
        </div>
      ))}
      <p className="text-sm text-gray-700">
        {t('match.food', { amount: taka(m.food_cost) })} ·{' '}
        {t('match.transport', {
          mode: t(`mode.${m.transport_mode}`),
          amount: taka(m.transport_cost),
        })}
      </p>
      <p className="font-semibold">
        {t('match.total', {
          amount: taka(m.total_cost),
          minutes: digits(String(m.minutes)),
        })}
      </p>
      <p className="text-xs text-gray-500">{t('match.estimate')}</p>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      <button
        type="button"
        onClick={() => void request()}
        disabled={busy}
        className="w-full rounded-full bg-green-700 py-2 font-semibold text-white transition hover:bg-green-800 disabled:opacity-60"
      >
        {t('match.request')}
      </button>
    </article>
  )
}

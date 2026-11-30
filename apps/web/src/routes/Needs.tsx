import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useLocation } from 'react-router'
import {
  api,
  ApiError,
  KINDS,
  MODES,
  UNITS,
  type Kind,
  type Match,
  type Mode,
  type Need,
  type NeedDraft,
  type Unit,
} from '../api/client'
import { useAuth } from '../auth'
import { MatchCard } from '../components/MatchCard'
import { digits, fmtTime, fromLocal, toLocal } from '../i18n'
import { errorBox, input, primaryBtn } from '../ui'

export function NeedCard({ need: n, children }: { need: Need; children?: ReactNode }) {
  const { t } = useTranslation()
  return (
    <article className="space-y-1 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <h3 className="font-semibold">{n.what}</h3>
      <p className="text-sm text-gray-700">
        {t(`kind.${n.category}`)} · {digits(String(n.quantity))} {t(`unit.${n.unit}`)} ·{' '}
        {n.max_budget_total === 0
          ? t('need.donationOnly')
          : t('need.budget', { amount: digits(`৳${n.max_budget_total}`) })}
      </p>
      <p className="text-sm text-gray-600">
        {fmtTime(n.window_start)} – {fmtTime(n.window_end)}
      </p>
      <p className="text-sm text-gray-600">
        {n.transport_modes.map((m) => t(`mode.${m}`)).join(', ')}
      </p>
      {children}
    </article>
  )
}

function NeedMatches({ need }: { need: Need }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [matches, setMatches] = useState<Match[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  function toggle() {
    setOpen((o) => !o)
    if (!matches)
      api
        .needMatches(need.id)
        .then(setMatches, (e) => setError(e instanceof ApiError ? e.code : 'unknown'))
  }
  return (
    <div className="space-y-2">
      <button type="button" onClick={toggle} className="font-semibold text-green-800 underline">
        {t(open ? 'match.hide' : 'match.show')}
      </button>
      {open && error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {open && !matches && !error && <p className="text-gray-500">{t('loading')}</p>}
      {open && matches?.length === 0 && <p className="text-gray-600">{t('match.none')}</p>}
      {open &&
        matches?.map((m) => (
          <MatchCard key={m.parts.map((p) => p.listing_id).join()} match={m} unit={need.unit} />
        ))}
    </div>
  )
}

export function Needs() {
  const { t } = useTranslation()
  const { user } = useAuth()
  // The assistant can hand over a draft; the user still reviews it and taps "post".
  const draft = (useLocation().state as { needDraft?: NeedDraft } | null)?.needDraft
  const [needs, setNeeds] = useState<Need[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const [category, setCategory] = useState<Kind>(draft?.category ?? 'cooked_meal')
  const [what, setWhat] = useState(draft?.what ?? '')
  const [quantity, setQuantity] = useState(draft ? String(draft.quantity) : '')
  const [unit, setUnit] = useState<Unit>(draft?.unit ?? 'portion')
  const [budget, setBudget] = useState(String(draft?.max_budget_total ?? 0))
  const [start, setStart] = useState(() => toLocal(new Date().toISOString()))
  const [end, setEnd] = useState(draft ? toLocal(draft.window_end) : '')
  const [modes, setModes] = useState<Mode[]>(['rickshaw'])

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.code : 'unknown')
  const load = useCallback(() => {
    api.myNeeds().then(setNeeds, fail)
  }, [])
  useEffect(() => {
    if (user) load()
  }, [user, load])

  if (!user) return <Navigate to="/login" replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.createNeed({
        category,
        what,
        quantity: Number(quantity),
        unit,
        max_budget_total: Number(budget),
        window_start: fromLocal(start)!,
        window_end: fromLocal(end)!,
        transport_modes: modes,
      })
      setWhat('')
      setQuantity('')
      load()
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  async function close(id: string) {
    await api.closeNeed(id).then(load, fail)
  }

  const label = 'block space-y-2'
  return (
    <div className="space-y-5">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('need.title')}</h2>

      <form onSubmit={submit} className="space-y-4">
        <fieldset className="flex gap-2">
          <legend className="mb-2">{t('listing.kind')}</legend>
          {KINDS.map((k) => (
            <label key={k} className="flex flex-1 items-center gap-2 rounded-xl border px-3 py-3">
              <input type="radio" checked={category === k} onChange={() => setCategory(k)} />
              {t(`kind.${k}`)}
            </label>
          ))}
        </fieldset>
        <label className={label}>
          <span>{t('need.what')}</span>
          <input
            className={input}
            required
            minLength={2}
            value={what}
            onChange={(e) => setWhat(e.target.value)}
          />
        </label>
        <div className="flex gap-2">
          <label className={`${label} flex-1`}>
            <span>{t('listing.quantity')}</span>
            <input
              className={input}
              type="number"
              inputMode="decimal"
              min="0.1"
              step="any"
              required
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
            />
          </label>
          <label className={`${label} flex-1`}>
            <span>{t('listing.unit')}</span>
            <select
              className={input}
              value={unit}
              onChange={(e) => setUnit(e.target.value as Unit)}
            >
              {UNITS.map((u) => (
                <option key={u} value={u}>
                  {t(`unit.${u}`)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label className={label}>
          <span>{t('need.maxBudget')}</span>
          <input
            className={input}
            type="number"
            inputMode="numeric"
            min="0"
            required
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
          />
        </label>
        <label className={label}>
          <span>{t('need.windowStart')}</span>
          <input
            className={input}
            type="datetime-local"
            required
            value={start}
            onChange={(e) => setStart(e.target.value)}
          />
        </label>
        <label className={label}>
          <span>{t('need.windowEnd')}</span>
          <input
            className={input}
            type="datetime-local"
            required
            min={start}
            value={end}
            onChange={(e) => setEnd(e.target.value)}
          />
        </label>
        <fieldset>
          <legend className="mb-2">{t('need.modes')}</legend>
          <div className="flex flex-wrap gap-2">
            {MODES.map((m) => (
              <label key={m} className="flex items-center gap-2 rounded-xl border px-3 py-2">
                <input
                  type="checkbox"
                  checked={modes.includes(m)}
                  onChange={(e) =>
                    setModes((x) => (e.target.checked ? [...x, m] : x.filter((y) => y !== m)))
                  }
                />
                {t(`mode.${m}`)}
              </label>
            ))}
          </div>
        </fieldset>
        {error && (
          <p role="alert" className={errorBox}>
            {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
          </p>
        )}
        <button type="submit" className={primaryBtn} disabled={busy || modes.length === 0}>
          {t('need.post')}
        </button>
      </form>

      <h3 className="text-lg font-semibold">{t('need.mine')}</h3>
      {!needs && <p className="text-gray-500">{t('loading')}</p>}
      {needs?.length === 0 && <p className="text-gray-600">{t('need.noneMine')}</p>}
      <div className="grid items-start gap-3 lg:grid-cols-2">
        {needs?.map((n) => (
          <NeedCard key={n.id} need={n}>
            <p className="text-sm">{t(`needState.${n.state}`)}</p>
            {n.state === 'open' && <NeedMatches need={n} />}
            {n.state === 'open' && (
              <button
                type="button"
                onClick={() => void close(n.id)}
                className="text-red-800 underline"
              >
                {t('need.close')}
              </button>
            )}
          </NeedCard>
        ))}
      </div>
    </div>
  )
}

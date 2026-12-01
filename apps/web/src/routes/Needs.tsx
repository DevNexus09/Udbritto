import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useLocation } from 'react-router'
import {
  api,
  ApiError,
  KINDS,
  MODES,
  qtyInput,
  UNITS,
  type Kind,
  type Match,
  type Mode,
  type Need,
  type NeedDraft,
  type Unit,
} from '../api/client'
import { useAuth } from '../auth'
import { FieldErr, useFieldErrors } from '../components/FormBits'
import { MatchCard } from '../components/MatchCard'
import { digits, fmtTime, fromLocal, toLocal } from '../i18n'
import { usePaged } from '../paged'
import { errorBox, input, outlineBtn, primaryBtn } from '../ui'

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
        {n.repeat_daily && (
          <span className="ml-2 inline-block rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-900">
            ↻ {t('need.daily')}
          </span>
        )}
      </p>
      <p className="text-sm text-gray-600">
        {n.transport_modes.map((m) => t(`mode.${m}`)).join(', ')}
      </p>
      {n.qty_covered > 0 && (
        <label className="block text-sm text-gray-700">
          {t('need.covered', {
            covered: digits(String(n.qty_covered)),
            total: digits(String(n.quantity)),
            unit: t(`unit.${n.unit}`),
          })}
          <progress className="block w-full accent-green-700" max={n.quantity} value={n.qty_covered} />
        </label>
      )}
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
          <MatchCard
            key={m.parts.map((p) => p.listing_id).join()}
            match={m}
            unit={need.unit}
            needId={need.id}
            of={need.quantity}
          />
        ))}
    </div>
  )
}

export function Needs() {
  const { t } = useTranslation()
  const { user } = useAuth()
  // The assistant can hand over a draft; the user still reviews it and taps "post".
  const draft = (useLocation().state as { needDraft?: NeedDraft } | null)?.needDraft
  const { items: needs, error: loadError, reload, more, hasMore } = usePaged(api.myNeeds)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const fe = useFieldErrors()
  const [editing, setEditing] = useState<string | null>(null) // need id the form is editing

  const [category, setCategory] = useState<Kind>(draft?.category ?? 'cooked_meal')
  const [what, setWhat] = useState(draft?.what ?? '')
  const [quantity, setQuantity] = useState(draft ? String(draft.quantity) : '')
  const [unit, setUnit] = useState<Unit>(draft?.unit ?? 'portion')
  const [budget, setBudget] = useState(String(draft?.max_budget_total ?? 0))
  const [start, setStart] = useState(() => toLocal(new Date().toISOString()))
  const [end, setEnd] = useState(draft ? toLocal(draft.window_end) : '')
  const [modes, setModes] = useState<Mode[]>(['rickshaw'])
  const [repeat, setRepeat] = useState(false)

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.code : 'unknown')
  const load = useCallback(() => void reload(), [reload])
  useEffect(() => {
    if (user) load()
  }, [user, load])

  if (!user) return <Navigate to="/login" replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    fe.clear()
    const body = {
      what,
      quantity: Number(quantity),
      max_budget_total: Number(budget),
      window_start: fromLocal(start)!,
      window_end: fromLocal(end)!,
      transport_modes: modes,
      repeat_daily: repeat,
    }
    try {
      if (editing) await api.editNeed(editing, body)
      else await api.createNeed({ ...body, category, unit })
      setEditing(null)
      setWhat('')
      setQuantity('')
      load()
    } catch (err) {
      fail(err)
      fe.take(err)
    } finally {
      setBusy(false)
    }
  }

  async function close(id: string) {
    await api.closeNeed(id).then(load, fail)
  }

  async function reopen(id: string) {
    await api.reopenNeed(id).then(load, fail)
  }

  // Load a need into the form above; kind and unit stay (orders already count in that unit).
  function edit(n: Need) {
    setEditing(n.id)
    setCategory(n.category)
    setWhat(n.what)
    setQuantity(String(n.quantity))
    setUnit(n.unit)
    setBudget(String(n.max_budget_total))
    setStart(toLocal(n.window_start))
    setEnd(toLocal(n.window_end))
    setModes(n.transport_modes)
    setRepeat(n.repeat_daily)
    window.scrollTo({ top: 0, behavior: 'smooth' })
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

      <form ref={fe.ref} onSubmit={submit} className="space-y-4">
        <fieldset className="flex gap-2">
          <legend className="mb-2">{t('listing.kind')}</legend>
          {KINDS.map((k) => (
            <label key={k} className="flex flex-1 items-center gap-2 rounded-xl border px-3 py-3">
              <input
                type="radio"
                checked={category === k}
                disabled={editing !== null}
                onChange={() => setCategory(k)}
              />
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
{...fe.bind('what')}
            value={what}
            onChange={(e) => setWhat(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="what" />
        </label>
        <div className="flex gap-2">
          <label className={`${label} flex-1`}>
            <span>{t('listing.quantity')}</span>
            <input
              className={input}
              type="number"
              {...qtyInput(unit)}
              required
{...fe.bind('quantity')}
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
            />
            <FieldErr fields={fe.fields} name="quantity" />
          </label>
          <label className={`${label} flex-1`}>
            <span>{t('listing.unit')}</span>
            <select
              className={input}
              value={unit}
              disabled={editing !== null}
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
{...fe.bind('max_budget_total')}
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="max_budget_total" />
        </label>
        <label className={label}>
          <span>{t('need.windowStart')}</span>
          <input
            className={input}
            type="datetime-local"
            required
{...fe.bind('window_start')}
            value={start}
            onChange={(e) => setStart(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="window_start" />
        </label>
        <label className={label}>
          <span>{t('need.windowEnd')}</span>
          <input
            className={input}
            type="datetime-local"
            required
            min={start}
{...fe.bind('window_end')}
            value={end}
            onChange={(e) => setEnd(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="window_end" />
        </label>
        <label className="flex items-start gap-2">
          <input
            type="checkbox"
            className="mt-1"
            checked={repeat}
            onChange={(e) => setRepeat(e.target.checked)}
          />
          <span>
            {t('need.repeat')}
            <span className="block text-sm text-gray-600">{t('need.repeatHint')}</span>
          </span>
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
          {t(editing ? 'need.save' : 'need.post')}
        </button>
        {editing && (
          <button type="button" className={outlineBtn} onClick={() => setEditing(null)}>
            {t('need.cancelEdit')}
          </button>
        )}
      </form>

      <h3 className="text-lg font-semibold">{t('need.mine')}</h3>
      {loadError && (
        <p role="alert" className={errorBox}>
          {t(`errors.${loadError}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!needs && !loadError && <p className="text-gray-500">{t('loading')}</p>}
      {needs?.length === 0 && <p className="text-gray-600">{t('need.noneMine')}</p>}
      <div className="grid items-start gap-3 lg:grid-cols-2">
        {needs?.map((n) => (
          <NeedCard key={n.id} need={n}>
            <p className="text-sm">{t(`needState.${n.state}`)}</p>
            {n.state === 'open' && <NeedMatches need={n} />}
            {n.state === 'open' && (
              <div className="flex gap-4">
                <button type="button" onClick={() => edit(n)} className="text-green-800 underline">
                  {t('need.edit')}
                </button>
                <button
                  type="button"
                  onClick={() => void close(n.id)}
                  className="text-red-800 underline"
                >
                  {t('need.close')}
                </button>
              </div>
            )}
            {n.state === 'closed' && new Date(n.window_end) > new Date() && (
              <button
                type="button"
                onClick={() => void reopen(n.id)}
                className="text-green-800 underline"
              >
                {t('need.reopen')}
              </button>
            )}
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

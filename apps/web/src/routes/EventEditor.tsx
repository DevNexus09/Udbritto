import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useNavigate } from 'react-router'
import { api, ApiError, EVENT_OCCASIONS, type Occasion } from '../api/client'
import { useAuth } from '../auth'
import { fromLocal, toLocal } from '../i18n'
import { errorBox, input, OCCASION_ICON, primaryBtn } from '../ui'

/** 18:00 in Dhaka on the day the input shows (tomorrow if empty), as a datetime-local value. */
function iftarTime(local: string): string {
  const day =
    local.slice(0, 10) || toLocal(new Date(Date.now() + 86_400_000).toISOString()).slice(0, 10)
  return toLocal(`${day}T18:00:00+06:00`)
}

/** A restaurant tells nearby recipients about a large offer ahead of time. */
export function EventEditor() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const navigate = useNavigate()
  const [occasion, setOccasion] = useState<Occasion>('wedding')
  const [title, setTitle] = useState('')
  const [when, setWhen] = useState('')
  const [portions, setPortions] = useState('')
  const [notes, setNotes] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (!user) return <Navigate to="/login" replace />

  function pick(o: Occasion) {
    setOccasion(o)
    if (o === 'iftar') setWhen(iftarTime(when)) // the user can still change it
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.announceEvent({
        occasion,
        title_bn: title.trim(),
        expected_at: fromLocal(when)!,
        approx_portions: Number(portions),
        notes: notes.trim() || null,
      })
      navigate('/listings/mine', { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.code : 'unknown')
      setBusy(false)
    }
  }

  const label = 'block space-y-2'
  return (
    <div className="space-y-5">
      <Link
        to="/listings/mine"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('event.newTitle')}</h2>
      <p className="text-gray-600">{t('event.intro')}</p>
      <form onSubmit={submit} className="space-y-4">
        <fieldset>
          <legend className="mb-2">{t('event.occasion')}</legend>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {EVENT_OCCASIONS.map((o) => (
              <label key={o} className="flex items-center gap-2 rounded-xl border px-3 py-3">
                <input
                  type="radio"
                  name="occasion"
                  checked={occasion === o}
                  onChange={() => pick(o)}
                />
                <span aria-hidden>{OCCASION_ICON[o]}</span>
                {t(`occasion.${o}`)}
              </label>
            ))}
          </div>
        </fieldset>
        <label className={label}>
          <span>{t('event.title')}</span>
          <input
            className={input}
            required
            minLength={2}
            maxLength={200}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        <label className={label}>
          <span>{t('event.when')}</span>
          <input
            className={input}
            type="datetime-local"
            required
            value={when}
            onChange={(e) => setWhen(e.target.value)}
          />
          <span className="block text-sm text-gray-600">{t('event.whenHint')}</span>
        </label>
        <label className={label}>
          <span>{t('event.portions')}</span>
          <input
            className={input}
            type="number"
            inputMode="numeric"
            required
            min={1}
            max={5000}
            value={portions}
            onChange={(e) => setPortions(e.target.value)}
          />
        </label>
        <label className={label}>
          <span>{t('event.notes')}</span>
          <textarea
            className={input}
            rows={2}
            maxLength={1000}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </label>
        {error && (
          <p role="alert" className={errorBox}>
            {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
          </p>
        )}
        <button type="submit" className={primaryBtn} disabled={busy}>
          {t('event.announce')}
        </button>
      </form>
    </div>
  )
}

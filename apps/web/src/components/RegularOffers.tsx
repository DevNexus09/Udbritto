import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { api, ApiError, type ListingTemplate } from '../api/client'
import { digits } from '../i18n'
import { errorBox, input } from '../ui'

// Bangladesh week order (Sat first); bits match the API: Mon=1 … Sun=64.
const DAYS = [
  ['sat', 32],
  ['sun', 64],
  ['mon', 1],
  ['tue', 2],
  ['wed', 4],
  ['thu', 8],
  ['fri', 16],
] as const

const errCode = (e: unknown) => (e instanceof ApiError ? e.code : 'unknown')

function ErrorLine({ code }: { code: string | null }) {
  const { t } = useTranslation()
  if (!code) return null
  return (
    <p role="alert" className={errorBox}>
      {t(`errors.${code}`, { defaultValue: t('errors.unknown') })}
    </p>
  )
}

/** "Repeat this": pick weekdays and a reminder time for one listing. */
export function RepeatForm({
  listingId,
  onDone,
}: {
  listingId: string
  onDone: (saved: boolean) => void
}) {
  const { t } = useTranslation()
  const [weekdays, setWeekdays] = useState(0)
  const [time, setTime] = useState('09:00')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await api.createTemplate(listingId, weekdays, time)
      onDone(true)
    } catch (e) {
      setError(errCode(e))
      setBusy(false)
    }
  }

  return (
    <fieldset className="space-y-3 rounded-lg bg-green-50 p-3">
      <legend className="sr-only">{t('regular.repeat')}</legend>
      <p className="text-sm font-semibold">{t('regular.days')}</p>
      <div className="flex flex-wrap gap-1.5">
        {DAYS.map(([day, bit]) => {
          const on = (weekdays & bit) !== 0
          return (
            <button
              key={day}
              type="button"
              aria-pressed={on}
              onClick={() => setWeekdays((w) => w ^ bit)}
              className={`rounded-full border px-3 py-1 text-sm ${
                on
                  ? 'border-green-700 bg-green-700 text-white'
                  : 'border-gray-300 bg-white text-gray-800'
              }`}
            >
              {on && <span aria-hidden>✓ </span>}
              {t(`weekday.${day}`)}
            </button>
          )
        })}
      </div>
      <label className="block space-y-1 text-sm">
        <span className="font-semibold">{t('regular.time')}</span>
        <input
          type="time"
          required
          value={time}
          onChange={(e) => setTime(e.target.value)}
          className={input}
        />
      </label>
      <ErrorLine code={error} />
      <div className="flex gap-2">
        <button
          type="button"
          disabled={busy || weekdays === 0 || !time}
          onClick={() => void save()}
          className="flex-1 rounded-lg bg-green-700 py-2 font-semibold text-white disabled:opacity-60"
        >
          {t('regular.save')}
        </button>
        <button
          type="button"
          onClick={() => onDone(false)}
          className="flex-1 rounded-lg border border-gray-300 bg-white py-2 font-medium"
        >
          {t('regular.cancel')}
        </button>
      </div>
    </fieldset>
  )
}

/** The org's regular offers: pause/resume, delete, or post one now. */
export function RegularOffers({
  templates,
  reload,
}: {
  templates: ListingTemplate[]
  reload: () => void
}) {
  const { t } = useTranslation()
  const [error, setError] = useState<string | null>(null)
  if (templates.length === 0) return null

  async function act(job: Promise<unknown>) {
    setError(null)
    try {
      await job
      reload()
    } catch (e) {
      setError(errCode(e))
    }
  }

  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold tracking-wide text-gray-500 uppercase">
        {t('regular.title')}
      </h2>
      <ErrorLine code={error} />
      <ul className="space-y-2">
        {templates.map((tp) => (
          <li
            key={tp.id}
            className="space-y-2 rounded-xl border border-gray-200 bg-white p-3 shadow-sm"
          >
            <p className="font-semibold">
              {tp.title_bn}
              {!tp.active && (
                <span className="ml-2 text-sm font-normal text-gray-500">
                  ({t('regular.paused')})
                </span>
              )}
            </p>
            <p className="text-sm text-gray-700">
              {DAYS.filter(([, bit]) => tp.weekdays & bit)
                .map(([day]) => t(`weekday.${day}`))
                .join(', ')}{' '}
              · {digits(tp.remind_at.slice(0, 5))}
            </p>
            <div className="flex flex-wrap gap-2 text-sm">
              <Link
                to={`/listings/new?template=${tp.id}`}
                className="rounded-lg bg-green-700 px-3 py-1.5 font-semibold text-white hover:bg-green-800"
              >
                {t('regular.postNow')}
              </Link>
              <button
                type="button"
                onClick={() => void act(api.patchTemplate(tp.id, { active: !tp.active }))}
                className="rounded-lg border border-gray-300 px-3 py-1.5 font-medium"
              >
                {t(tp.active ? 'regular.pause' : 'regular.resume')}
              </button>
              <button
                type="button"
                onClick={() =>
                  confirm(t('regular.deleteConfirm')) && void act(api.deleteTemplate(tp.id))
                }
                className="rounded-lg border border-red-300 px-3 py-1.5 font-medium text-red-800"
              >
                {t('regular.delete')}
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

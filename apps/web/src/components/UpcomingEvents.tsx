import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api, ApiError, type UpcomingEvent } from '../api/client'
import { digits, fmtTime } from '../i18n'
import { errorBox, OCCASION_ICON } from '../ui'

/** Large offers restaurants nearby have announced. Render only for approved recipient orgs. */
export function UpcomingEvents() {
  const { t } = useTranslation()
  const [events, setEvents] = useState<UpcomingEvent[]>([])
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    api.upcomingEvents().then(setEvents, () => undefined) // optional extra: no error on load
  }, [])
  if (events.length === 0) return null

  async function toggle(e: UpcomingEvent) {
    setError(null)
    try {
      await api.setInterest(e.id, !e.i_am_interested)
      setEvents((xs) =>
        xs.map((x) => (x.id === e.id ? { ...x, i_am_interested: !e.i_am_interested } : x)),
      )
    } catch (err) {
      setError(err instanceof ApiError ? err.code : 'unknown')
    }
  }

  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold tracking-wide text-gray-500 uppercase">
        {t('event.upcoming')}
      </h2>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      <ul className="grid gap-3 lg:grid-cols-2">
        {events.map((e) => (
          <li
            key={e.id}
            className="space-y-2 rounded-xl border border-amber-200 bg-amber-50/50 p-4 shadow-sm"
          >
            <p className="font-semibold">
              <span aria-hidden>{OCCASION_ICON[e.occasion]} </span>
              {e.title_bn}
            </p>
            <p className="text-sm text-gray-700">
              {e.org_name_bn} · {t('browse.km', { km: digits(String(e.distance_km)) })}
            </p>
            <p className="text-sm text-gray-700">
              {t(`occasion.${e.occasion}`)} · {fmtTime(e.expected_at)} ·{' '}
              {t('event.portionsN', { n: digits(String(e.approx_portions)) })}
            </p>
            {e.notes && <p className="text-sm text-gray-600">{e.notes}</p>}
            <button
              type="button"
              aria-pressed={e.i_am_interested}
              onClick={() => void toggle(e)}
              className={`rounded-lg border px-3 py-1.5 text-sm font-medium ${
                e.i_am_interested
                  ? 'border-green-700 bg-green-700 text-white'
                  : 'border-green-700 bg-white text-green-800'
              }`}
            >
              {e.i_am_interested ? `✓ ${t('event.interested')}` : t('event.interest')}
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

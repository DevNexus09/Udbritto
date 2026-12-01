import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { api, ApiError, type MyEvent } from '../api/client'
import { digits, fmtTime } from '../i18n'
import { errorBox, OCCASION_ICON } from '../ui'

/** The restaurant's announced events: interest so far, cancel, or post the food when ready. */
export function MyEvents() {
  const { t } = useTranslation()
  const [events, setEvents] = useState<MyEvent[]>([])
  const [error, setError] = useState<string | null>(null)
  const fail = (e: unknown) => setError(e instanceof ApiError ? e.code : 'unknown')
  const load = () => void api.myEvents().then(setEvents, fail)
  useEffect(load, [])

  const shown = events.filter((e) => e.status === 'announced' || e.status === 'posted').slice(0, 10)
  if (shown.length === 0 && !error) return null

  async function cancel(id: string) {
    if (!confirm(t('event.cancelConfirm'))) return
    await api.cancelEvent(id).then(load, fail)
  }

  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold tracking-wide text-gray-500 uppercase">
        {t('event.mine')}
      </h2>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      <ul className="space-y-2">
        {shown.map((e) => (
          <li
            key={e.id}
            className="space-y-2 rounded-xl border border-gray-200 bg-white p-3 shadow-sm"
          >
            <p className="font-semibold">
              <span aria-hidden>{OCCASION_ICON[e.occasion]} </span>
              {e.title_bn}
              <span className="ml-2 text-sm font-normal text-gray-500">
                ({t(`eventStatus.${e.status}`)})
              </span>
            </p>
            <p className="text-sm text-gray-700">
              {t(`occasion.${e.occasion}`)} · {fmtTime(e.expected_at)} ·{' '}
              {t('event.portionsN', { n: digits(String(e.approx_portions)) })} ·{' '}
              {t('event.interestedN', { n: digits(String(e.interested)) })}
            </p>
            {e.status === 'announced' && (
              <div className="flex flex-wrap gap-2 text-sm">
                <Link
                  to={`/listings/new?event=${e.id}`}
                  className="rounded-lg bg-green-700 px-3 py-1.5 font-semibold text-white hover:bg-green-800"
                >
                  {t('event.ready')}
                </Link>
                <button
                  type="button"
                  onClick={() => void cancel(e.id)}
                  className="rounded-lg border border-red-300 px-3 py-1.5 font-medium text-red-800"
                >
                  {t('event.cancel')}
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

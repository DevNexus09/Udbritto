import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, isAborted, type Metrics } from '../api/client'
import { useAuth } from '../auth'
import { Stat } from '../components/Stat'
import { digits, num, pct } from '../i18n'
import { errorBox } from '../ui'

const PERIODS = [7, 30] as const

// The weekly pilot review numbers (PLAN Phase 10).
export function AdminMetrics() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [days, setDays] = useState<number>(7)
  const [m, setM] = useState<Metrics | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const ctl = new AbortController()
    api
      .metrics(days, ctl.signal)
      .then(setM, (e) => isAborted(e) || setError(e instanceof ApiError ? e.code : 'unknown'))
    return () => ctl.abort()
  }, [days])

  if (!user) return <Navigate to="/login" replace />
  return (
    <div className="space-y-4">
      <Link
        to="/admin"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('metrics.title')}</h2>
      <div role="tablist" className="flex gap-2">
        {PERIODS.map((d) => (
          <button
            key={d}
            role="tab"
            aria-selected={d === days}
            onClick={() => {
              setDays(d)
              setM(null)
            }}
            className={`rounded-full px-4 py-2 ${d === days ? 'bg-green-700 text-white shadow-sm' : 'border border-gray-300 bg-white text-gray-700 hover:border-green-700'}`}
          >
            {t('metrics.days', { n: digits(String(d)) })}
          </button>
        ))}
      </div>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!m && !error && <p className="text-gray-500">{t('loading')}</p>}
      {m && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label={t('metrics.posted')} value={num(m.listings_posted)} />
            <Stat
              label={t('metrics.claimRate')}
              value={pct(m.claim_rate)}
              note={t('metrics.goal', { v: digits('≥60%') })}
            />
            <Stat
              label={t('metrics.timeToClaim')}
              value={m.median_minutes_to_claim === null ? '—' : num(m.median_minutes_to_claim)}
            />
            <Stat
              label={t('metrics.noShowRate')}
              value={pct(m.no_show_rate)}
              note={t('metrics.goal', { v: digits('<10%') })}
            />
            <Stat label={t('metrics.disputes')} value={num(m.disputes)} />
            <Stat
              label={t('metrics.aiEditRate')}
              value={pct(m.ai_edit_rate)}
              note={t('metrics.aiDrafts', { n: num(m.ai_drafts) })}
            />
            <Stat
              label={t('metrics.avgStars')}
              value={m.avg_stars === null ? '—' : digits(`★ ${m.avg_stars.toFixed(1)}`)}
              note={t('metrics.ratings', { n: num(m.ratings) })}
            />
            <Stat label={t('metrics.blockedOrgs')} value={num(m.blocked_orgs)} />
          </div>
          {m.repeat_no_shows.length > 0 && (
            <section className="space-y-2">
              <h3 className="font-semibold">{t('metrics.repeatNoShows')}</h3>
              <ul className="space-y-2">
                {m.repeat_no_shows.map((o) => (
                  <li key={o.org_id}>
                    <Link
                      to={`/admin/orgs/${o.org_id}`}
                      className="flex justify-between rounded-xl border border-red-200 bg-red-50 px-4 py-3"
                    >
                      <span>{o.name_bn}</span>
                      <span className="font-semibold">{num(o.no_shows)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  )
}

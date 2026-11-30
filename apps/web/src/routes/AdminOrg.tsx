import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useParams } from 'react-router'
import { api, ApiError, type AdminOrg as AdminOrgData, type ReviewAction } from '../api/client'
import { useAuth } from '../auth'
import { TrustBadge } from '../components/TrustBadge'
import { digits, fmtTime, pct } from '../i18n'
import { errorBox, input } from '../ui'

// Mirrors the server's TRANSITIONS; the server is the one that enforces it.
const ACTIONS: Record<string, ReviewAction[]> = {
  pending: ['approve', 'reject'],
  rejected: ['approve'],
  approved: ['suspend'],
  suspended: ['approve'],
}

export function AdminOrg() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { id = '' } = useParams()
  const [data, setData] = useState<AdminOrgData | null>(null)
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    api.adminOrg(id).then(setData, (e) => setError(e instanceof ApiError ? e.code : 'unknown'))
  }, [id])
  useEffect(load, [load])

  async function unblock() {
    if (!window.confirm(t('trust.confirmUnblock'))) return
    setBusy(true)
    setError(null)
    try {
      await api.adminUnblockOrg(id)
      load()
    } catch (e) {
      setError(e instanceof ApiError ? e.code : 'unknown')
    } finally {
      setBusy(false)
    }
  }

  async function act(action: ReviewAction) {
    if (action !== 'approve' && !note.trim()) return setError('note_required')
    if (action !== 'approve' && !window.confirm(t(`admin.confirm_${action}`))) return
    setBusy(true)
    setError(null)
    try {
      await api.review(id, action, note.trim())
      setNote('')
      load()
    } catch (e) {
      setError(e instanceof ApiError ? e.code : 'unknown')
    } finally {
      setBusy(false)
    }
  }

  const org = data?.org
  if (!user) return <Navigate to="/login" replace />
  return (
    <div className="space-y-4">
      <Link
        to="/admin"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800"
      >
        {t('nav.back')}
      </Link>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!data && !error && <p className="text-gray-500">{t('loading')}</p>}
      {org && data && (
        <>
          <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{org.name_bn}</h2>
          {org.name_en && <p className="text-gray-600">{org.name_en}</p>}
          <dl className="space-y-1 text-sm">
            <div>
              <dt className="inline font-semibold">{t('org.type')}: </dt>
              <dd className="inline">{t(`orgType.${org.type}`)}</dd>
            </div>
            <div>
              <dt className="inline font-semibold">{t('admin.status')}: </dt>
              <dd className="inline">{t(`orgStatus.${org.verification_status}`)}</dd>
            </div>
            <div>
              <dt className="inline font-semibold">{t('org.address')}: </dt>
              <dd className="inline">{org.address}</dd>
            </div>
            {org.zone && (
              <div>
                <dt className="inline font-semibold">{t('org.zone')}: </dt>
                <dd className="inline">{org.zone}</dd>
              </div>
            )}
            <div>
              <dt className="inline font-semibold">{t('org.contactPhone')}: </dt>
              <dd className="inline">
                {[org.contact_phone, org.contact_phone_alt].filter(Boolean).map(digits).join(', ') ||
                  '—'}
              </dd>
            </div>
            {org.review_note && (
              <div>
                <dt className="inline font-semibold">{t('admin.note')}: </dt>
                <dd className="inline">{org.review_note}</dd>
              </div>
            )}
          </dl>
          <a
            className="font-medium text-green-700 hover:text-green-900 hover:underline"
            target="_blank"
            rel="noreferrer"
            href={`https://www.openstreetmap.org/?mlat=${org.lat}&mlon=${org.lng}#map=18/${org.lat}/${org.lng}`}
          >
            {t('admin.viewMap')}
          </a>

          <h3 className="font-semibold">{t('trust.label')}</h3>
          <div className="space-y-1 text-sm text-gray-700">
            <p>
              <TrustBadge score={data.trust.trust_score} count={data.trust.ratings_count} />{' '}
              {t('trust.completion', { pct: pct(data.trust.completion_rate) })}{' '}
              · {t('trust.noShows', { n: digits(String(data.trust.no_shows_30d)) })}
            </p>
            {data.trust.top_tags.length > 0 && (
              <p>{data.trust.top_tags.map((g) => t(`rating.tag.${g}`)).join(', ')}</p>
            )}
            {org.request_blocked_until && (
              <p className="text-red-800">
                {t('trust.blockedUntil', { time: fmtTime(org.request_blocked_until) })}{' '}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void unblock()}
                  className="font-medium underline"
                >
                  {t('trust.unblock')}
                </button>
              </p>
            )}
            {data.trust.comments && data.trust.comments.length > 0 && (
              <ul className="space-y-1">
                {data.trust.comments
                  .filter((c) => c.comment)
                  .map((c, i) => (
                    <li key={i}>
                      {digits(`★${c.stars}`)} · {c.comment}{' '}
                      <span className="text-gray-500">{fmtTime(c.created_at)}</span>
                    </li>
                  ))}
              </ul>
            )}
          </div>

          <h3 className="font-semibold">{t('admin.members')}</h3>
          <p className="text-xs text-gray-500">{t('admin.membersAudited')}</p>
          <ul className="space-y-1 text-sm">
            {data.members.map((m) => (
              <li key={m.id}>
                {m.first_name} {m.last_name} ·{' '}
@{m.username}
                {m.role && ` · ${t(`role.${m.role}`, { defaultValue: m.role })}`}
                {m.phone && ` · ${digits(m.phone)}`}
              </li>
            ))}
          </ul>
          <Link to={`/admin/audit?entity=${org.id}`} className="text-sm underline">
            {t('audit.title')}
          </Link>

          <h3 className="font-semibold">{t('admin.docs')}</h3>
          {data.docs.length === 0 && <p className="text-gray-500">{t('admin.noDocs')}</p>}
          <ul className="space-y-1">
            {data.docs.map((d) => (
              <li key={d.id}>
                <a
                  className="font-medium text-green-700 hover:text-green-900 hover:underline"
                  href={d.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  {t(`docKind.${d.kind}`)}
                </a>
              </li>
            ))}
          </ul>

          <label className="block space-y-2">
            <span>{t('admin.note')}</span>
            <textarea
              className={input}
              rows={2}
              maxLength={1000}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <div className="flex gap-2">
            {ACTIONS[org.verification_status].map((a) => (
              <button
                key={a}
                type="button"
                disabled={busy}
                onClick={() => void act(a)}
                className={`flex-1 rounded-xl py-3 font-semibold text-white disabled:opacity-60 ${a === 'approve' ? 'bg-green-700' : 'bg-red-700'}`}
              >
                {t(`admin.${a}`)}
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  )
}

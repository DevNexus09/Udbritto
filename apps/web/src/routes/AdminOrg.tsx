import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useParams } from 'react-router'
import { api, ApiError, type AdminOrg as AdminOrgData, type ReviewAction } from '../api/client'
import { useAuth } from '../auth'
import { digits } from '../i18n'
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

  async function act(action: ReviewAction) {
    if (action !== 'approve' && !note.trim()) return setError('note_required')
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

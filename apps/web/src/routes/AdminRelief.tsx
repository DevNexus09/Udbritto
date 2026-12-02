import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, type ReliefZone } from '../api/client'
import { useAuth } from '../auth'
import { MapPicker, type LatLng } from '../components/MapPicker'
import { digits, fmtTime, fromLocal, toLocal } from '../i18n'
import { errorBox, input, primaryBtn } from '../ui'

const TEXTS = ['title_bn', 'title_en', 'message_bn', 'message_en'] as const

/** Admins draw relief zones: inside one, search reaches twice as far and dry goods come first. */
export function AdminRelief() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [zones, setZones] = useState<ReliefZone[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [text, setText] = useState<Record<(typeof TEXTS)[number], string>>({
    title_bn: '',
    title_en: '',
    message_bn: '',
    message_en: '',
  })
  const [pin, setPin] = useState<LatLng | null>(null)
  const [radius, setRadius] = useState('10')
  const [ends, setEnds] = useState(() =>
    toLocal(new Date(Date.now() + 7 * 86_400_000).toISOString()),
  )
  const [busy, setBusy] = useState(false)

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.code : 'unknown')
  const load = useCallback(() => {
    api.adminReliefZones().then(setZones, fail)
  }, [])
  useEffect(() => {
    if (user) load()
  }, [user, load])

  if (!user) return <Navigate to="/login" replace />

  async function create(e: FormEvent) {
    e.preventDefault()
    if (!pin) return
    setBusy(true)
    setError(null)
    try {
      await api.createReliefZone({
        ...text,
        lat: pin.lat,
        lng: pin.lng,
        radius_km: Number(radius),
        ends_at: fromLocal(ends)!,
      })
      setText({ title_bn: '', title_en: '', message_bn: '', message_en: '' })
      load()
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  async function end(z: ReliefZone) {
    if (!confirm(t('relief.endConfirm', { title: z.title_bn }))) return
    await api.endReliefZone(z.id).then(load, fail)
  }

  const live = (z: ReliefZone) => z.active && new Date(z.ends_at) > new Date()
  return (
    <div className="space-y-5">
      <Link
        to="/admin"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800"
      >
        {t('nav.back')}
      </Link>
      <h2 className="font-display text-3xl font-semibold text-green-900">{t('relief.title')}</h2>
      <p className="text-gray-600">{t('relief.intro')}</p>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}

      {zones === null && !error && <p className="text-gray-500">{t('loading')}</p>}
      {zones?.length === 0 && <p className="text-gray-600">{t('relief.none')}</p>}
      <ul className="space-y-2">
        {zones?.map((z) => (
          <li
            key={z.id}
            className="space-y-1 rounded-xl border border-gray-200 bg-white p-3 shadow-sm"
          >
            <p className="font-semibold">
              {z.title_bn} · {z.title_en}
              <span className="ml-2 text-sm font-normal text-gray-500">
                ({t(live(z) ? 'relief.active' : 'relief.ended')})
              </span>
            </p>
            <p className="text-sm text-gray-700">
              {t('relief.radiusN', { n: digits(String(z.radius_km)) })} ·{' '}
              {t('relief.until', { time: fmtTime(z.ends_at) })}
            </p>
            {live(z) && (
              <button
                type="button"
                onClick={() => void end(z)}
                className="rounded-full border border-red-300 px-3 py-1.5 text-sm font-medium text-red-800"
              >
                {t('relief.end')}
              </button>
            )}
          </li>
        ))}
      </ul>

      <form onSubmit={create} className="space-y-4 rounded-xl border border-gray-200 bg-white p-4">
        <h3 className="text-lg font-semibold">{t('relief.new')}</h3>
        <div className="grid gap-3 sm:grid-cols-2">
          {TEXTS.map((k) => (
            <label key={k} className="block space-y-1">
              <span>{t(`relief.${k}`)}</span>
              {k.startsWith('message') ? (
                <textarea
                  className={input}
                  rows={2}
                  required
                  minLength={2}
                  maxLength={500}
                  value={text[k]}
                  onChange={(e) => setText({ ...text, [k]: e.target.value })}
                />
              ) : (
                <input
                  className={input}
                  required
                  minLength={2}
                  maxLength={200}
                  value={text[k]}
                  onChange={(e) => setText({ ...text, [k]: e.target.value })}
                />
              )}
            </label>
          ))}
        </div>
        <div className="space-y-1">
          <p>{t('relief.centre')}</p>
          <MapPicker value={pin} onChange={setPin} />
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block space-y-1">
            <span>{t('relief.radius')}</span>
            <input
              className={input}
              type="number"
              inputMode="decimal"
              required
              min={1}
              max={200}
              value={radius}
              onChange={(e) => setRadius(e.target.value)}
            />
          </label>
          <label className="block space-y-1">
            <span>{t('relief.endsAt')}</span>
            <input
              className={input}
              type="datetime-local"
              required
              value={ends}
              onChange={(e) => setEnds(e.target.value)}
            />
          </label>
        </div>
        <button type="submit" className={primaryBtn} disabled={busy || !pin}>
          {t('relief.create')}
        </button>
      </form>
    </div>
  )
}

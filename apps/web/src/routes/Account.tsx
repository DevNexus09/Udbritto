import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useNavigate } from 'react-router'
import { api, ApiError, saveFile } from '../api/client'
import { useAuth } from '../auth'
import { errorBox, outlineBtn } from '../ui'

// Privacy self-service (PLAN Phase 9): download or delete your own data.
export function Account() {
  const { t } = useTranslation()
  const { user, setUser } = useAuth()
  const navigate = useNavigate()
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (!user) return <Navigate to="/login" replace />

  async function run(fn: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof ApiError ? e.code : 'unknown')
    } finally {
      setBusy(false)
    }
  }

  const download = () =>
    run(async () => {
      const data = await api.exportMe()
      saveFile(
        new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
        'udbritto-my-data.json',
      )
    })

  const remove = () =>
    run(async () => {
      await api.deleteMe()
      setUser(null)
      navigate('/login', { replace: true })
    })

  return (
    <div className="space-y-5">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('account.title')}</h2>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}

      <section className="space-y-2">
        <h3 className="font-semibold">{t('account.exportTitle')}</h3>
        <p className="text-sm text-gray-700">{t('account.exportHelp')}</p>
        <button
          type="button"
          disabled={busy}
          className={outlineBtn}
          onClick={() => void download()}
        >
          {t('account.export')}
        </button>
      </section>

      <section className="space-y-2 rounded-xl border border-red-200 p-4">
        <h3 className="font-semibold text-red-900">{t('account.deleteTitle')}</h3>
        <p className="text-sm text-gray-700">{t('account.deleteHelp')}</p>
        {confirming ? (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy}
              className="rounded-xl bg-red-700 px-4 py-3 font-semibold text-white disabled:opacity-60"
              onClick={() => void remove()}
            >
              {t('account.deleteConfirm')}
            </button>
            <button
              type="button"
              className="rounded-xl border border-gray-300 px-4 py-3"
              onClick={() => setConfirming(false)}
            >
              {t('account.cancel')}
            </button>
          </div>
        ) : (
          <button
            type="button"
            className="rounded-xl border border-red-700 px-4 py-3 text-red-800"
            onClick={() => setConfirming(true)}
          >
            {t('account.delete')}
          </button>
        )}
      </section>

      <p className="space-x-4 text-sm">
        <Link
          to="/privacy"
          className="font-medium text-green-700 hover:text-green-900 hover:underline"
        >
          {t('legal.privacy')}
        </Link>
        <Link
          to="/terms"
          className="font-medium text-green-700 hover:text-green-900 hover:underline"
        >
          {t('legal.terms')}
        </Link>
      </p>
    </div>
  )
}

import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError } from '../api/client'
import { useAuth } from '../auth'

export function Login() {
  const { t } = useTranslation()
  const { user, setUser } = useAuth()
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [step, setStep] = useState<'phone' | 'code'>('phone')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to="/" replace />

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

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (step === 'phone') {
      void run(async () => {
        await api.sendOtp(phone)
        setStep('code')
      })
    } else {
      void run(async () => setUser(await api.verifyOtp(phone, code)))
    }
  }

  const input =
    'w-full rounded-xl border border-gray-300 px-4 py-3 text-lg focus:border-green-700 focus:outline-none'

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('login.title')}</h2>

      {step === 'phone' ? (
        <label className="block space-y-2">
          <span>{t('login.phoneLabel')}</span>
          <input
            className={input}
            type="tel"
            autoComplete="tel"
            required
            value={phone}
            placeholder={t('login.phonePlaceholder')}
            onChange={(e) => setPhone(e.target.value)}
          />
        </label>
      ) : (
        <>
          <p className="text-gray-700">{t('login.codeSentTo', { phone })}</p>
          <label className="block space-y-2">
            <span>{t('login.codeLabel')}</span>
            <input
              className={`${input} tracking-widest`}
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              required
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          </label>
        </>
      )}

      {error && (
        <p
          role="alert"
          className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-red-800"
        >
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}

      <button
        type="submit"
        disabled={busy}
        className="w-full rounded-xl bg-green-700 py-3 text-lg font-semibold text-white disabled:opacity-60"
      >
        {step === 'phone' ? t('login.sendCode') : t('login.verify')}
      </button>

      {step === 'code' && (
        <button
          type="button"
          className="w-full py-2 font-medium text-green-700 hover:underline"
          onClick={() => {
            setStep('phone')
            setCode('')
            setError(null)
          }}
        >
          {t('login.changeNumber')}
        </button>
      )}
      <p className="text-sm text-gray-600">
        {t('legal.agree')}{' '}
        <Link
          to="/terms"
          className="font-medium text-green-700 hover:text-green-900 hover:underline"
        >
          {t('legal.terms')}
        </Link>
        {' · '}
        <Link
          to="/privacy"
          className="font-medium text-green-700 hover:text-green-900 hover:underline"
        >
          {t('legal.privacy')}
        </Link>
      </p>
    </form>
  )
}

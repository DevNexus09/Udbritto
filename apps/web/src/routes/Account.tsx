import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useNavigate } from 'react-router'
import { api, ApiError, saveFile } from '../api/client'
import { passwordProblem, useAuth, useSubmit } from '../auth'
import { Field, FormError, Notice, PasswordInput } from '../components/FormBits'
import { digits } from '../i18n'
import { forgetPush } from '../push'
import { errorBox, input, outlineBtn, primaryBtn } from '../ui'

const sectionCls = 'space-y-3 rounded-xl border border-gray-200 bg-white p-4'

function ChangePassword() {
  const { t } = useTranslation()
  const { user, setUser } = useAuth()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [done, setDone] = useState(false)
  const { busy, error, setError, run } = useSubmit()

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    setDone(false)
    const bad = passwordProblem(next, user?.username, user?.email)
    if (bad) return setError(bad)
    void run(async () => {
      setUser(await api.changePassword(current, next)) // other devices are logged out
      setCurrent('')
      setNext('')
      setDone(true)
    })
  }

  return (
    <form onSubmit={onSubmit} className={sectionCls} noValidate>
      <h4 className="font-semibold">{t('security.changePassword')}</h4>
      <PasswordInput
        label={t('security.currentPassword')}
        autoComplete="current-password"
        value={current}
        onChange={setCurrent}
      />
      <PasswordInput
        label={t('reset.newPassword')}
        autoComplete="new-password"
        hint={t('password.rules')}
        value={next}
        onChange={setNext}
      />
      <FormError code={error} />
      {done && <Notice>{t('security.passwordChanged')}</Notice>}
      <button type="submit" disabled={busy || !current || !next} className={primaryBtn}>
        {t('security.changePassword')}
      </button>
    </form>
  )
}

function VerifyPhone() {
  const { t } = useTranslation()
  const { user, setUser } = useAuth()
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [step, setStep] = useState<'phone' | 'code'>('phone')
  const { busy, error, setError, run } = useSubmit()

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (step === 'phone') {
      void run(async () => {
        await api.sendPhoneCode(phone)
        setStep('code')
      })
    } else {
      void run(async () => {
        setUser(await api.verifyPhoneCode(code))
        setStep('phone')
        setPhone('')
        setCode('')
      })
    }
  }

  const ready = step === 'phone' ? phone.trim() !== '' : code.trim().length === 6
  return (
    <form onSubmit={onSubmit} className={sectionCls} noValidate>
      <h4 className="font-semibold">{t('security.phone')}</h4>
      <p className="text-sm text-gray-700">
        {user?.phone && user.phone_verified
          ? t('security.phoneVerified', { phone: digits(user.phone) })
          : t('security.phoneHelp')}
      </p>
      {step === 'phone' ? (
        <Field label={t('security.phoneLabel')}>
          {(field) => (
            <input
              {...field}
              className={input}
              type="tel"
              autoComplete="tel"
              placeholder="017XXXXXXXX"
              maxLength={32}
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
            />
          )}
        </Field>
      ) : (
        <>
          <p className="text-gray-700">{t('security.codeSentTo', { phone })}</p>
          <Field label={t('security.codeLabel')}>
            {(field) => (
              <input
                {...field}
                className={`${input} tracking-widest`}
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            )}
          </Field>
        </>
      )}
      <FormError code={error} />
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy || !ready} className={`${primaryBtn} sm:w-auto`}>
          {step === 'phone' ? t('security.sendCode') : t('security.verify')}
        </button>
        {step === 'code' && (
          <button
            type="button"
            className={outlineBtn}
            onClick={() => {
              setStep('phone')
              setCode('')
              setError(null)
            }}
          >
            {t('security.changeNumber')}
          </button>
        )}
      </div>
    </form>
  )
}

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
      await api.deleteMe() // the API drops the user's subscriptions
      await forgetPush()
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

      <section className="space-y-1">
        <p className="text-lg font-semibold text-gray-900">
          {user.first_name} {user.last_name}
        </p>
        <p className="text-gray-700">@{user.username}</p>
        <p className="wrap-anywhere text-gray-700">
          {user.email} ·{' '}
          {user.email_verified ? t('security.emailVerified') : t('security.emailUnverified')}
        </p>
      </section>

      <section className="space-y-3">
        <h3 className="font-semibold">{t('security.title')}</h3>
        <ChangePassword />
        <VerifyPhone />
      </section>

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

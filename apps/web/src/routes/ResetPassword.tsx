import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router'
import { api } from '../api/client'
import { passwordProblem, useAuth, useSubmit } from '../auth'
import { FormError, Notice, PasswordInput } from '../components/FormBits'
import { primaryBtn } from '../ui'
import { linkCls } from './Login'

// Opened from the reset email: /reset?token=…
export function ResetPassword() {
  const { t } = useTranslation()
  const { user, logout } = useAuth()
  const token = useSearchParams()[0].get('token') ?? ''
  const [password, setPassword] = useState('')
  const [done, setDone] = useState(false)
  const { busy, error, setError, run } = useSubmit()

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!token) return setError('token_invalid')
    const bad = passwordProblem(password)
    if (bad) return setError(bad)
    void run(async () => {
      await api.resetPassword(token, password)
      if (user) await logout() // the reset ended every session, this tab's included
      setDone(true)
    })
  }

  return (
    <form onSubmit={onSubmit} className="mx-auto max-w-md space-y-4" noValidate>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('reset.title')}</h2>
      {done ? (
        <>
          <Notice>{t('reset.done')}</Notice>
          <Link to="/login" className={primaryBtn + ' block text-center'}>
            {t('login.title')}
          </Link>
        </>
      ) : (
        <>
          <PasswordInput
            label={t('reset.newPassword')}
            autoComplete="new-password"
            hint={t('password.rules')}
            value={password}
            onChange={setPassword}
          />
          <FormError code={error} />
          {(error === 'token_invalid' || error === 'token_expired') && (
            <Link to="/forgot" className={`${linkCls} block`}>
              {t('reset.again')}
            </Link>
          )}
          <button type="submit" disabled={busy} className={primaryBtn}>
            {t('reset.submit')}
          </button>
        </>
      )}
    </form>
  )
}

import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useSearchParams } from 'react-router'
import { api } from '../api/client'
import { useAuth, useSubmit } from '../auth'
import { Field, FormError, Notice, PasswordInput } from '../components/FormBits'
import { input, primaryBtn } from '../ui'

export const linkCls = 'font-medium text-green-700 hover:text-green-900 hover:underline'

export function LegalNote() {
  const { t } = useTranslation()
  return (
    <p className="text-sm text-gray-600">
      {t('legal.agree')}{' '}
      <Link to="/terms" className={linkCls}>
        {t('legal.terms')}
      </Link>
      {' · '}
      <Link to="/privacy" className={linkCls}>
        {t('legal.privacy')}
      </Link>
    </p>
  )
}

export function Login() {
  const { t } = useTranslation()
  const { user, setUser } = useAuth()
  const [login, setLogin] = useState('')
  const [password, setPassword] = useState('')
  const { busy, error, run } = useSubmit()
  const expired = useSearchParams()[0].has('expired')

  if (user) return <Navigate to="/" replace />

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    void run(async () => setUser(await api.login(login.trim(), password)))
  }

  return (
    <form onSubmit={onSubmit} className="mx-auto max-w-md space-y-4" noValidate>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('login.title')}</h2>
      {expired && <Notice>{t('login.expired')}</Notice>}
      <Field label={t('login.loginLabel')}>
        {(field) => (
          <input
            {...field}
            className={input}
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={254}
            required
            value={login}
            onChange={(e) => setLogin(e.target.value)}
          />
        )}
      </Field>
      <PasswordInput
        label={t('password.label')}
        autoComplete="current-password"
        value={password}
        onChange={setPassword}
      />
      <p className="text-right text-sm">
        <Link to="/forgot" className={linkCls}>
          {t('login.forgot')}
        </Link>
      </p>
      <FormError code={error} />
      <button type="submit" disabled={busy || !login.trim() || !password} className={primaryBtn}>
        {t('login.submit')}
      </button>
      <p className="text-center text-gray-700">
        {t('login.noAccount')}{' '}
        <Link to="/signup" className={linkCls}>
          {t('signup.title')}
        </Link>
      </p>
      <LegalNote />
    </form>
  )
}

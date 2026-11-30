import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { api } from '../api/client'
import { EMAIL_RE, useSubmit } from '../auth'
import { Field, FormError, Notice } from '../components/FormBits'
import { input, primaryBtn } from '../ui'
import { linkCls } from './Login'

export function ForgotPassword() {
  const { t } = useTranslation()
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState(false)
  const { busy, error, setError, run } = useSubmit()

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!EMAIL_RE.test(email.trim())) return setError('email_invalid')
    void run(async () => {
      await api.forgotPassword(email.trim())
      setSent(true)
    })
  }

  return (
    <form onSubmit={onSubmit} className="mx-auto max-w-md space-y-4" noValidate>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('forgot.title')}</h2>
      {sent ? (
        // Same message whether or not the address has an account (the API never says).
        <Notice>{t('forgot.sent', { email: email.trim() })}</Notice>
      ) : (
        <>
          <p className="text-gray-700">{t('forgot.help')}</p>
          <Field label={t('signup.email')}>
            {(field) => (
              <input
                {...field}
                className={input}
                type="email"
                autoComplete="email"
                autoCapitalize="none"
                maxLength={254}
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            )}
          </Field>
          <FormError code={error} />
          <button type="submit" disabled={busy} className={primaryBtn}>
            {t('forgot.submit')}
          </button>
        </>
      )}
      <p className="text-center">
        <Link to="/login" className={linkCls}>
          {t('forgot.back')}
        </Link>
      </p>
    </form>
  )
}

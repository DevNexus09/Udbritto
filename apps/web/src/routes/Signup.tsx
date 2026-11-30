import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, type SignupIn } from '../api/client'
import { EMAIL_RE, passwordProblem, USERNAME_RE, useAuth, useSubmit } from '../auth'
import { Field, FieldErr, FormError, PasswordInput } from '../components/FormBits'
import { input, primaryBtn } from '../ui'
import { LegalNote, linkCls } from './Login'

const EMPTY: SignupIn = {
  first_name: '',
  last_name: '',
  username: '',
  email: '',
  password: '',
}

/** First mistake in the form, as an error code, or null. Mirrors the API's checks. */
function problem(f: SignupIn): string | null {
  if (!f.first_name.trim() || !f.last_name.trim()) return 'name_required'
  if (!USERNAME_RE.test(f.username.trim().toLowerCase())) return 'username_invalid'
  if (!EMAIL_RE.test(f.email.trim())) return 'email_invalid'
  return passwordProblem(f.password, f.username, f.email)
}

export function Signup() {
  const { t } = useTranslation()
  const { user, setUser } = useAuth()
  const [form, setForm] = useState(EMPTY)
  const { busy, error, setError, run, fe } = useSubmit()

  if (user) return <Navigate to="/" replace />

  const set = (k: keyof SignupIn) => (v: string) => setForm((f) => ({ ...f, [k]: v }))

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    const bad = problem(form)
    if (bad) return setError(bad)
    void run(async () => setUser(await api.signup(form)))
  }

  type Opts = {
    autoComplete: string
    type?: string
    maxLength?: number
    hint?: string
  }
  const raw = (k: keyof SignupIn) => k === 'username' || k === 'email' // no autocaps/spellcheck
  const text = (k: keyof SignupIn, label: string, o: Opts) => (
    <Field label={label} hint={o.hint}>
      {(field) => (
        <>
          <input
            {...field}
            {...fe.bind(k)}
            className={input}
            required
            value={form[k]}
            onChange={(e) => set(k)(e.target.value)}
            autoComplete={o.autoComplete}
            type={o.type ?? 'text'}
            maxLength={o.maxLength ?? 60}
            autoCapitalize={raw(k) ? 'none' : undefined}
            spellCheck={raw(k) ? false : undefined}
          />
          <FieldErr fields={fe.fields} name={k} />
        </>
      )}
    </Field>
  )

  return (
    <form ref={fe.ref} onSubmit={onSubmit} className="mx-auto max-w-md space-y-4" noValidate>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('signup.title')}</h2>
      <div className="grid gap-4 sm:grid-cols-2">
        {text('first_name', t('signup.firstName'), {
          autoComplete: 'given-name',
        })}
        {text('last_name', t('signup.lastName'), {
          autoComplete: 'family-name',
        })}
      </div>
      {text('username', t('signup.username'), {
        autoComplete: 'username',
        maxLength: 30,
        hint: t('signup.usernameHint'),
      })}
      {text('email', t('signup.email'), {
        autoComplete: 'email',
        type: 'email',
        maxLength: 254,
      })}
      <PasswordInput
        label={t('password.label')}
        autoComplete="new-password"
        hint={t('password.rules')}
        value={form.password}
        onChange={set('password')}
      />
      <FieldErr fields={fe.fields} name="password" />
      <FormError code={error} />
      <button type="submit" disabled={busy} className={primaryBtn}>
        {t('signup.submit')}
      </button>
      <p className="text-center text-gray-700">
        {t('signup.haveAccount')}{' '}
        <Link to="/login" className={linkCls}>
          {t('login.title')}
        </Link>
      </p>
      <LegalNote />
    </form>
  )
}

import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router'
import { api, ApiError } from '../api/client'
import { useAuth } from '../auth'
import { FormError, Notice } from '../components/FormBits'
import { primaryBtn } from '../ui'

// Opened from the verification email: /verify?token=…
export function VerifyEmail() {
  const { t } = useTranslation()
  const { user, setUser } = useAuth()
  const token = useSearchParams()[0].get('token') ?? ''
  const [state, setState] = useState<'working' | 'done' | string>(
    token ? 'working' : 'token_invalid',
  )
  const sent = useRef(false) // the token is single-use: StrictMode's second effect run must not resend

  useEffect(() => {
    if (!token || sent.current) return
    sent.current = true
    api
      .verifyEmail(token)
      .then(async () => {
        setState('done')
        if (user) setUser(await api.me()) // drop the "verify your email" banner
      })
      .catch((e: unknown) => setState(e instanceof ApiError ? e.code : 'unknown'))
  }, [token, user, setUser])

  return (
    <div className="mx-auto max-w-md space-y-4">
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('verify.title')}</h2>
      {state === 'working' && <p className="text-gray-500">{t('loading')}</p>}
      {state === 'done' && <Notice>{t('verify.done')}</Notice>}
      {state !== 'working' && state !== 'done' && (
        <>
          <FormError code={state} />
          {user && !user.email_verified && <p className="text-gray-700">{t('verify.again')}</p>}
        </>
      )}
      {state !== 'working' && (
        <Link to={user ? '/' : '/login'} className={primaryBtn + ' block text-center'}>
          {user ? t('nav.home') : t('login.title')}
        </Link>
      )}
    </div>
  )
}

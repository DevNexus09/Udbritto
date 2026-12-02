import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router'
import { api } from '../api/client'
import { useAuth, useSubmit } from '../auth'
import { FormError } from './FormBits'

// Until the email is verified the user can browse but not create an org, list or order.
export function VerifyEmailBanner() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { pathname } = useLocation()
  const { busy, error, run } = useSubmit()
  const [sent, setSent] = useState(false)

  if (!user || user.email_verified || pathname === '/verify') return null
  return (
    <div
      role="status"
      className="mb-4 space-y-2 rounded-xl bg-amber-100 px-3 py-2 wrap-anywhere text-amber-900"
    >
      <p>{t('verifyBanner.text', { email: user.email })}</p>
      {sent ? (
        <p className="text-sm font-medium">{t('verifyBanner.sent')}</p>
      ) : (
        <button
          type="button"
          disabled={busy}
          className="text-sm font-semibold underline disabled:opacity-60"
          onClick={() =>
            void run(async () => {
              await api.resendVerifyEmail()
              setSent(true)
            })
          }
        >
          {t('verifyBanner.resend')}
        </button>
      )}
      <FormError code={error} />
    </div>
  )
}

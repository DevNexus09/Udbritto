import { useTranslation } from 'react-i18next'
import { Navigate } from 'react-router'
import { useAuth } from '../auth'
import { digits } from '../i18n'

export function Home() {
  const { t } = useTranslation()
  const { user, logout } = useAuth()
  if (!user) return <Navigate to="/login" replace />

  return (
    <div className="space-y-4">
      <p className="text-xl font-semibold text-green-800">{t('home.loggedIn')}</p>
      <p className="text-gray-700">{t('home.phone', { phone: digits(user.phone) })}</p>
      <button
        type="button"
        onClick={() => void logout()}
        className="rounded-xl border border-gray-300 px-4 py-2"
      >
        {t('home.logout')}
      </button>
    </div>
  )
}

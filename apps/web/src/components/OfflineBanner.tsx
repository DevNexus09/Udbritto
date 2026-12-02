import { useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'

const subscribe = (cb: () => void) => {
  window.addEventListener('online', cb)
  window.addEventListener('offline', cb)
  return () => {
    window.removeEventListener('online', cb)
    window.removeEventListener('offline', cb)
  }
}

// Patchy mobile data is normal here: say so instead of letting taps fail silently.
export function OfflineBanner() {
  const { t } = useTranslation()
  const online = useSyncExternalStore(subscribe, () => navigator.onLine)
  if (online) return null
  return (
    <p role="status" className="mb-4 rounded-xl bg-amber-100 px-3 py-2 text-amber-900">
      {t('offline')}
    </p>
  )
}

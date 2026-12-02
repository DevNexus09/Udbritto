import { useTranslation } from 'react-i18next'
import { useRegisterSW } from 'virtual:pwa-register/react'

/** Toast when a new deploy's service worker is waiting; the reload is the user's choice. */
export function UpdatePrompt() {
  const { t } = useTranslation()
  const {
    needRefresh: [needRefresh, setNeedRefresh],
    updateServiceWorker,
  } = useRegisterSW()
  if (!needRefresh) return null
  return (
    <div
      role="status"
      className="fixed inset-x-4 bottom-20 z-50 mx-auto flex max-w-md items-center gap-3 rounded-xl bg-gray-900 px-4 py-3 text-white shadow-lg lg:bottom-8"
    >
      <span className="flex-1">{t('update.ready')}</span>
      <button
        type="button"
        className="rounded-xl bg-green-600 px-3 py-1.5 font-semibold"
        onClick={() => void updateServiceWorker(true)}
      >
        {t('update.reload')}
      </button>
      <button
        type="button"
        className="px-2 text-gray-300"
        aria-label={t('update.later')}
        onClick={() => setNeedRefresh(false)}
      >
        ✕
      </button>
    </div>
  )
}

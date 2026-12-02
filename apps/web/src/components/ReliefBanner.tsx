import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api, type ReliefZone } from '../api/client'
import { useAuth } from '../auth'

const KEY = 'relief-dismissed' // zone ids closed this session

const dismissed = (): string[] => JSON.parse(sessionStorage.getItem(KEY) ?? '[]') as string[]

/** Relief zones around the user's org, fetched once per login; each can be closed for the session. */
export function ReliefBanner() {
  const { t, i18n } = useTranslation()
  const { user } = useAuth()
  const [zones, setZones] = useState<ReliefZone[]>([])
  const [hidden, setHidden] = useState(dismissed)
  const userId = user?.id
  useEffect(() => {
    if (!userId) return setZones([])
    api.activeReliefZones().then(setZones, () => undefined) // a banner, never an error
  }, [userId])

  const shown = zones.filter((z) => !hidden.includes(z.id))
  if (shown.length === 0) return null
  const en = i18n.language === 'en'

  function close(id: string) {
    const next = [...hidden, id]
    sessionStorage.setItem(KEY, JSON.stringify(next))
    setHidden(next)
  }

  return (
    <div className="mb-4 space-y-2">
      {shown.map((z) => (
        <div
          key={z.id}
          role="status"
          className="flex items-start gap-3 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-amber-950"
        >
          <div className="flex-1">
            <p className="font-semibold">
              <span aria-hidden>⚠ </span>
              {en ? z.title_en : z.title_bn}
            </p>
            <p className="text-sm">{en ? z.message_en : z.message_bn}</p>
            <p className="text-xs text-amber-900">{t('relief.effect')}</p>
          </div>
          <button
            type="button"
            onClick={() => close(z.id)}
            aria-label={t('relief.dismiss')}
            className="rounded px-2 text-lg leading-none hover:bg-amber-100"
          >
            ×
          </button>
        </div>
      ))}
    </div>
  )
}

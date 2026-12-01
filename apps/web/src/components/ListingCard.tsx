import { type ReactNode, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Listing } from '../api/client'
import { digits, fmtTime, type Tier, timeLeft } from '../i18n'
import { Icon } from './Icon'

const TIER_CLS: Record<Tier, string> = {
  ok: 'text-green-800',
  soon: 'text-amber-800',
  urgent: 'text-red-700 font-semibold',
  over: 'text-gray-500',
}

/** Time left until pickup closes, refreshed every minute. */
export function Countdown({ deadline }: { deadline: string }) {
  const { t } = useTranslation()
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 60_000)
    return () => clearInterval(id)
  }, [])
  const { minutes, tier } = timeLeft(deadline, now)
  const text =
    tier === 'over'
      ? t('listing.over')
      : t('listing.left', {
          h: digits(String(Math.floor(minutes / 60))),
          m: digits(String(minutes % 60)),
        })
  return (
    <span role="timer" aria-label={text} className={`inline-flex items-center gap-1 text-sm ${TIER_CLS[tier]}`}>
      {tier === 'urgent' && <Icon name="alert" className="size-4" />}
      {text}
    </span>
  )
}

export function ListingCard({ listing: l, children }: { listing: Listing; children?: ReactNode }) {
  const { t } = useTranslation()
  const unit = t(`unit.${l.unit}`)
  return (
    <article className="space-y-2 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <div className="flex gap-3">
        {l.photo_urls[0] && (
          <img src={l.photo_urls[0]} alt="" className="h-16 w-16 rounded-lg object-cover" />
        )}
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold">{l.title_bn}</h3>
          <p className="text-sm text-gray-700">
            {digits(`${l.qty_remaining}/${l.quantity}`)} {unit} ·{' '}
            {l.price_per_unit === 0
              ? t('listing.free')
              : t('listing.perUnit', { price: digits(`৳${l.price_per_unit}`), unit })}
            {l.feeds != null && <> · {t('listing.feeds', { n: digits(String(l.feeds)) })}</>}
          </p>
          <p className="text-sm text-gray-600">
            {t('listing.until', { time: fmtTime(l.deadline) })} · {t(`storage.${l.storage}`)}
          </p>
          {l.state === 'active' && <Countdown deadline={l.deadline} />}
          {l.allergens.length > 0 && (
            <p className="text-sm text-amber-800">
              {l.allergens.map((a) => t(`allergen.${a}`)).join(', ')}
            </p>
          )}
        </div>
      </div>
      {children}
    </article>
  )
}

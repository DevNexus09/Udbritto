import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type { Listing } from '../api/client'
import { digits, fmtTime } from '../i18n'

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
          </p>
          <p className="text-sm text-gray-600">
            {t('listing.until', { time: fmtTime(l.deadline) })} · {t(`storage.${l.storage}`)}
          </p>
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

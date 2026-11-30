import { useTranslation } from 'react-i18next'
import { digits } from '../i18n'

/** Trust score + rating count; "New" under 3 ratings (PLAN T3). */
export function TrustBadge({ score, count }: { score: number | null; count: number }) {
  const { t } = useTranslation()
  const fresh = count < 3 || score === null
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${fresh ? 'bg-gray-50 text-gray-700 ring-gray-200' : 'bg-amber-50 text-amber-900 ring-amber-200'}`}
      title={t('trust.label')}
    >
      {fresh
        ? t('trust.new')
        : digits(`★ ${score.toFixed(1)} (${count})`)}
    </span>
  )
}

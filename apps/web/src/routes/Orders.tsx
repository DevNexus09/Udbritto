import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, type Order } from '../api/client'
import { useAuth } from '../auth'
import { TrustBadge } from '../components/TrustBadge'
import { digits, fmtTime } from '../i18n'
import { errorBox } from '../ui'

const DONE = new Set(['completed', 'declined', 'cancelled', 'resolved'])

export function OrderRow({ order: o }: { order: Order }) {
  const { t } = useTranslation()
  const other = o.side === 'recipient' ? o.donor_name_bn : o.recipient_name_bn
  const qty = o.qty_accepted ?? o.qty_requested
  return (
    <Link
      to={`/orders/${o.id}`}
      className="block rounded-xl border border-gray-200 bg-white px-4 py-3 shadow-sm transition hover:border-green-600 hover:shadow-md"
    >
      <div className="flex items-start justify-between gap-2">
        <p className="font-semibold">{o.listing_title}</p>
        <span
          className={`shrink-0 rounded-full px-2 py-0.5 text-xs ${DONE.has(o.status) ? 'bg-gray-100 text-gray-700' : o.status === 'disputed' ? 'bg-red-50 text-red-800' : 'bg-green-50 text-green-900'}`}
        >
          {t(`orderStatus.${o.status}`)}
        </span>
      </div>
      <p className="text-sm text-gray-600">
        {other} · {digits(String(qty))} {t(`unit.${o.unit}`)} · {fmtTime(o.created_at)}
        {o.group_id && ` · ${t('order_group')}`}
        {o.side === 'donor' && (
          <>
            {' '}
            <TrustBadge score={o.recipient_trust_score} count={o.recipient_ratings_count} />
          </>
        )}
      </p>
    </Link>
  )
}

export function Orders() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [orders, setOrders] = useState<Order[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (user)
      api.myOrders().then(setOrders, (e) => setError(e instanceof ApiError ? e.code : 'unknown'))
  }, [user])

  if (!user) return <Navigate to="/login" replace />
  const active = orders?.filter((o) => !DONE.has(o.status)) ?? []
  const past = orders?.filter((o) => DONE.has(o.status)) ?? []
  return (
    <div className="space-y-4">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('order.mine')}</h2>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!orders && !error && <p className="text-gray-500">{t('loading')}</p>}
      {orders?.length === 0 && <p className="text-gray-600">{t('order.none')}</p>}
      <div className="grid items-start gap-3 lg:grid-cols-2">
        {active.map((o) => (
          <OrderRow key={o.id} order={o} />
        ))}
      </div>
      {past.length > 0 && <h3 className="pt-2 font-semibold text-gray-700">{t('order.past')}</h3>}
      <div className="grid items-start gap-3 lg:grid-cols-2">
        {past.map((o) => (
          <OrderRow key={o.id} order={o} />
        ))}
      </div>
    </div>
  )
}

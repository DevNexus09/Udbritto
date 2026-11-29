import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, type Order } from '../api/client'
import { useAuth } from '../auth'
import { errorBox } from '../ui'
import { OrderRow } from './Orders'

const TABS = ['disputed', 'resolved'] as const

export function AdminDisputes() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [status, setStatus] = useState<(typeof TABS)[number]>('disputed')
  const [orders, setOrders] = useState<Order[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .adminOrders(status)
      .then(setOrders, (e) => setError(e instanceof ApiError ? e.code : 'unknown'))
  }, [status])

  if (!user) return <Navigate to="/login" replace />
  return (
    <div className="space-y-4">
      <Link to="/admin" className="text-green-800 underline">
        {t('nav.back')}
      </Link>
      <h2 className="text-xl font-semibold">{t('admin.disputes')}</h2>
      <div role="tablist" className="flex gap-2">
        {TABS.map((s) => (
          <button
            key={s}
            role="tab"
            aria-selected={s === status}
            onClick={() => {
              setStatus(s)
              setOrders(null)
            }}
            className={`rounded-full px-3 py-1 text-sm ${s === status ? 'bg-green-700 text-white' : 'border border-gray-300'}`}
          >
            {t(`orderStatus.${s}`)}
          </button>
        ))}
      </div>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {orders?.length === 0 && <p className="text-gray-500">{t('admin.empty')}</p>}
      {orders?.map((o) => (
        <OrderRow key={o.id} order={o} />
      ))}
    </div>
  )
}

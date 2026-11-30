import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api } from '../api/client'
import { useAuth } from '../auth'
import { usePaged } from '../paged'
import { errorBox, outlineBtn } from '../ui'
import { OrderRow } from './Orders'

const TABS = ['disputed', 'resolved'] as const

export function AdminDisputes() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [status, setStatus] = useState<(typeof TABS)[number]>('disputed')
  const load = useCallback((cursor?: string | null) => api.adminOrders(status, cursor), [status])
  const { items: orders, setItems, error, reload, more, hasMore } = usePaged(load)
  useEffect(() => {
    setItems(null)
    void reload()
  }, [reload, setItems])

  if (!user) return <Navigate to="/login" replace />
  return (
    <div className="space-y-4">
      <Link
        to="/admin"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('admin.disputes')}</h2>
      <div role="tablist" className="flex gap-2">
        {TABS.map((s) => (
          <button
            key={s}
            role="tab"
            aria-selected={s === status}
            onClick={() => setStatus(s)}
            className={`rounded-full px-3 py-1 text-sm ${s === status ? 'bg-green-700 text-white shadow-sm' : 'border border-gray-300 bg-white text-gray-700 hover:border-green-700'}`}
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
      {!orders && !error && <p className="text-gray-500">{t('loading')}</p>}
      {orders?.length === 0 && <p className="text-gray-500">{t('admin.empty')}</p>}
      {orders?.map((o) => (
        <OrderRow key={o.id} order={o} />
      ))}
      {hasMore && (
        <button type="button" onClick={() => void more()} className={outlineBtn}>
          {t('showMore')}
        </button>
      )}
    </div>
  )
}

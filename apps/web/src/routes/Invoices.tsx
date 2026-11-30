import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, saveFile, type Invoice } from '../api/client'
import { useAuth } from '../auth'
import { fmtTime, monthName, num, taka } from '../i18n'
import { errorBox, outlineBtn } from '../ui'

export function InvoiceRow({
  inv,
  title,
  children,
}: {
  inv: Invoice
  title?: string // defaults to the month
  children?: ReactNode
}) {
  const { t, i18n } = useTranslation()
  return (
    <li className="space-y-2 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <div className="flex items-baseline justify-between gap-2">
        <p className="font-semibold">{title ?? monthName(inv.month, i18n.language)}</p>
        <span
          className={`rounded-full px-3 py-1 text-sm ${inv.paid ? 'bg-green-50 text-green-900' : 'bg-amber-50 text-amber-900'}`}
        >
          {inv.paid ? t('invoice.paid') : t('invoice.unpaid')}
        </span>
      </div>
      <dl className="grid grid-cols-2 gap-1 text-sm">
        <dt className="text-gray-600">{t('invoice.orders')}</dt>
        <dd>{num(inv.orders)}</dd>
        <dt className="text-gray-600">{t('invoice.foodValue')}</dt>
        <dd>{taka(inv.food_value)}</dd>
        <dt className="text-gray-600">{t('invoice.fee')}</dt>
        <dd className="font-semibold">{taka(inv.fee_amount)}</dd>
        {inv.paid_at && (
          <>
            <dt className="text-gray-600">{t('invoice.paidAt')}</dt>
            <dd>{fmtTime(inv.paid_at)}</dd>
          </>
        )}
      </dl>
      {children}
    </li>
  )
}

export function Invoices() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [rows, setRows] = useState<Invoice[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const fail = (e: unknown) => setError(e instanceof ApiError ? e.code : 'unknown')

  useEffect(() => {
    if (user) api.myInvoices().then(setRows, fail)
  }, [user])

  if (!user) return <Navigate to="/login" replace />
  return (
    <div className="space-y-4">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('invoice.title')}</h2>
      <p className="text-sm text-gray-600">{t('invoice.help')}</p>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {!rows && !error && <p className="text-gray-500">{t('loading')}</p>}
      {rows?.length === 0 && <p className="text-gray-500">{t('invoice.empty')}</p>}
      <ul className="space-y-3">
        {rows?.map((inv) => (
          <InvoiceRow key={inv.month} inv={inv}>
            <button
              type="button"
              className={outlineBtn}
              onClick={() =>
                api
                  .myInvoiceCsv(inv.month)
                  .then((b) => saveFile(b, `udbritto-${inv.month}.csv`), fail)
              }
            >
              {t('invoice.csv')}
            </button>
          </InvoiceRow>
        ))}
      </ul>
    </div>
  )
}

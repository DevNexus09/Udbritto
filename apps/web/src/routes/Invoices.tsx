import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, saveFile, type Invoice, type InvoiceStatus } from '../api/client'
import { useAuth } from '../auth'
import { fmtTime, monthName, num, taka } from '../i18n'
import { errorBox, outlineBtn } from '../ui'

const STATUS_CLS: Record<InvoiceStatus, string> = {
  open: 'bg-gray-100 text-gray-800',
  issued: 'bg-amber-50 text-amber-900',
  paid: 'bg-green-50 text-green-900',
  void: 'bg-gray-100 text-gray-500 line-through',
}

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
        <span className="flex gap-1">
          {inv.overdue && (
            <span className="rounded-full bg-red-50 px-3 py-1 text-sm font-medium text-red-800">
              {t('invoice.overdue')}
            </span>
          )}
          <span className={`rounded-full px-3 py-1 text-sm ${STATUS_CLS[inv.status]}`}>
            {t(`invoice.status_${inv.status}`)}
          </span>
        </span>
      </div>
      <dl className="grid grid-cols-2 gap-1 text-sm">
        <dt className="text-gray-600">{t('invoice.orders')}</dt>
        <dd>{num(inv.orders)}</dd>
        <dt className="text-gray-600">{t('invoice.foodValue')}</dt>
        <dd>{taka(inv.food_value)}</dd>
        <dt className="text-gray-600">{t('invoice.fee')}</dt>
        <dd className="font-semibold">{taka(inv.fee_amount)}</dd>
        {inv.issued_at && (
          <>
            <dt className="text-gray-600">{t('invoice.issuedAt')}</dt>
            <dd>{fmtTime(inv.issued_at)}</dd>
          </>
        )}
        {inv.paid_at && (
          <>
            <dt className="text-gray-600">{t('invoice.paidAt')}</dt>
            <dd>{fmtTime(inv.paid_at)}</dd>
          </>
        )}
        {inv.paid_ref && (
          <>
            <dt className="text-gray-600">{t('invoice.paidRef')}</dt>
            <dd>{inv.paid_ref}</dd>
          </>
        )}
        {inv.voided_reason && (
          <>
            <dt className="text-gray-600">{t('invoice.voidedReason')}</dt>
            <dd>{inv.voided_reason}</dd>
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

import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, saveFile, type Invoice } from '../api/client'
import { useAuth } from '../auth'
import { errorBox, input, outlineBtn } from '../ui'
import { InvoiceRow } from './Invoices'

// Dhaka month, matching how the API files ledger rows.
const thisMonth = () => new Date(Date.now() + 6 * 3_600_000).toISOString().slice(0, 7)

export function AdminInvoices() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [month, setMonth] = useState(thisMonth)
  const [rows, setRows] = useState<Invoice[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fail = (e: unknown) => setError(e instanceof ApiError ? e.code : 'unknown')

  const load = useCallback(() => {
    if (/^\d{4}-\d{2}$/.test(month)) api.adminInvoices(month).then(setRows, fail)
  }, [month])
  useEffect(load, [load])

  async function paid(inv: Invoice) {
    setBusy(true)
    try {
      await api.markInvoicePaid(inv.org_id, inv.month)
      load()
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  if (!user) return <Navigate to="/login" replace />
  return (
    <div className="space-y-4">
      <Link
        to="/admin"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">
        {t('invoice.adminTitle')}
      </h2>
      <label className="block space-y-1">
        <span>{t('invoice.month')}</span>
        <input
          type="month"
          className={input}
          value={month}
          onChange={(e) => {
            setMonth(e.target.value)
            setRows(null)
            setError(null)
          }}
        />
      </label>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {rows?.length === 0 && <p className="text-gray-500">{t('invoice.empty')}</p>}
      <ul className="space-y-3">
        {rows?.map((inv) => (
          <InvoiceRow key={inv.org_id} inv={inv} title={inv.org_name_bn}>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className={outlineBtn}
                onClick={() =>
                  api
                    .adminInvoiceCsv(inv.org_id, inv.month)
                    .then((b) => saveFile(b, `udbritto-${inv.month}-${inv.org_id}.csv`), fail)
                }
              >
                {t('invoice.csv')}
              </button>
              {!inv.paid && (
                <button
                  type="button"
                  disabled={busy}
                  className="rounded-xl bg-green-700 px-4 py-3 font-semibold text-white disabled:opacity-60"
                  onClick={() => void paid(inv)}
                >
                  {t('invoice.markPaid')}
                </button>
              )}
            </div>
          </InvoiceRow>
        ))}
      </ul>
    </div>
  )
}

import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router'
import { api, ApiError, type AdminUser } from '../api/client'
import { useAuth } from '../auth'
import { digits, fmtTime } from '../i18n'
import { usePaged } from '../paged'
import { errorBox, input, outlineBtn } from '../ui'

const smallBtn =
  'rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium hover:border-green-700 disabled:opacity-60'

/** PLAN AD1: find a user; suspend, send a reset link, promote or demote. Each action audited. */
export function AdminUsers() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [draft, setDraft] = useState('')
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [actError, setActError] = useState<string | null>(null)
  const load = useCallback((cursor?: string | null) => api.adminUsers(q, cursor), [q])
  const { items: users, setItems, error, reload, more, hasMore } = usePaged(load)
  useEffect(() => {
    setItems(null)
    void reload()
  }, [reload, setItems])

  if (!user) return <Navigate to="/login" replace />

  async function act(u: AdminUser, call: () => Promise<unknown>, done: string) {
    setBusy(u.id)
    setActError(null)
    setNotice(null)
    try {
      await call()
      setNotice(t(done, { name: u.username }))
      await reload()
    } catch (e) {
      setActError(e instanceof ApiError ? e.code : 'unknown')
    } finally {
      setBusy(null)
    }
  }
  function suspend(u: AdminUser) {
    const reason = window.prompt(t('adminUsers.suspendReason', { name: u.username }))?.trim()
    if (!reason) return // shortcut: native prompt; a sheet if admins ask
    void act(u, () => api.adminSuspendUser(u.id, reason), 'adminUsers.suspended')
  }
  const confirmed = (key: string, u: AdminUser) => window.confirm(t(key, { name: u.username }))

  const search = (e: FormEvent) => {
    e.preventDefault()
    setQ(draft.trim())
  }
  const err = actError ?? error
  return (
    <div className="space-y-4">
      <Link
        to="/admin"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">
        {t('adminUsers.title')}
      </h2>
      <form role="search" onSubmit={search} className="flex gap-2">
        <input
          className={input}
          type="search"
          aria-label={t('adminUsers.search')}
          placeholder={t('adminUsers.search')}
          maxLength={100}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <button type="submit" className="rounded-xl bg-green-700 px-4 font-semibold text-white">
          {t('admin.search')}
        </button>
      </form>
      {err && (
        <p role="alert" className={errorBox}>
          {t(`errors.${err}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {notice && (
        <p role="status" className="rounded-xl bg-green-50 p-3 text-green-900">
          {notice}
        </p>
      )}
      {!users && !error && <p className="text-gray-500">{t('loading')}</p>}
      {users?.length === 0 && <p className="text-gray-500">{t('admin.empty')}</p>}
      <ul className="space-y-2">
        {users?.map((u) => (
          <li
            key={u.id}
            className="space-y-2 rounded-xl border border-gray-200 bg-white px-4 py-3 shadow-sm"
          >
            <div>
              <p className="font-semibold">
                {u.first_name} {u.last_name}{' '}
                <span className="font-normal text-gray-600">@{u.username}</span>
                {u.is_admin && (
                  <span className="ml-2 rounded-full bg-green-50 px-2 py-0.5 text-xs text-green-900">
                    {t('adminUsers.admin')}
                  </span>
                )}
              </p>
              <p className="text-sm text-gray-600">
                {u.email}
                {u.phone && ` · ${digits(u.phone)}`}
                {u.org_id && (
                  <>
                    {' · '}
                    <Link to={`/admin/orgs/${u.org_id}`} className="underline">
                      {u.org_name_bn}
                    </Link>
                  </>
                )}
              </p>
              {u.deleted_at && <p className="text-sm text-gray-600">{t('adminUsers.deleted')}</p>}
              {u.suspended_at && (
                <p className="text-sm text-red-800">
                  {t('adminUsers.suspendedSince', {
                    time: fmtTime(u.suspended_at),
                    reason: u.suspend_reason,
                  })}
                </p>
              )}
            </div>
            {!u.deleted_at && (
              <div className="flex flex-wrap gap-2">
                {u.suspended_at ? (
                  <button
                    type="button"
                    disabled={busy === u.id}
                    className={smallBtn}
                    onClick={() =>
                      confirmed('adminUsers.confirmUnsuspend', u) &&
                      void act(u, () => api.adminUnsuspendUser(u.id), 'adminUsers.unsuspended')
                    }
                  >
                    {t('adminUsers.unsuspend')}
                  </button>
                ) : (
                  !u.is_admin && (
                    <button
                      type="button"
                      disabled={busy === u.id}
                      className={`${smallBtn} text-red-800`}
                      onClick={() => suspend(u)}
                    >
                      {t('adminUsers.suspend')}
                    </button>
                  )
                )}
                <button
                  type="button"
                  disabled={busy === u.id}
                  className={smallBtn}
                  onClick={() =>
                    confirmed('adminUsers.confirmReset', u) &&
                    void act(u, () => api.adminResetPassword(u.id), 'adminUsers.resetSent')
                  }
                >
                  {t('adminUsers.reset')}
                </button>
                <button
                  type="button"
                  disabled={busy === u.id || u.id === user.id}
                  className={smallBtn}
                  onClick={() =>
                    confirmed(u.is_admin ? 'adminUsers.confirmDemote' : 'adminUsers.confirmPromote', u) &&
                    void act(u, () => api.adminSetAdmin(u.id, !u.is_admin), 'adminUsers.roleChanged')
                  }
                >
                  {t(u.is_admin ? 'adminUsers.demote' : 'adminUsers.promote')}
                </button>
                <Link to={`/admin/audit?entity=${u.id}`} className={smallBtn}>
                  {t('audit.title')}
                </Link>
              </div>
            )}
          </li>
        ))}
      </ul>
      {hasMore && (
        <button type="button" onClick={() => void more()} className={outlineBtn}>
          {t('showMore')}
        </button>
      )}
    </div>
  )
}

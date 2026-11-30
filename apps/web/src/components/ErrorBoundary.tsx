import { Component, type ErrorInfo, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { errorBox, primaryBtn } from '../ui'

const RELOADED_AT = 'chunk-reload-at'

// A deploy replaced the hashed chunks this tab still points at.
const isChunkError = (e: unknown) =>
  e instanceof Error &&
  /dynamically imported module|Importing a module script failed|Loading chunk|error loading dynamically/i.test(
    e.message,
  )

function Fallback() {
  const { t } = useTranslation()
  return (
    <div role="alert" className={`${errorBox} space-y-3`}>
      <p>{t('crash.title')}</p>
      <button type="button" className={primaryBtn} onClick={() => location.reload()}>
        {t('crash.reload')}
      </button>
    </div>
  )
}

/** Catches render errors below it: reports to Sentry (when configured) and shows a reload
 * button. A stale-chunk error after a deploy reloads the page once by itself. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    if (isChunkError(error)) {
      const last = Number(sessionStorage.getItem(RELOADED_AT) ?? 0)
      if (Date.now() - last > 30_000) {
        sessionStorage.setItem(RELOADED_AT, String(Date.now()))
        location.reload()
        return
      }
    }
    void import('@sentry/browser').then((S) =>
      S.captureException(error, { extra: { componentStack: info.componentStack } }),
    )
  }

  render() {
    return this.state.failed ? <Fallback /> : this.props.children
  }
}

export function NotFound() {
  const { t } = useTranslation()
  return (
    <div className="space-y-3">
      <h2 className="text-xl font-semibold text-gray-900">{t('notFound.title')}</h2>
      <Link to="/" className="font-semibold text-green-800 underline">
        {t('notFound.home')}
      </Link>
    </div>
  )
}

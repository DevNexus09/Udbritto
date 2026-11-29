import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './i18n'
import './index.css'

// Error reporting only when configured; the SDK loads in its own chunk, after first paint.
const dsn = import.meta.env.VITE_SENTRY_DSN as string | undefined
if (dsn)
  void import('@sentry/browser').then(
    (S) => S.init({ dsn, environment: import.meta.env.MODE }), // PII is off by default
  )

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

import { lazy, Suspense, useEffect, useRef, useState, type ComponentType } from 'react'
import { useTranslation } from 'react-i18next'
import { BrowserRouter, Route, Routes, useLocation } from 'react-router'
import { AuthProvider, useAuth } from './auth'
import type { Turn } from './components/AssistantChat'
import { ErrorBoundary, NotFound } from './components/ErrorBoundary'
import { OfflineBanner } from './components/OfflineBanner'
import { ReliefBanner } from './components/ReliefBanner'
import { UpdatePrompt } from './components/UpdatePrompt'
import { VerifyEmailBanner } from './components/VerifyEmailBanner'
import { AppLayout } from './layout'
import { Home } from './routes/Home'
import { Login } from './routes/Login'

// Code-split every other page: Onboarding and ListingEditor pull in MapLibre, which
// must stay out of the first load to keep browse interactive on 3G.
const page = <K extends string>(load: () => Promise<Record<K, ComponentType>>, name: K) =>
  lazy(() => load().then((m) => ({ default: m[name] })))
const Admin = page(() => import('./routes/Admin'), 'Admin')
const AdminOrg = page(() => import('./routes/AdminOrg'), 'AdminOrg')
const AdminDisputes = page(() => import('./routes/AdminDisputes'), 'AdminDisputes')
const loadBrowse = () => import('./routes/Browse')
const Browse = page(loadBrowse, 'Browse')
// Phones open Browse most: fetch its chunk alongside the session refresh that gates rendering,
// not after it (one round trip less on 3G; Lighthouse CI target).
if (location.pathname === '/browse') void loadBrowse()
const ListingEditor = page(() => import('./routes/ListingEditor'), 'ListingEditor')
const MyListings = page(() => import('./routes/MyListings'), 'MyListings')
const EventEditor = page(() => import('./routes/EventEditor'), 'EventEditor')
const Needs = page(() => import('./routes/Needs'), 'Needs')
const NeedsNear = page(() => import('./routes/NeedsNear'), 'NeedsNear')
const OrderDetail = page(() => import('./routes/OrderDetail'), 'OrderDetail')
const Orders = page(() => import('./routes/Orders'), 'Orders')
const Notifications = page(() => import('./routes/Notifications'), 'Notifications')
const Onboarding = page(() => import('./routes/Onboarding'), 'Onboarding')
const Invoices = page(() => import('./routes/Invoices'), 'Invoices')
const AdminInvoices = page(() => import('./routes/AdminInvoices'), 'AdminInvoices')
const AdminMetrics = page(() => import('./routes/AdminMetrics'), 'AdminMetrics')
const AdminUsers = page(() => import('./routes/AdminUsers'), 'AdminUsers')
const AdminAudit = page(() => import('./routes/AdminAudit'), 'AdminAudit')
const AdminRelief = page(() => import('./routes/AdminRelief'), 'AdminRelief')
const Impact = page(() => import('./routes/Impact'), 'Impact')
const Account = page(() => import('./routes/Account'), 'Account')
const Signup = page(() => import('./routes/Signup'), 'Signup')
const ForgotPassword = page(() => import('./routes/ForgotPassword'), 'ForgotPassword')
const ResetPassword = page(() => import('./routes/ResetPassword'), 'ResetPassword')
const VerifyEmail = page(() => import('./routes/VerifyEmail'), 'VerifyEmail')
const Privacy = page(() => import('./routes/Legal'), 'Privacy')
const Terms = page(() => import('./routes/Legal'), 'Terms')
const AssistantChat = lazy(() =>
  import('./components/AssistantChat').then((m) => ({
    default: m.AssistantChat,
  })),
)

// Floating on every page for signed-in users; the chat code loads on the first tap.
// History lives here so it survives closing the dialog; Shell keys this by user, so a logout
// or a different login starts empty.
function Assistant() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [open, setOpen] = useState(false)
  const history = useState<Turn[]>([])
  const btn = useRef<HTMLButtonElement>(null)
  const wasOpen = useRef(false)
  useEffect(() => {
    if (!open && wasOpen.current) btn.current?.focus() // focus back where it came from
    wasOpen.current = open
  }, [open])
  if (!user) return null
  return open ? (
    <Suspense fallback={null}>
      <AssistantChat close={() => setOpen(false)} history={history} />
    </Suspense>
  ) : (
    <button
      ref={btn}
      type="button"
      onClick={() => setOpen(true)}
      className="fixed right-4 bottom-[calc(6rem+env(safe-area-inset-bottom))] z-40 rounded-full bg-green-900 px-5 py-3 text-base font-semibold text-green-50 shadow-lift ring-1 ring-green-400/30 transition hover:bg-green-800 lg:right-8 lg:bottom-8"
    >
      {t('chat.open')}
    </button>
  )
}

function Shell() {
  const { t } = useTranslation()
  const { ready, user } = useAuth()
  const { pathname } = useLocation()
  return (
    <AppLayout>
      <OfflineBanner />
      {ready && <ReliefBanner />}
      {ready && <VerifyEmailBanner />}
      {ready ? (
        // Keyed by path: a crashed page recovers when the user navigates away.
        <ErrorBoundary key={pathname}>
          <Suspense fallback={<p className="text-gray-500">{t('loading')}</p>}>
            <Routes>
              <Route path="/" element={<Home />} />
              <Route path="/login" element={<Login />} />
              <Route path="/signup" element={<Signup />} />
              <Route path="/forgot" element={<ForgotPassword />} />
              <Route path="/reset" element={<ResetPassword />} />
              <Route path="/verify" element={<VerifyEmail />} />
              <Route path="/onboarding" element={<Onboarding />} />
              <Route path="/admin" element={<Admin />} />
              <Route path="/admin/orgs/:id" element={<AdminOrg />} />
              <Route path="/browse" element={<Browse />} />
              <Route path="/listings/mine" element={<MyListings />} />
              <Route path="/listings/new" element={<ListingEditor />} />
              <Route path="/listings/:id/edit" element={<ListingEditor />} />
              <Route path="/events/new" element={<EventEditor />} />
              <Route path="/needs" element={<Needs />} />
              <Route path="/needs/near" element={<NeedsNear />} />
              <Route path="/orders" element={<Orders />} />
              <Route path="/orders/:id" element={<OrderDetail />} />
              <Route path="/admin/disputes" element={<AdminDisputes />} />
              <Route path="/notifications" element={<Notifications />} />
              <Route path="/invoices" element={<Invoices />} />
              <Route path="/impact" element={<Impact />} />
              <Route path="/account" element={<Account />} />
              <Route path="/privacy" element={<Privacy />} />
              <Route path="/terms" element={<Terms />} />
              <Route path="/admin/invoices" element={<AdminInvoices />} />
              <Route path="/admin/metrics" element={<AdminMetrics />} />
              <Route path="/admin/users" element={<AdminUsers />} />
              <Route path="/admin/audit" element={<AdminAudit />} />
              <Route path="/admin/relief" element={<AdminRelief />} />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </Suspense>
        </ErrorBoundary>
      ) : (
        <p className="text-gray-500">{t('loading')}</p>
      )}
      {ready && <Assistant key={user?.id ?? ''} />}
      <UpdatePrompt />
    </AppLayout>
  )
}

export default function App() {
  return (
    <ErrorBoundary>
      <BrowserRouter>
        <AuthProvider>
          <Shell />
        </AuthProvider>
      </BrowserRouter>
    </ErrorBoundary>
  )
}

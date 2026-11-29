import { lazy, Suspense, type ComponentType } from 'react'
import { useTranslation } from 'react-i18next'
import { BrowserRouter, Route, Routes } from 'react-router'
import { AuthProvider, useAuth } from './auth'
import { LangToggle } from './LangToggle'
import { Home } from './routes/Home'
import { Login } from './routes/Login'

// Code-split every other page: Onboarding and ListingEditor pull in MapLibre, which
// must stay out of the first load to keep browse interactive on 3G.
const page = <K extends string>(load: () => Promise<Record<K, ComponentType>>, name: K) =>
  lazy(() => load().then((m) => ({ default: m[name] })))
const Admin = page(() => import('./routes/Admin'), 'Admin')
const AdminOrg = page(() => import('./routes/AdminOrg'), 'AdminOrg')
const AdminDisputes = page(() => import('./routes/AdminDisputes'), 'AdminDisputes')
const Browse = page(() => import('./routes/Browse'), 'Browse')
const ListingEditor = page(() => import('./routes/ListingEditor'), 'ListingEditor')
const MyListings = page(() => import('./routes/MyListings'), 'MyListings')
const Needs = page(() => import('./routes/Needs'), 'Needs')
const NeedsNear = page(() => import('./routes/NeedsNear'), 'NeedsNear')
const OrderDetail = page(() => import('./routes/OrderDetail'), 'OrderDetail')
const Orders = page(() => import('./routes/Orders'), 'Orders')
const Onboarding = page(() => import('./routes/Onboarding'), 'Onboarding')

function Shell() {
  const { t } = useTranslation()
  const { ready } = useAuth()
  return (
    <div className="mx-auto min-h-dvh max-w-md bg-white px-4 py-6">
      <header className="mb-8 flex items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold text-green-800">{t('appName')}</h1>
          <p className="text-sm text-gray-600">{t('tagline')}</p>
        </div>
        <LangToggle />
      </header>
      <main>
        {ready ? (
          <Suspense fallback={<p className="text-gray-500">{t('loading')}</p>}>
            <Routes>
              <Route path="/" element={<Home />} />
              <Route path="/login" element={<Login />} />
              <Route path="/onboarding" element={<Onboarding />} />
              <Route path="/admin" element={<Admin />} />
              <Route path="/admin/orgs/:id" element={<AdminOrg />} />
              <Route path="/browse" element={<Browse />} />
              <Route path="/listings/mine" element={<MyListings />} />
              <Route path="/listings/new" element={<ListingEditor />} />
              <Route path="/listings/:id/edit" element={<ListingEditor />} />
              <Route path="/needs" element={<Needs />} />
              <Route path="/needs/near" element={<NeedsNear />} />
              <Route path="/orders" element={<Orders />} />
              <Route path="/orders/:id" element={<OrderDetail />} />
              <Route path="/admin/disputes" element={<AdminDisputes />} />
            </Routes>
          </Suspense>
        ) : (
          <p className="text-gray-500">{t('loading')}</p>
        )}
      </main>
    </div>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Shell />
      </AuthProvider>
    </BrowserRouter>
  )
}

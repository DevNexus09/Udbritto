import { useTranslation } from 'react-i18next'
import { BrowserRouter, Route, Routes } from 'react-router'
import { AuthProvider, useAuth } from './auth'
import { LangToggle } from './LangToggle'
import { Admin } from './routes/Admin'
import { AdminOrg } from './routes/AdminOrg'
import { Browse } from './routes/Browse'
import { Home } from './routes/Home'
import { ListingEditor } from './routes/ListingEditor'
import { Login } from './routes/Login'
import { MyListings } from './routes/MyListings'
import { Onboarding } from './routes/Onboarding'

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
          </Routes>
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

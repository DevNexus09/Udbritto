import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, NavLink, useLocation } from 'react-router'
import { api, type Me } from './api/client'
import { useAuth } from './auth'
import { Bell } from './components/Bell'
import { digits } from './i18n'
import { LangToggle } from './LangToggle'
import { Icon, type IconName } from './components/Icon'
import { card } from './ui'

export type NavItem = { to: string; label: string; icon: IconName }

// Same gating rules the old Home buttons used, so nobody sees a page they can't use.
export function navItems(me: Me | null, t: (k: string) => string) {
  const org = me?.org
  const approved = org?.verification_status === 'approved'
  const donor = approved && org?.type === 'restaurant'
  const main: NavItem[] = [
    { to: '/', label: t('nav.home'), icon: 'home' },
    { to: '/browse', label: t('browse.title'), icon: 'search' },
    ...(donor ? [{ to: '/listings/mine', label: t('listing.mine'), icon: 'tag' as const }] : []),
    ...(approved ? [{ to: '/orders', label: t('order.mine'), icon: 'truck' as const }] : []),
    ...(approved ? [{ to: '/needs', label: t('need.title'), icon: 'clipboard' as const }] : []),
    ...(donor ? [{ to: '/needs/near', label: t('need.near'), icon: 'pin' as const }] : []),
    ...(donor ? [{ to: '/invoices', label: t('invoice.title'), icon: 'receipt' as const }] : []),
    { to: '/impact', label: t('impact.title'), icon: 'chart' },
    { to: '/notifications', label: t('notif.title'), icon: 'bell' },
  ]
  const admin: NavItem[] = me?.is_admin
    ? [
        { to: '/admin', label: t('admin.title'), icon: 'shield' },
        { to: '/admin/disputes', label: t('admin.disputes'), icon: 'scale' },
        { to: '/admin/invoices', label: t('invoice.title'), icon: 'receipt' },
        { to: '/admin/metrics', label: t('metrics.title'), icon: 'chart' },
      ]
    : []
  return { main, admin }
}

// Shell and Home both need the org; Home reloads its own copy after doc uploads.
function useMe() {
  const { user } = useAuth()
  const [me, setMe] = useState<Me | null>(null)
  useEffect(() => {
    if (!user) return
    api.myOrg().then(setMe, () => setMe(null))
  }, [user])
  return user ? me : null
}

const linkCls = ({ isActive }: { isActive: boolean }) =>
  `flex items-center gap-3 rounded-lg px-3 py-2 text-[15px] transition-colors ${
    isActive
      ? 'bg-green-50 font-semibold text-green-800'
      : 'text-gray-700 hover:bg-gray-100 hover:text-gray-900'
  }`

function Brand() {
  const { t } = useTranslation()
  return (
    <Link to="/" className="flex items-center gap-3">
      <img src="/favicon.svg" alt="" className="size-9 rounded-lg" />
      <span className="leading-tight">
        <span className="block text-lg font-semibold text-green-800">{t('appName')}</span>
        <span className="block max-w-44 truncate text-xs text-gray-500">{t('tagline')}</span>
      </span>
    </Link>
  )
}

function SideNav({ me, onNavigate }: { me: Me | null; onNavigate?: () => void }) {
  const { t } = useTranslation()
  const { user, logout } = useAuth()
  const { main, admin } = navItems(me, t)
  const item = (n: NavItem) => (
    <li key={n.to}>
      <NavLink to={n.to} end className={linkCls} onClick={onNavigate}>
        <Icon name={n.icon} />
        <span className="truncate">{n.label}</span>
      </NavLink>
    </li>
  )
  return (
    <div className="flex h-full flex-col">
      <div className="px-5 py-5">
        <Brand />
      </div>
      <nav className="flex-1 space-y-6 overflow-y-auto px-3 pb-4">
        <ul className="space-y-1">{main.map(item)}</ul>
        {admin.length > 0 && (
          <div>
            <p className="px-3 pb-2 text-xs font-semibold tracking-wide text-gray-400 uppercase">
              {t('nav.adminSection')}
            </p>
            <ul className="space-y-1">{admin.map(item)}</ul>
          </div>
        )}
      </nav>
      <div className="space-y-1 border-t border-gray-200 px-3 py-4">
        {me?.org && (
          <p className="truncate px-3 pb-2 text-sm font-semibold text-gray-900">{me.org.name_bn}</p>
        )}
        <NavLink to="/account" className={linkCls} onClick={onNavigate}>
          <Icon name="user" />
          <span className="truncate">{user ? digits(user.phone) : t('account.title')}</span>
        </NavLink>
        <button
          type="button"
          onClick={() => void logout()}
          className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-[15px] text-gray-700 hover:bg-red-50 hover:text-red-700"
        >
          <Icon name="logout" />
          {t('home.logout')}
        </button>
        <div className="flex gap-3 px-3 pt-2 text-xs text-gray-400">
          <Link to="/privacy" onClick={onNavigate} className="hover:text-gray-600">
            {t('nav.privacy')}
          </Link>
          <Link to="/terms" onClick={onNavigate} className="hover:text-gray-600">
            {t('nav.terms')}
          </Link>
        </div>
      </div>
    </div>
  )
}

function pageTitle(pathname: string, me: Me | null, t: (k: string) => string) {
  const { main, admin } = navItems(me, t)
  const hit = [...main, ...admin, { to: '/account', label: t('account.title') }]
    .filter((n) => n.to === pathname || (n.to !== '/' && pathname.startsWith(n.to + '/')))
    .sort((a, b) => b.to.length - a.to.length)[0]
  return hit?.label ?? t('appName')
}

// Desktop (lg+): fixed sidebar + sticky top bar. Phones and the installed PWA:
// compact top bar, bottom tab bar, and the full nav in a slide-in drawer.
export function AppLayout({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { pathname } = useLocation()
  const me = useMe()
  const [drawer, setDrawer] = useState(false)

  if (!user) {
    return (
      <div className="flex min-h-dvh flex-col bg-gradient-to-br from-green-50 via-white to-emerald-50">
        <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-6 py-5">
          <Brand />
          <LangToggle />
        </header>
        <main className="flex flex-1 items-start justify-center px-4 pt-6 pb-16 sm:pt-16">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl ring-1 ring-gray-200 sm:p-8">
            {children}
          </div>
        </main>
      </div>
    )
  }

  const { main } = navItems(me, t)
  const tabs = main.filter((n) => ['/', '/browse', '/orders', '/notifications'].includes(n.to))

  return (
    <div className="min-h-dvh bg-gray-50">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 border-r border-gray-200 bg-white lg:block">
        <SideNav me={me} />
      </aside>

      {drawer && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true">
          <button
            type="button"
            aria-label={t('chat.close')}
            className="absolute inset-0 bg-gray-900/40"
            onClick={() => setDrawer(false)}
          />
          <aside className="absolute inset-y-0 left-0 w-72 max-w-[85vw] bg-white shadow-xl">
            <SideNav me={me} onNavigate={() => setDrawer(false)} />
          </aside>
        </div>
      )}

      <div className="lg:pl-64">
        <header className="sticky top-0 z-20 border-b border-gray-200 bg-white/90 backdrop-blur">
          <div className="mx-auto flex h-16 max-w-6xl items-center gap-3 px-4 lg:px-8">
            <button
              type="button"
              aria-label={t('nav.menu')}
              onClick={() => setDrawer(true)}
              className="-ml-1 rounded-lg p-2 text-gray-700 hover:bg-gray-100 lg:hidden"
            >
              <Icon name="menu" className="size-6" />
            </button>
            <h1 className="flex-1 truncate text-lg font-semibold text-gray-900 lg:text-xl">
              {pageTitle(pathname, me, t)}
            </h1>
            <Bell />
            <LangToggle />
          </div>
        </header>

        <main className="mx-auto max-w-6xl px-4 pt-5 pb-28 lg:px-8 lg:pt-8 lg:pb-12">
          {/* Home is a dashboard of its own cards; every other page sits on one panel. */}
          {pathname === '/' ? children : <div className={card}>{children}</div>}
        </main>
      </div>

      <nav className="fixed inset-x-0 bottom-0 z-30 border-t border-gray-200 bg-white pb-[env(safe-area-inset-bottom)] lg:hidden">
        <ul className="flex">
          {tabs.map((n) => (
            <li key={n.to} className="flex-1">
              <NavLink
                to={n.to}
                end
                className={({ isActive }) =>
                  `flex flex-col items-center gap-0.5 py-2 text-[11px] ${isActive ? 'text-green-700' : 'text-gray-500'}`
                }
              >
                <Icon name={n.icon} className="size-6" />
                <span className="max-w-20 truncate">{n.label}</span>
              </NavLink>
            </li>
          ))}
          <li className="flex-1">
            <button
              type="button"
              onClick={() => setDrawer(true)}
              className="flex w-full flex-col items-center gap-0.5 py-2 text-[11px] text-gray-500"
            >
              <Icon name="menu" className="size-6" />
              {t('nav.menu')}
            </button>
          </li>
        </ul>
      </nav>
    </div>
  )
}

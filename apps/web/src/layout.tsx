import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, NavLink, useLocation } from 'react-router'
import { api, type Me } from './api/client'
import { useAuth } from './auth'
import { Bell } from './components/Bell'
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

// Sidebar sits on forest green, so its links use the light end of the palette.
const linkCls = ({ isActive }: { isActive: boolean }) =>
  `group flex items-center gap-3 rounded-full px-4 py-2.5 text-[15px] transition-colors ${
    isActive
      ? 'bg-green-400 font-semibold text-green-950 shadow-[0_6px_20px_-8px_rgb(143_207_106/0.7)]'
      : 'text-green-100/75 hover:bg-white/8 hover:text-white'
  }`

export function Logo({ dark = false }: { dark?: boolean }) {
  return (
    <svg viewBox="0 0 48 48" className="size-10 shrink-0" aria-hidden="true">
      <rect width="48" height="48" rx="14" fill={dark ? '#8FCF6A' : '#2E5D2C'} />
      <path d="M10 25h28a14 14 0 0 1-28 0Z" fill={dark ? '#1B3B1A' : '#F3FBE6'} />
      <path d="M24 9c5.5 4.6 5.8 10.6 0 14.5C18.2 19.6 18.5 13.6 24 9Z" fill={dark ? '#F3FBE6' : '#8FCF6A'} />
    </svg>
  )
}

export function Brand({ dark = false }: { dark?: boolean }) {
  const { t } = useTranslation()
  return (
    <Link to="/" className="flex items-center gap-3 rounded-xl">
      <Logo dark={dark} />
      <span className="leading-tight">
        <span
          className={`block font-display text-xl font-semibold ${dark ? 'text-white' : 'text-green-900'}`}
        >
          {t('appName')}
        </span>
        <span className={`block max-w-44 truncate text-xs ${dark ? 'text-green-200/70' : 'text-gray-600'}`}>
          {t('tagline')}
        </span>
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
    <div className="forest flex h-full flex-col text-white">
      <div className="px-6 pt-6 pb-7">
        <Brand dark />
      </div>
      <nav className="flex-1 space-y-7 overflow-y-auto px-3 pb-4 [scrollbar-color:rgb(255_255_255/0.15)_transparent]">
        <ul className="space-y-1">{main.map(item)}</ul>
        {admin.length > 0 && (
          <div>
            <p className="px-4 pb-2 text-xs font-semibold text-green-300/70">{t('nav.adminSection')}</p>
            <ul className="space-y-1">{admin.map(item)}</ul>
          </div>
        )}
      </nav>
      <div className="m-3 rounded-3xl border border-white/10 bg-white/5 p-2">
        {me?.org && (
          <p className="truncate px-4 pt-2 pb-1 text-sm font-semibold text-white">{me.org.name_bn}</p>
        )}
        <NavLink to="/account" className={linkCls} onClick={onNavigate}>
          <Icon name="user" />
          <span className="truncate">{user ? `@${user.username}` : t('account.title')}</span>
        </NavLink>
        <button
          type="button"
          onClick={() => void logout()}
          className="flex w-full items-center gap-3 rounded-full px-4 py-2.5 text-[15px] text-green-100/75 transition-colors hover:bg-red-500/15 hover:text-red-100"
        >
          <Icon name="logout" />
          {t('home.logout')}
        </button>
        <div className="flex gap-4 px-4 pt-2 pb-1 text-xs text-green-200/60">
          <Link to="/privacy" onClick={onNavigate} className="hover:text-white">
            {t('nav.privacy')}
          </Link>
          <Link to="/terms" onClick={onNavigate} className="hover:text-white">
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

const AUTH_PATHS = ['/login', '/signup', '/forgot', '/reset', '/verify']

// Logged out: "/" is the full-bleed landing page; sign-in pages get a split screen with the
// forest panel; legal pages and 404 sit on a plain card.
function PublicLayout({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const { pathname } = useLocation()
  if (pathname === '/') return <div className="min-h-dvh bg-green-50">{children}</div>

  if (!AUTH_PATHS.includes(pathname)) {
    return (
      <div className="app-backdrop flex min-h-dvh flex-col">
        <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-6 py-5">
          <Brand />
          <LangToggle />
        </header>
        <main className="mx-auto w-full max-w-3xl flex-1 px-4 pb-16">
          <div className={card}>{children}</div>
        </main>
      </div>
    )
  }

  return (
    <div className="flex min-h-dvh bg-green-50 lg:p-3">
      <aside className="forest relative hidden w-[44%] max-w-xl flex-col justify-between overflow-hidden rounded-[2rem] p-10 text-white lg:flex">
        <Brand dark />
        <div className="relative space-y-8">
          <p className="font-display text-4xl leading-[1.15] font-semibold xl:text-5xl">{t('landing.authHeadline')}</p>
          <div className="glass-dark max-w-sm rounded-3xl border p-5">
            <div className="flex items-center gap-3">
              <span className="grid size-10 place-items-center rounded-full bg-green-400 text-green-950">
                <Icon name="truck" />
              </span>
              <div>
                <p className="font-semibold">{t('landing.authCardTitle')}</p>
                <p className="text-sm text-green-100/75">{t('landing.authCardBody')}</p>
              </div>
            </div>
          </div>
        </div>
        <p className="text-sm text-green-200/60">{t('tagline')}</p>
        <div aria-hidden className="absolute -right-24 -bottom-24 size-80 rounded-full bg-green-400/20 blur-3xl" />
      </aside>
      <div className="flex flex-1 flex-col">
        <header className="flex items-center justify-between px-6 py-5 lg:px-10">
          <div className="lg:invisible">
            <Brand />
          </div>
          <LangToggle />
        </header>
        <main className="flex flex-1 items-start justify-center px-5 pt-4 pb-16 sm:pt-10 lg:items-center lg:pt-0">
          <div className="rise w-full max-w-md">{children}</div>
        </main>
      </div>
    </div>
  )
}

// Desktop (lg+): fixed forest sidebar + glass top bar. Phones and the installed PWA:
// compact glass top bar, floating glass tab bar, and the full nav in a slide-in drawer.
export function AppLayout({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { pathname } = useLocation()
  const me = useMe()
  const [drawer, setDrawer] = useState(false)

  if (!user) return <PublicLayout>{children}</PublicLayout>

  const { main } = navItems(me, t)
  const tabs = main.filter((n) => ['/', '/browse', '/orders', '/notifications'].includes(n.to))

  return (
    <div className="app-backdrop min-h-dvh">
      <aside className="fixed inset-y-3 left-3 z-30 hidden w-64 overflow-hidden rounded-[1.75rem] shadow-lift lg:block">
        <SideNav me={me} />
      </aside>

      {drawer && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true">
          <button
            type="button"
            aria-label={t('chat.close')}
            className="absolute inset-0 bg-green-950/40 backdrop-blur-sm"
            onClick={() => setDrawer(false)}
          />
          <aside className="rise absolute inset-y-2 left-2 w-72 max-w-[85vw] overflow-hidden rounded-[1.75rem] shadow-lift">
            <SideNav me={me} onNavigate={() => setDrawer(false)} />
          </aside>
        </div>
      )}

      <div className="lg:pl-[17.5rem]">
        <header className="glass sticky top-0 z-20 border-b lg:top-3 lg:mx-3 lg:mt-3 lg:rounded-full lg:border lg:shadow-soft">
          <div className="mx-auto flex h-16 max-w-6xl items-center gap-2 px-4 lg:px-6">
            <button
              type="button"
              aria-label={t('nav.menu')}
              onClick={() => setDrawer(true)}
              className="-ml-1 rounded-full p-2 text-gray-700 hover:bg-white/70 lg:hidden"
            >
              <Icon name="menu" className="size-6" />
            </button>
            <h1 className="flex-1 truncate text-lg font-semibold text-green-900 lg:text-xl">
              {pageTitle(pathname, me, t)}
            </h1>
            <Bell />
            <LangToggle />
          </div>
        </header>

        <main className="mx-auto max-w-6xl px-4 pt-5 pb-32 lg:px-8 lg:pt-8 lg:pb-12">
          {/* Home is a dashboard of its own cards; every other page sits on one panel. */}
          {pathname === '/' ? children : <div className={card}>{children}</div>}
        </main>
      </div>

      <nav className="glass fixed inset-x-3 bottom-[calc(0.75rem+env(safe-area-inset-bottom))] z-30 rounded-full border shadow-lift lg:hidden">
        <ul className="flex p-1.5">
          {tabs.map((n) => (
            <li key={n.to} className="flex-1">
              <NavLink
                to={n.to}
                end
                className={({ isActive }) =>
                  `flex flex-col items-center gap-0.5 rounded-full py-1.5 text-[11px] transition-colors ${
                    isActive ? 'bg-green-900 font-semibold text-green-50' : 'text-gray-600'
                  }`
                }
              >
                <Icon name={n.icon} className="size-5" />
                <span className="max-w-20 truncate">{n.label}</span>
              </NavLink>
            </li>
          ))}
          <li className="flex-1">
            <button
              type="button"
              onClick={() => setDrawer(true)}
              className="flex w-full flex-col items-center gap-0.5 rounded-full py-1.5 text-[11px] text-gray-600"
            >
              <Icon name="menu" className="size-5" />
              {t('nav.menu')}
            </button>
          </li>
        </ul>
      </nav>
    </div>
  )
}

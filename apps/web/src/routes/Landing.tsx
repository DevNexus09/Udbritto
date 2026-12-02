import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { api, type Impact } from '../api/client'
import { Icon } from '../components/Icon'
import { LangToggle } from '../LangToggle'
import { Brand } from '../layout'

const ctaPrimary =
  'inline-flex items-center justify-center gap-2 rounded-full bg-green-400 px-7 py-3.5 text-base font-semibold text-green-950 shadow-[0_10px_30px_-10px_rgb(143_207_106/0.8)] transition hover:bg-green-300 active:translate-y-px'
const ctaGhost =
  'inline-flex items-center justify-center rounded-full border border-white/25 px-7 py-3.5 text-base font-medium text-white transition hover:border-green-300 hover:bg-white/10'

// The order journey, drawn as the stacked pills of the palette: each stage one shade lighter.
const STAGES = [
  { key: 'posted', cls: 'bg-green-900 text-green-50 ring-1 ring-white/10' },
  { key: 'claimed', cls: 'bg-green-700 text-green-50' },
  { key: 'transport', cls: 'bg-green-600 text-white' },
  { key: 'pickup', cls: 'bg-green-400 text-green-950' },
  { key: 'received', cls: 'bg-green-200 text-green-950' },
] as const

function Journey() {
  const { t } = useTranslation()
  return (
    <div className="relative mx-auto w-full max-w-md">
      <ol className="-space-y-4">
        {STAGES.map((s, i) => (
          <li
            key={s.key}
            style={{ animationDelay: `${150 + i * 90}ms` }}
            className={`rise relative flex items-center justify-between rounded-full px-7 py-5 shadow-[0_18px_30px_-18px_rgb(0_0_0/0.6)] ${s.cls}`}
          >
            <span className="font-display text-lg font-semibold">{t(`landing.stage.${s.key}`)}</span>
            {i < STAGES.length - 1 ? (
              <span className="text-sm opacity-70">{t(`landing.stageHint.${s.key}`)}</span>
            ) : (
              <Icon name="check" className="size-6" />
            )}
          </li>
        ))}
      </ol>
      <div className="glass-dark rise relative z-10 mt-3 ml-auto w-64 -rotate-2 rounded-3xl border p-4 text-white shadow-lift [animation-delay:700ms] sm:-mr-6">
        <p className="text-sm text-green-200/80">{t('landing.sample.where')}</p>
        <p className="mt-1 font-display text-lg font-semibold">{t('landing.sample.food')}</p>
        <div className="mt-3 flex items-center justify-between text-sm">
          <span className="rounded-full bg-green-400/20 px-3 py-1 text-green-100">{t('landing.sample.price')}</span>
          <span className="text-green-100/80">{t('landing.sample.time')}</span>
        </div>
      </div>
    </div>
  )
}

function Audience({
  tone,
  title,
  points,
}: {
  tone: 'dark' | 'light'
  title: string
  points: string[]
}) {
  const dark = tone === 'dark'
  return (
    <div
      className={`rounded-[2rem] p-8 sm:p-10 ${dark ? 'bg-green-700 text-white' : 'bg-green-200 text-green-950'}`}
    >
      <h3 className="font-display text-2xl font-semibold sm:text-3xl">{title}</h3>
      <ul className="mt-6 space-y-3">
        {points.map((p) => (
          <li key={p} className="flex gap-3">
            <span
              className={`mt-0.5 grid size-6 shrink-0 place-items-center rounded-full ${dark ? 'bg-green-400 text-green-950' : 'bg-green-900 text-green-50'}`}
            >
              <Icon name="check" className="size-3.5" />
            </span>
            <span className={dark ? 'text-green-50/90' : 'text-green-900'}>{p}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function Landing() {
  const { t, i18n } = useTranslation()
  const [impact, setImpact] = useState<Impact | null>(null)
  useEffect(() => {
    api.impact().then(setImpact, () => setImpact(null))
  }, [])
  const n = (v: number) => Math.round(v).toLocaleString(i18n.language === 'bn' ? 'bn-BD' : 'en-US')
  const list = (k: string) => t(k, { returnObjects: true }) as string[]

  return (
    <div className="text-gray-900">
      <section className="forest relative overflow-hidden rounded-b-[2.5rem] text-white">
        <header className="relative z-10 mx-auto flex max-w-6xl items-center justify-between gap-3 px-5 pt-5 sm:px-8">
          <Brand dark />
          <nav className="flex items-center gap-2 sm:gap-3">
            <LangToggle dark />
            <Link
              to="/login"
              className="hidden rounded-full px-4 py-2 text-sm font-medium text-green-50 hover:bg-white/10 sm:inline-block"
            >
              {t('login.submit')}
            </Link>
          </nav>
        </header>

        <div className="relative z-10 mx-auto grid max-w-6xl items-center gap-16 px-5 pt-16 pb-24 sm:px-8 lg:grid-cols-[1.1fr_1fr] lg:pt-20 lg:pb-32">
          <div className="rise max-w-xl">
            <h1 className="font-display text-[2.6rem] leading-[1.08] font-semibold sm:text-6xl">
              {t('landing.headline')}
            </h1>
            <p className="mt-6 max-w-lg text-lg text-green-100/85">{t('landing.lede')}</p>
            <div className="mt-9 flex flex-col gap-3 sm:flex-row">
              <Link to="/signup" className={ctaPrimary}>
                {t('landing.getStarted')}
                <Icon name="arrow" className="size-5" />
              </Link>
              <Link to="/login" className={ctaGhost}>
                {t('landing.haveAccount')}
              </Link>
            </div>
          </div>
          <Journey />
        </div>
        <div aria-hidden className="absolute top-1/3 -right-40 size-[32rem] rounded-full bg-green-400/15 blur-3xl" />
      </section>

      {impact && impact.meals > 0 && (
        <section className="mx-auto max-w-6xl px-5 pt-16 sm:px-8">
          <p className="max-w-3xl font-display text-2xl leading-snug text-green-900 sm:text-3xl">
            {t('landing.impactLine', { meals: n(impact.meals), kg: n(impact.kg), orgs: n(impact.orgs) })}
          </p>
        </section>
      )}

      <section className="mx-auto grid max-w-6xl gap-12 px-5 py-20 sm:px-8 lg:grid-cols-[1fr_1.4fr] lg:py-28">
        <div>
          <h2 className="font-display text-3xl font-semibold text-green-900 sm:text-4xl">{t('landing.howTitle')}</h2>
          <p className="mt-4 max-w-sm text-gray-600">{t('landing.howLede')}</p>
        </div>
        <ol className="divide-y divide-green-900/10 border-y border-green-900/10">
          {list('landing.steps').map((step, i) => (
            <li key={step} className="flex gap-6 py-6">
              <span className="grid size-11 shrink-0 place-items-center rounded-full bg-green-900 font-display text-lg font-semibold text-green-50">
                {n(i + 1)}
              </span>
              <p className="pt-2 text-lg text-gray-800">{step}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="mx-auto grid max-w-6xl gap-4 px-5 pb-20 sm:px-8 md:grid-cols-2 lg:pb-28">
        <Audience tone="dark" title={t('landing.forDonors')} points={list('landing.donorPoints')} />
        <Audience tone="light" title={t('landing.forReceivers')} points={list('landing.receiverPoints')} />
      </section>

      <section className="px-3 pb-3">
        <div className="forest mx-auto flex max-w-6xl flex-col items-start gap-8 rounded-[2.5rem] px-8 py-14 text-white sm:px-14 md:flex-row md:items-center md:justify-between">
          <h2 className="max-w-lg font-display text-3xl leading-tight font-semibold sm:text-4xl">
            {t('landing.closing')}
          </h2>
          <Link to="/signup" className={ctaPrimary}>
            {t('landing.getStarted')}
            <Icon name="arrow" className="size-5" />
          </Link>
        </div>
        <footer className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-5 py-8 text-sm text-gray-600">
          <span>© {t('appName')}</span>
          <span className="flex gap-5">
            <Link to="/privacy" className="hover:text-green-800">
              {t('nav.privacy')}
            </Link>
            <Link to="/terms" className="hover:text-green-800">
              {t('nav.terms')}
            </Link>
          </span>
        </footer>
      </section>
    </div>
  )
}

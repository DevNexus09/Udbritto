import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { api, ApiError, type Impact as ImpactData } from '../api/client'
import { useAuth } from '../auth'
import { Stat } from '../components/Stat'
import { num, taka } from '../i18n'
import { errorBox } from '../ui'

function Numbers({ d, partners }: { d: ImpactData; partners: string }) {
  const { t } = useTranslation()
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Stat label={t('impact.meals')} value={num(d.meals)} />
      <Stat label={t('impact.kg')} value={num(d.kg)} />
      <Stat label={t('impact.saved')} value={taka(d.taka_saved)} note={t('impact.estimate')} />
      <Stat label={t('impact.co2e')} value={num(d.co2e_kg)} note={t('impact.estimate')} />
      <Stat label={t('impact.orders')} value={num(d.orders)} />
      <Stat label={partners} value={num(d.orgs)} />
    </div>
  )
}

export function Impact() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [mine, setMine] = useState<ImpactData | null>(null)
  const [all, setAll] = useState<ImpactData | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const fail = (e: unknown) => setError(e instanceof ApiError ? e.code : 'unknown')
    api.impact().then(setAll, fail)
    if (user) api.myImpact().then(setMine, fail)
  }, [user])

  return (
    <div className="space-y-5">
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800 lg:hidden"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">{t('impact.title')}</h2>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {mine && (
        <section className="space-y-3">
          <h3 className="font-semibold">{t('impact.mine')}</h3>
          <Numbers d={mine} partners={t('impact.partners')} />
        </section>
      )}
      {all && (
        <section className="space-y-3">
          <h3 className="font-semibold">{t('impact.platform')}</h3>
          <Numbers d={all} partners={t('impact.recipients')} />
        </section>
      )}
      {!all && !error && <p className="text-gray-500">{t('loading')}</p>}
      <p className="text-xs text-gray-500">{t('impact.method')}</p>
    </div>
  )
}

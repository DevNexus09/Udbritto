import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import bn from './locales/bn.json'

void i18n.use(initReactI18next).init({
  resources: { bn: { translation: bn } }, // English loads on demand: most users never need it
  lng: 'bn',
  fallbackLng: 'bn',
  interpolation: { escapeValue: false },
})

export async function setLang(lng: 'bn' | 'en'): Promise<void> {
  if (lng === 'en' && !i18n.hasResourceBundle('en', 'translation'))
    i18n.addResourceBundle('en', 'translation', (await import('./locales/en.json')).default)
  await i18n.changeLanguage(lng)
}

if (localStorage.getItem('lang') === 'en') void setLang('en')

i18n.on('languageChanged', (lng) => {
  localStorage.setItem('lang', lng)
  document.documentElement.lang = lng
})

// Bangla digits in Bangla mode, Latin digits in English mode.
export function digits(s: string): string {
  return i18n.language === 'bn' ? s.replace(/\d/g, (d) => '০১২৩৪৫৬৭৮৯'[Number(d)]) : s
}

export function fmtTime(iso: string): string {
  return new Date(iso).toLocaleString(i18n.language === 'bn' ? 'bn-BD' : 'en-GB', {
    dateStyle: 'medium',
    timeStyle: 'short',
  })
}

// <input type="datetime-local"> works in local time without an offset.
export const toLocal = (iso: string | null | undefined) => {
  if (!iso) return ''
  const d = new Date(iso)
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
}
export const fromLocal = (v: string) => (v ? new Date(v).toISOString() : null)

export const taka = (n: number) => digits(`৳${n.toLocaleString('en-IN')}`)
export const num = (n: number) => digits(n.toLocaleString('en-IN', { maximumFractionDigits: 1 }))
export const pct = (r: number | null) => (r === null ? '—' : digits(`${Math.round(r * 100)}%`))
export const monthName = (m: string, lang: string) =>
  new Date(`${m}-01T00:00:00`).toLocaleDateString(lang === 'bn' ? 'bn-BD' : 'en-GB', {
    year: 'numeric',
    month: 'long',
  })

export default i18n

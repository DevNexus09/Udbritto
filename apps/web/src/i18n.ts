import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import bn from './locales/bn.json'
import en from './locales/en.json'

const saved = localStorage.getItem('lang')

void i18n.use(initReactI18next).init({
  resources: { bn: { translation: bn }, en: { translation: en } },
  lng: saved === 'en' ? 'en' : 'bn',
  fallbackLng: 'bn',
  interpolation: { escapeValue: false },
})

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

export default i18n

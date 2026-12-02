import { useTranslation } from 'react-i18next'
import { setLang } from './i18n'

export function LangToggle({ dark = false }: { dark?: boolean }) {
  const { t, i18n } = useTranslation()
  return (
    <button
      type="button"
      onClick={() => void setLang(i18n.language === 'bn' ? 'en' : 'bn')}
      className={`rounded-full border px-3.5 py-1.5 text-sm font-medium transition-colors ${
        dark
          ? 'border-white/20 text-green-50 hover:border-green-300 hover:bg-white/10'
          : 'border-gray-200 bg-white/60 text-gray-700 hover:border-green-600 hover:text-green-800'
      }`}
    >
      {t('lang.switch')}
    </button>
  )
}

import { useTranslation } from 'react-i18next'
import { setLang } from './i18n'

export function LangToggle() {
  const { t, i18n } = useTranslation()
  return (
    <button
      type="button"
      onClick={() => void setLang(i18n.language === 'bn' ? 'en' : 'bn')}
      className="rounded-full border border-gray-300 px-3 py-1.5 text-sm font-medium text-gray-700 hover:border-green-700 hover:text-green-800"
    >
      {t('lang.switch')}
    </button>
  )
}

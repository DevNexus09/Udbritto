import { useTranslation } from 'react-i18next'

export function LangToggle() {
  const { t, i18n } = useTranslation()
  return (
    <button
      type="button"
      onClick={() => void i18n.changeLanguage(i18n.language === 'bn' ? 'en' : 'bn')}
      className="rounded-lg border border-green-700 px-3 py-1.5 text-sm text-green-800"
    >
      {t('lang.switch')}
    </button>
  )
}

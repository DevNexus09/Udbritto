import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api, ApiError, type AiDraft } from '../api/client'
import { errorBox, input } from '../ui'

// parse_id is absent for drafts handed over by the assistant (they aren't parser calls).
export type Parsed = { parse_id?: number; draft: AiDraft; cap: string | null; clamped: boolean }

// The AI only fills the form; the manager still reviews and publishes it.
export function AiPaste({ onParsed }: { onParsed: (p: Parsed) => void }) {
  const { t } = useTranslation()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function parse() {
    setBusy(true)
    setError(null)
    try {
      onParsed(await api.parseListing(text.trim()))
    } catch (e) {
      setError(e instanceof ApiError ? e.code : 'unknown')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3 rounded-xl bg-green-50 p-4">
      <label className="block space-y-2">
        <span className="font-semibold">{t('ai.title')}</span>
        <textarea
          className={`${input} bg-white`}
          rows={3}
          maxLength={2000}
          placeholder={t('ai.placeholder')}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </label>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      <button
        type="button"
        disabled={busy || text.trim().length < 3}
        onClick={() => void parse()}
        className="w-full rounded-xl border border-green-700 bg-white py-3 text-lg font-semibold text-green-800 disabled:opacity-60"
      >
        {busy ? t('ai.parsing') : t('ai.parse')}
      </button>
    </div>
  )
}

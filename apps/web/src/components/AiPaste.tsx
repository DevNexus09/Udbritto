import { useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api, ApiError, type AiDraft } from '../api/client'
import { speechCtor, startDictation, type DictationError } from '../speech'
import { errorBox, input } from '../ui'
import { Icon } from './Icon'

// parse_id is absent for drafts handed over by the assistant (they aren't parser calls).
export type Parsed = { parse_id?: number; draft: AiDraft; cap: string | null; clamped: boolean }

// The AI only fills the form; the manager still reviews and publishes it.
export function AiPaste({ onParsed }: { onParsed: (p: Parsed) => void }) {
  const { t } = useTranslation()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [voiceError, setVoiceError] = useState<DictationError | null>(null)
  const stopRef = useRef<(() => void) | null>(null)
  const [listening, setListening] = useState(false)
  const id = useId()
  useEffect(() => () => stopRef.current?.(), []) // stop the mic when leaving the page

  function toggleMic() {
    if (stopRef.current) return stopRef.current() // onEnd resets the state
    setVoiceError(null)
    setListening(true)
    stopRef.current = startDictation(
      (said) => setText((prev) => (prev.trim() ? `${prev.trimEnd()} ${said}` : said).slice(0, 2000)),
      setVoiceError,
      () => {
        stopRef.current = null
        setListening(false)
      },
    )
  }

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
      <div className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <label htmlFor={id} className="font-semibold">
            {t('ai.title')}
          </label>
          {speechCtor() && (
            <button
              type="button"
              onClick={toggleMic}
              aria-pressed={listening}
              className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-3 py-1 text-sm font-medium ${
                listening ? 'border-red-600 bg-red-50 text-red-800' : 'border-green-700 bg-white text-green-800'
              }`}
            >
              <Icon name="mic" className="size-4" />
              {t(listening ? 'voice.stop' : 'voice.start')}
            </button>
          )}
        </div>
        <textarea
          id={id}
          className={`${input} bg-white`}
          rows={3}
          maxLength={2000}
          placeholder={t('ai.placeholder')}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </div>
      {voiceError && (
        <p role="alert" className={errorBox}>
          {t(`voice.${voiceError}`)}
        </p>
      )}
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

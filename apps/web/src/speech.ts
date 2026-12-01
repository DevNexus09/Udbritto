// Browser speech-to-text (Web Speech API). Chrome/Edge/Safari only, so callers hide the mic without it.

type Alternative = { transcript: string }
export type SpeechRecognitionLike = {
  lang: string
  interimResults: boolean
  continuous: boolean
  onresult: ((e: { resultIndex: number; results: ArrayLike<ArrayLike<Alternative>> }) => void) | null
  onerror: ((e: { error: string }) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
}
type Ctor = new () => SpeechRecognitionLike

export function speechCtor(w: Window | undefined = globalThis.window): Ctor | undefined {
  const g = w as unknown as { SpeechRecognition?: Ctor; webkitSpeechRecognition?: Ctor } | undefined
  return g?.SpeechRecognition ?? g?.webkitSpeechRecognition
}

/** Listens in Bangla until stopped; each finished phrase goes to `onText`. Returns stop. */
export function startDictation(
  onText: (finalText: string) => void,
  onError: (code: 'denied' | 'failed') => void,
  onEnd?: () => void, // the browser also stops by itself (silence, errors)
): () => void {
  const Rec = speechCtor()
  if (!Rec) {
    onError('failed')
    onEnd?.()
    return () => {}
  }
  const r = new Rec()
  r.lang = 'bn-BD'
  r.interimResults = false
  r.continuous = true
  r.onresult = (e) => {
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const text = e.results[i][0]?.transcript.trim()
      if (text) onText(text)
    }
  }
  r.onerror = (e) => onError(e.error === 'not-allowed' ? 'denied' : 'failed')
  r.onend = () => onEnd?.()
  r.start()
  return () => r.stop()
}

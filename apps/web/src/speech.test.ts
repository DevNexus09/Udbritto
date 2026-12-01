import { expect, test, vi } from 'vitest'
import { speechCtor, startDictation } from './speech'

class Fake {
  static last: Fake
  lang = ''
  interimResults = true
  continuous = false
  onresult: ((e: unknown) => void) | null = null
  onerror: ((e: { error: string }) => void) | null = null
  onend: (() => void) | null = null
  start = vi.fn()
  stop = vi.fn()
  constructor() {
    Fake.last = this
  }
}

test('speechCtor finds the API only where the browser has it', () => {
  expect(speechCtor({} as Window)).toBeUndefined()
  expect(speechCtor({ webkitSpeechRecognition: Fake } as unknown as Window)).toBe(Fake)
})

test('startDictation sends final Bangla text and maps errors', () => {
  vi.stubGlobal('window', { SpeechRecognition: Fake })
  const onText = vi.fn()
  const onError = vi.fn()
  const stop = startDictation(onText, onError)
  const r = Fake.last
  expect([r.lang, r.interimResults, r.start.mock.calls.length]).toEqual(['bn-BD', false, 1])

  r.onresult?.({ resultIndex: 0, results: [[{ transcript: '২০ প্লেট বিরিয়ানি' }]] })
  expect(onText).toHaveBeenCalledWith('২০ প্লেট বিরিয়ানি')

  r.onerror?.({ error: 'not-allowed' })
  r.onerror?.({ error: 'network' })
  expect(onError.mock.calls).toEqual([['denied'], ['failed']])

  stop()
  expect(r.stop).toHaveBeenCalled()
  vi.unstubAllGlobals()
})

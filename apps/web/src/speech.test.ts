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
  const brave = { webkitSpeechRecognition: Fake, navigator: { brave: {} } }
  expect(speechCtor(brave as unknown as Window)).toBeUndefined()
})

test('startDictation sends final Bangla text and maps errors', () => {
  vi.stubGlobal('window', { SpeechRecognition: Fake })
  const onText = vi.fn()
  const onError = vi.fn()
  const stop = startDictation(onText, onError)
  const r = Fake.last
  expect([r.lang, r.interimResults, r.continuous, r.start.mock.calls.length]).toEqual(['bn-BD', false, false, 1])

  r.onresult?.({ resultIndex: 0, results: [[{ transcript: '২০ প্লেট বিরিয়ানি' }]] })
  expect(onText).toHaveBeenCalledWith('২০ প্লেট বিরিয়ানি')

  r.onerror?.({ error: 'not-allowed' })
  r.onerror?.({ error: 'aborted' })
  r.onerror?.({ error: 'service-not-allowed' })
  r.onerror?.({ error: 'network' })
  expect(onError.mock.calls).toEqual([['denied'], ['denied'], ['network']])

  stop()
  expect(r.stop).toHaveBeenCalled()
  vi.unstubAllGlobals()
})

test('startDictation recovers when start() throws', () => {
  class Throws extends Fake {
    start = vi.fn(() => {
      throw new Error('InvalidStateError')
    })
  }
  vi.stubGlobal('window', { SpeechRecognition: Throws })
  const onError = vi.fn()
  const onEnd = vi.fn()
  startDictation(vi.fn(), onError, onEnd)
  expect([onError.mock.calls, onEnd.mock.calls.length]).toEqual([[['failed']], 1])
  vi.unstubAllGlobals()
})

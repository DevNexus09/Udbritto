import { expect, test, vi } from 'vitest'

vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => {} }) // i18n.ts reads it on import
const { timeLeft } = await import('./i18n')

const now = new Date('2026-12-01T10:00:00Z')
const at = (min: number) => new Date(now.getTime() + min * 60_000).toISOString()

test('timeLeft tiers', () => {
  expect(timeLeft(at(121), now)).toEqual({ minutes: 121, tier: 'ok' })
  expect(timeLeft(at(120), now).tier).toBe('soon')
  expect(timeLeft(at(30), now).tier).toBe('soon')
  expect(timeLeft(at(29), now).tier).toBe('urgent')
  expect(timeLeft(at(-1), now)).toEqual({ minutes: 0, tier: 'over' })
})

test('timeLeft rounds down', () => {
  expect(timeLeft(at(29.9), now)).toEqual({ minutes: 29, tier: 'urgent' })
})

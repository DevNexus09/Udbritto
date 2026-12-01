import { expect, test } from 'vitest'
import type { Listing } from './api/client'
import { copyDraft } from './listingCopy'

const kept = {
  kind: 'cooked_meal',
  title_bn: 'চিকেন বিরিয়ানি',
  description: 'ঝাল কম',
  unit: 'portion',
  price_per_unit: 50,
  storage: 'hot_held',
  allergens: ['dairy'],
} satisfies Partial<Listing>

test('copyDraft keeps what repeats, drops what must be fresh', () => {
  const old = {
    ...kept,
    quantity: 40,
    cooked_at: '2026-11-30T10:00:00Z',
    deadline: '2026-11-30T12:00:00Z',
    photos: ['listings/x/a.jpg'],
  }
  const d = copyDraft(old)
  expect(d).toMatchObject(kept)
  expect(d.photos).toEqual([])
  expect([d.quantity, d.cooked_at, d.expiry_date, d.deadline]).toEqual([
    undefined,
    undefined,
    undefined,
    undefined,
  ])
  expect(Math.abs(Date.parse(d.pickup_from!) - Date.now())).toBeLessThan(5000)
})

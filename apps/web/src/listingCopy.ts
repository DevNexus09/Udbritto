import type { Listing } from './api/client'
import type { ListingDraft } from './components/ListingForm'

type Copied = Pick<
  Listing,
  'kind' | 'title_bn' | 'description' | 'unit' | 'price_per_unit' | 'storage' | 'allergens'
>

/** A fresh draft from an old offer. Quantity, cooking time, expiry, deadline and photos are
 * left blank on purpose: they describe today's food, so the manager must enter them again. */
export function copyDraft(l: Copied): ListingDraft {
  return {
    kind: l.kind,
    title_bn: l.title_bn,
    description: l.description,
    unit: l.unit,
    price_per_unit: l.price_per_unit,
    storage: l.storage,
    allergens: [...l.allergens],
    photos: [],
    pickup_from: new Date().toISOString(),
  }
}

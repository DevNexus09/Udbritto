import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import {
  ALLERGENS,
  api,
  ApiError,
  KINDS,
  qtyInput,
  UNITS,
  type Allergen,
  type Kind,
  type ListingIn,
  type SafetyRule,
  type Storage,
  type Unit,
} from '../api/client'
import { FieldErr, useFieldErrors } from './FormBits'
import { fmtTime, fromLocal, toLocal } from '../i18n'
import { compressPhoto } from '../photo'
import { errorBox, input, primaryBtn } from '../ui'

const MAX_PHOTOS = 4

// Mirrors app/services/safety_rules.py so the form can show the cap; the API re-checks it.
function deadlineCap(
  rules: SafetyRule[],
  storage: Storage,
  cookedAt: string | null,
  expiry: string | null,
  postedAt: Date,
): Date | null {
  const rule = rules.find((r) => r.storage === storage)
  if (!rule) return null
  let start: Date
  if (rule.base === 'cooked_at') {
    if (!cookedAt) return null
    start = new Date(cookedAt)
  } else if (rule.base === 'expiry_date') {
    if (!expiry) return null
    start = new Date(`${expiry}T23:59:59+06:00`) // end of the expiry day in Dhaka
  } else start = postedAt
  return new Date(start.getTime() + rule.max_hours * 3_600_000)
}

export type ListingDraft = Partial<Omit<ListingIn, 'hygiene_ok'>> & { photo_urls?: string[] }

export function ListingForm({
  initial,
  postedAt,
  highlight = [],
  notice,
  submitLabel,
  onSubmit,
}: {
  initial?: ListingDraft
  postedAt?: string // edits keep the original posting time for the whole-produce cap
  highlight?: string[] // fields the AI was unsure about
  notice?: ReactNode
  submitLabel: string
  onSubmit: (body: ListingIn) => Promise<void>
}) {
  const { t } = useTranslation()
  const [rules, setRules] = useState<SafetyRule[]>([])
  const [kind, setKind] = useState<Kind>(initial?.kind ?? 'cooked_meal')
  const [title, setTitle] = useState(initial?.title_bn ?? '')
  const [description, setDescription] = useState(initial?.description ?? '')
  const [quantity, setQuantity] = useState(initial?.quantity?.toString() ?? '')
  const [unit, setUnit] = useState<Unit>(initial?.unit ?? 'portion')
  const [donation, setDonation] = useState(initial ? initial.price_per_unit === 0 : true)
  const [price, setPrice] = useState(initial?.price_per_unit?.toString() ?? '')
  const [storage, setStorage] = useState<Storage>(initial?.storage ?? 'hot_held')
  const [cookedAt, setCookedAt] = useState(toLocal(initial?.cooked_at))
  const [expiry, setExpiry] = useState(initial?.expiry_date ?? '')
  const [allergens, setAllergens] = useState<Allergen[]>(initial?.allergens ?? [])
  const [photos, setPhotos] = useState<{ key: string; url: string }[]>(
    (initial?.photos ?? []).map((key, i) => ({ key, url: initial?.photo_urls?.[i] ?? '' })),
  )
  const [openedAt] = useState(() => new Date())
  const [pickupFrom, setPickupFrom] = useState(() =>
    toLocal(initial?.pickup_from ?? new Date().toISOString()),
  )
  const [deadline, setDeadline] = useState(toLocal(initial?.deadline))
  const [hygiene, setHygiene] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fe = useFieldErrors()
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.safetyRules().then(setRules, () => setError('network'))
  }, [])

  const storages = rules.filter((r) => r.kinds.includes(kind)).map((r) => r.storage)
  const base = rules.find((r) => r.storage === storage)?.base
  const cap = deadlineCap(
    rules,
    storage,
    fromLocal(cookedAt),
    expiry || null,
    postedAt ? new Date(postedAt) : openedAt,
  )
  const mark = (field: string) => (highlight.includes(field) ? 'ring-2 ring-amber-400' : '')

  function changeKind(k: Kind) {
    setKind(k)
    const first = rules.find((r) => r.kinds.includes(k))?.storage
    if (first && !rules.find((r) => r.storage === storage)?.kinds.includes(k)) setStorage(first)
  }

  async function addPhotos(files: FileList | null) {
    if (!files) return
    setBusy(true)
    setError(null)
    try {
      for (const f of [...files].slice(0, MAX_PHOTOS - photos.length)) {
        const p = await api.uploadPhoto(await compressPhoto(f))
        setPhotos((ps) => [...ps, p])
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.code : 'upload_failed')
    } finally {
      setBusy(false)
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (cap && deadline && new Date(deadline) > cap) return setError('deadline_past_cap')
    setBusy(true)
    setError(null)
    fe.clear()
    try {
      await onSubmit({
        kind,
        title_bn: title.trim(),
        description: description.trim() || null,
        quantity: Number(quantity),
        unit,
        price_per_unit: donation ? 0 : Number(price),
        storage,
        cooked_at: base === 'cooked_at' ? fromLocal(cookedAt) : null,
        expiry_date: base === 'expiry_date' ? expiry || null : null,
        allergens,
        photos: photos.map((p) => p.key),
        pickup_from: fromLocal(pickupFrom)!,
        deadline: fromLocal(deadline)!,
        hygiene_ok: true,
      })
    } catch (err) {
      setError(err instanceof ApiError ? err.code : 'unknown')
      fe.take(err)
    } finally {
      setBusy(false)
    }
  }

  const label = 'block space-y-2'
  return (
    <form ref={fe.ref} onSubmit={submit} className="space-y-5">
      {notice}
      <fieldset className={`flex gap-2 rounded-xl ${mark('kind')}`}>
        <legend className="mb-2">{t('listing.kind')}</legend>
        {KINDS.map((k) => (
          <label key={k} className="flex flex-1 items-center gap-2 rounded-xl border px-3 py-3">
            <input type="radio" checked={kind === k} onChange={() => changeKind(k)} />
            {t(`kind.${k}`)}
          </label>
        ))}
      </fieldset>

      <label className={label}>
        <span>{t('listing.title')}</span>
        <input
          className={`${input} ${mark('title_bn')}`}
          required
          minLength={2}
          {...fe.bind('title_bn')}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
        <FieldErr fields={fe.fields} name="title_bn" />
      </label>

      <div className="flex gap-2">
        <label className={`${label} flex-1`}>
          <span>{t('listing.quantity')}</span>
          <input
            className={`${input} ${mark('quantity')}`}
            type="number"
            {...qtyInput(unit)}
            required
            {...fe.bind('quantity')}
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="quantity" />
        </label>
        <label className={`${label} flex-1`}>
          <span>{t('listing.unit')}</span>
          <select
            className={`${input} ${mark('unit')}`}
            value={unit}
            onChange={(e) => setUnit(e.target.value as Unit)}
          >
            {UNITS.map((u) => (
              <option key={u} value={u}>
                {t(`unit.${u}`)}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className={`space-y-2 rounded-xl ${mark('price_per_unit')}`}>
        <label className="flex items-center gap-3">
          <input
            type="checkbox"
            checked={donation}
            onChange={(e) => setDonation(e.target.checked)}
          />
          {t('listing.donation')}
        </label>
        {!donation && (
          <label className={label}>
            <span>{t('listing.price', { unit: t(`unit.${unit}`) })}</span>
            <input
              className={input}
              type="number"
              inputMode="numeric"
              min="1"
              required
              {...fe.bind('price_per_unit')}
              value={price}
              onChange={(e) => setPrice(e.target.value)}
            />
            <FieldErr fields={fe.fields} name="price_per_unit" />
          </label>
        )}
      </div>

      <label className={label}>
        <span>{t('listing.storage')}</span>
        <select
          className={`${input} ${mark('storage')}`}
          value={storage}
          onChange={(e) => setStorage(e.target.value as Storage)}
        >
          {storages.map((s) => (
            <option key={s} value={s}>
              {t(`storage.${s}`)}
            </option>
          ))}
        </select>
      </label>

      {base === 'cooked_at' && (
        <label className={label}>
          <span>{t('listing.cookedAt')}</span>
          <input
            className={`${input} ${mark('cooked_at')}`}
            type="datetime-local"
            required
            {...fe.bind('cooked_at')}
            value={cookedAt}
            onChange={(e) => setCookedAt(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="cooked_at" />
        </label>
      )}
      {base === 'expiry_date' && (
        <label className={label}>
          <span>{t('listing.expiry')}</span>
          <input
            className={input}
            type="date"
            required
            {...fe.bind('expiry_date')}
            value={expiry}
            onChange={(e) => setExpiry(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="expiry_date" />
        </label>
      )}

      <label className={label}>
        <span>{t('listing.pickupFrom')}</span>
        <input
          className={input}
          type="datetime-local"
          required
          {...fe.bind('pickup_from')}
          value={pickupFrom}
          onChange={(e) => setPickupFrom(e.target.value)}
        />
        <FieldErr fields={fe.fields} name="pickup_from" />
      </label>
      <label className={label}>
        <span>{t('listing.deadline')}</span>
        <input
          className={`${input} ${mark('deadline')}`}
          type="datetime-local"
          required
          max={cap ? toLocal(cap.toISOString()) : undefined}
          {...fe.bind('deadline')}
          value={deadline}
          onChange={(e) => setDeadline(e.target.value)}
        />
        <FieldErr fields={fe.fields} name="deadline" />
        {cap && (
          <span className="text-sm text-gray-600">
            {t('listing.cap', { time: fmtTime(cap.toISOString()) })}
          </span>
        )}
      </label>

      <fieldset className={`rounded-xl ${mark('allergens')}`}>
        <legend className="mb-2">{t('listing.allergens')}</legend>
        <div className="grid grid-cols-2 gap-2">
          {ALLERGENS.map((a) => (
            <label key={a} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={allergens.includes(a)}
                onChange={(e) =>
                  setAllergens((xs) => (e.target.checked ? [...xs, a] : xs.filter((x) => x !== a)))
                }
              />
              {t(`allergen.${a}`)}
            </label>
          ))}
        </div>
      </fieldset>

      <label className={label}>
        <span>{t('listing.description')}</span>
        <textarea
          className={input}
          rows={2}
          {...fe.bind('description')}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
        <FieldErr fields={fe.fields} name="description" />
      </label>

      <div className="space-y-2">
        <span>{t('listing.photos')}</span>
        <div className="flex flex-wrap gap-2">
          {photos.map((p) => (
            <div key={p.key} className="relative">
              <img src={p.url} alt="" className="h-20 w-20 rounded-lg object-cover" />
              <button
                type="button"
                aria-label={t('listing.removePhoto')}
                onClick={() => setPhotos((ps) => ps.filter((x) => x.key !== p.key))}
                className="absolute -top-2 -right-2 h-6 w-6 rounded-full bg-gray-800 text-white"
              >
                ×
              </button>
            </div>
          ))}
        </div>
        {photos.length < MAX_PHOTOS && (
          <input
            type="file"
            accept="image/*"
            multiple
            aria-label={t('listing.addPhotos')}
            disabled={busy}
            onChange={(e) => void addPhotos(e.target.files)}
            className="block w-full"
          />
        )}
      </div>

      <label className="flex items-start gap-3 rounded-xl bg-green-50 px-4 py-3">
        <input
          type="checkbox"
          required
          checked={hygiene}
          onChange={(e) => setHygiene(e.target.checked)}
          className="mt-1"
        />
        <span className="text-sm">{t('listing.hygiene')}</span>
      </label>

      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      <button type="submit" disabled={busy || !hygiene} className={primaryBtn}>
        {submitLabel}
      </button>
    </form>
  )
}

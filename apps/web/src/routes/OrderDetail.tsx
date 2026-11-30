import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useParams } from 'react-router'
import {
  api,
  qtyInput,
  ApiError,
  isAborted,
  CONDITIONS,
  DELIVERY_MODES,
  DONOR_TAGS,
  RECIPIENT_TAGS,
  type Condition,
  type Contact,
  type DeliveryMode,
  type Message,
  type OrderDetail as Detail,
  type RatingTag,
} from '../api/client'
import { useAuth } from '../auth'
import { FieldErr, useFieldErrors } from '../components/FormBits'
import { TrustBadge } from '../components/TrustBadge'
import { digits, fmtTime } from '../i18n'
import { compressPhoto } from '../photo'
import { errorBox, input, outlineBtn, primaryBtn } from '../ui'

const POLL_MS = 15_000 // shortcut: polling, no websockets; upgrade if chat gets busy
const CANCELLABLE = new Set(['requested', 'accepted', 'transport_agreed', 'ready_for_pickup'])
const AWAITING_PICKUP = new Set(['accepted', 'transport_agreed', 'ready_for_pickup'])
const secondaryBtn = 'w-full rounded-xl border border-gray-300 py-3 text-lg'
const box = 'space-y-3 rounded-xl border border-gray-200 bg-white p-4 shadow-sm'

function ContactCard({ title, c }: { title: string; c: Contact }) {
  return (
    <div className="space-y-1 text-sm">
      <p className="font-semibold">{title}</p>
      <p>{c.name_bn}</p>
      <p>{c.address}</p>
      <a
        className="font-medium text-green-700 hover:text-green-900 hover:underline"
        href={`https://www.openstreetmap.org/?mlat=${c.lat}&mlon=${c.lng}#map=17/${c.lat}/${c.lng}`}
        target="_blank"
        rel="noreferrer"
      >
        {c.lat.toFixed(5)}, {c.lng.toFixed(5)}
      </a>
      {c.phones.map((p) => (
        <a key={p} href={`tel:${p}`} className="block text-green-800 underline">
          {digits(p)}
        </a>
      ))}
    </div>
  )
}

/** Runs `fn` now and every POLL_MS while the tab is visible, and again when it comes back. */
function useVisiblePoll(fn: () => void) {
  useEffect(() => {
    fn()
    const id = setInterval(() => document.visibilityState === 'visible' && fn(), POLL_MS)
    const onVis = () => document.visibilityState === 'visible' && fn()
    document.addEventListener('visibilitychange', onVis)
    return () => {
      clearInterval(id)
      document.removeEventListener('visibilitychange', onVis)
    }
  }, [fn])
}

function Messages({ orderId }: { orderId: string }) {
  const { t } = useTranslation()
  const [msgs, setMsgs] = useState<Message[]>([])
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState<string | null>(null)
  const last = useRef(0)
  const list = useRef<HTMLUListElement>(null)

  const poll = useCallback(() => {
    api.messages(orderId, last.current).then(
      (m) => {
        if (m.length === 0) return
        last.current = Math.max(last.current, m[m.length - 1].id)
        // Overlapping polls (StrictMode, a send right after a tick) can return the same rows.
        setMsgs((x) => [...x, ...m.filter((n) => n.id > (x.at(-1)?.id ?? 0))])
      },
      () => undefined,
    ) // a missed poll is retried in 15 s
  }, [orderId])
  useVisiblePoll(poll)
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight })
  }, [msgs])

  async function send(e: FormEvent) {
    e.preventDefault()
    if (!text.trim() || sending) return
    setSending(true)
    setSendError(null)
    try {
      await api.sendMessage(orderId, text.trim())
      setText('') // only once it's sent: a failed send keeps the text to retry
      poll()
    } catch (err) {
      setSendError(err instanceof ApiError ? err.code : 'unknown')
    } finally {
      setSending(false)
    }
  }

  return (
    <section className={box}>
      <h3 className="font-semibold">{t('order.messages')}</h3>
      <ul ref={list} className="max-h-64 space-y-2 overflow-y-auto" aria-live="polite">
        {msgs.map((m) => (
          <li key={m.id} className="text-sm">
            <span className="font-semibold">{t(`order.from.${m.side}`)}:</span> {m.body}
          </li>
        ))}
      </ul>
      <form onSubmit={send} className="flex gap-2">
        <input
          className={input}
          aria-label={t('order.messages')}
          maxLength={1000}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button
          type="submit"
          disabled={sending || !text.trim()}
          className="rounded-xl bg-green-700 px-4 text-white disabled:opacity-60"
        >
          {t('order.send')}
        </button>
      </form>
      {sendError && (
        <p role="alert" className={errorBox}>
          {t(`errors.${sendError}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
    </section>
  )
}

export function OrderDetail() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { id = '' } = useParams()
  const [o, setO] = useState<Detail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // form state
  const [qty, setQty] = useState('')
  const [reason, setReason] = useState('')
  const [mode, setMode] = useState<DeliveryMode>('self')
  const [cost, setCost] = useState('0')
  const [riderName, setRiderName] = useState('')
  const [riderPhone, setRiderPhone] = useState('')
  const [received, setReceived] = useState('')
  const [condition, setCondition] = useState<Condition>('ok')
  const [photo, setPhoto] = useState<File | null>(null)
  const [note, setNote] = useState('')
  const [billable, setBillable] = useState('')
  const [code, setCode] = useState('')
  const [stars, setStars] = useState(0)
  const [tags, setTags] = useState<RatingTag[]>([])
  const [comment, setComment] = useState('')

  const fe = useFieldErrors<HTMLDivElement>()
  const fail = (e: unknown) => isAborted(e) || setError(e instanceof ApiError ? e.code : 'unknown')
  const seeded = useRef(false)
  useEffect(() => {
    seeded.current = false // another order: seed its inputs afresh
  }, [id])
  // The other side may act at any time: re-read the order while the page is visible.
  // Form inputs are seeded once, so a poll never wipes what the user is typing.
  const poll = useCallback(() => {
    if (!user) return
    api.order(id).then((x) => {
      setO(x)
      if (!seeded.current) {
        seeded.current = true
        setQty(String(x.qty_requested))
        setReceived(String(x.qty_accepted ?? ''))
      }
    }, (e) => seeded.current || fail(e)) // a missed poll is retried in 15 s
  }, [user, id])
  useVisiblePoll(poll)

  if (!user) return <Navigate to="/login" replace />

  async function act(call: () => Promise<Detail>, ask?: string) {
    if (ask && !window.confirm(t(ask))) return // shortcut: native confirm; a sheet if pilots ask
    setBusy(true)
    setError(null)
    fe.clear()
    try {
      const x = await call()
      setO(x)
      setReceived(String(x.qty_accepted ?? ''))
    } catch (e) {
      fail(e)
      fe.take(e)
      // A counter-offer landed meanwhile: show it, with the error asking to accept again.
      if (e instanceof ApiError && e.code === 'proposal_changed') api.order(id).then(setO, () => {})
    } finally {
      setBusy(false)
    }
  }
  const submit = (call: () => Promise<Detail>, ask?: string) => (e: FormEvent) => {
    e.preventDefault()
    void act(call, ask)
  }

  const header = (
    <>
      <Link
        to={o?.side === 'admin' ? '/admin/disputes' : '/orders'}
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800"
      >
        {t('nav.back')}
      </Link>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
    </>
  )
  if (!o)
    return (
      <div className="space-y-4">
        {header}
        {!error && <p>{t('loading')}</p>}
      </div>
    )

  const unit = t(`unit.${o.unit}`)
  const me = o.side === 'donor' ? o.donor_org_id : o.recipient_org_id
  const theirProposal = o.transport_proposed_by && o.transport_proposed_by !== me
  const sections: ReactNode[] = []

  if (o.side === 'donor' && o.status === 'requested')
    sections.push(
      <form
        key="accept"
        onSubmit={submit(() => api.acceptOrder(o.id, Number(qty)))}
        className={box}
      >
        <label className="block space-y-2">
          <span>{t('order.acceptQty', { unit })}</span>
          <input
            className={input}
            type="number"
            {...qtyInput(o.unit)}
            max={o.qty_requested}
            required
{...fe.bind('qty')}
            value={qty}
            onChange={(e) => setQty(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="qty" />
        </label>
        <button type="submit" disabled={busy} className={primaryBtn}>
          {t('order.accept')}
        </button>
        <label className="block space-y-1">
          <span>{t('order.declineReason')}</span>
          <input
            className={input}
            maxLength={300}
            {...fe.bind('reason')}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="reason" />
        </label>
        <button
          type="button"
          disabled={busy}
          className={secondaryBtn}
          onClick={() => void act(() => api.declineOrder(o.id, reason), 'order.confirmDecline')}
        >
          {t('order.decline')}
        </button>
      </form>,
    )

  if (o.status === 'accepted' && o.side !== 'admin') {
    sections.push(
      <div key="transport" className={box}>
        <h3 className="font-semibold">{t('order.transport')}</h3>
        {o.transport_mode && (
          <p className="text-sm">
            {t(theirProposal ? 'order.theyProposed' : 'order.youProposed')}:{' '}
            {t(`delivery.${o.transport_mode}`)} · {digits(`৳${o.transport_cost}`)}
            {o.rider_name && ` · ${o.rider_name}`}
            {o.rider_phone && ` · ${digits(o.rider_phone)}`}
          </p>
        )}
        {theirProposal && (
          <button
            type="button"
            disabled={busy}
            className={primaryBtn}
            onClick={() => void act(() => api.acceptTransport(o.id, o.transport_version))}
          >
            {t('order.agreeTransport')}
          </button>
        )}
        <form
          className="space-y-3"
          onSubmit={submit(() =>
            api.proposeTransport(o.id, {
              mode,
              cost: Number(cost),
              rider_name: mode === 'rider' && riderName ? riderName : null,
              rider_phone: mode === 'rider' && riderPhone ? riderPhone : null,
            }),
          )}
        >
          <select
            className={input}
            aria-label={t('order.transport')}
            value={mode}
            onChange={(e) => setMode(e.target.value as DeliveryMode)}
          >
            {DELIVERY_MODES.map((m) => (
              <option key={m} value={m}>
                {t(`delivery.${m}`)}
              </option>
            ))}
          </select>
          <label className="block space-y-1">
            <span>{t('order.cost')}</span>
            <input
              className={input}
              type="number"
              inputMode="numeric"
              min="0"
              required
{...fe.bind('cost')}
              value={cost}
              onChange={(e) => setCost(e.target.value)}
            />
            <FieldErr fields={fe.fields} name="cost" />
          </label>
          {mode === 'rider' && (
            <>
              <input
                className={input}
                placeholder={t('order.riderName')}
                value={riderName}
                onChange={(e) => setRiderName(e.target.value)}
              />
              <input
                className={input}
                type="tel"
                placeholder={t('order.riderPhone')}
                value={riderPhone}
                onChange={(e) => setRiderPhone(e.target.value)}
              />
            </>
          )}
          <button type="submit" disabled={busy} className={secondaryBtn}>
            {t(o.transport_mode ? 'order.counterPropose' : 'order.propose')}
          </button>
        </form>
      </div>,
    )
  }

  // The job blames the recipient for a missed pickup; the donor may own it (API: within 24 h).
  if (o.side === 'donor' && o.status === 'no_show' && o.no_show_by === 'recipient')
    sections.push(
      <button
        key="noshow"
        type="button"
        disabled={busy}
        className={outlineBtn}
        onClick={() => void act(() => api.setNoShow(o.id, 'donor'))}
      >
        {t('order.noShowOurs')}
      </button>,
    )

  if (o.side === 'donor' && o.status === 'transport_agreed')
    sections.push(
      <button
        key="ready"
        type="button"
        disabled={busy}
        className={primaryBtn}
        onClick={() => void act(() => api.markReady(o.id), 'order.confirmReady')}
      >
        {t('order.markReady')}
      </button>,
    )

  // The recipient's rider shows this code; the donor types it in to hand the food over (PLAN R8).
  if (o.side === 'recipient' && o.handover_code && AWAITING_PICKUP.has(o.status))
    sections.push(
      <div key="code" className={box}>
        <p className="font-semibold">{t('order.handoverCode')}</p>
        <p className="text-4xl font-bold tracking-[0.3em] text-green-900" aria-live="polite">
          {digits(o.handover_code)}
        </p>
        <p className="text-sm text-gray-600">{t('order.handoverHelp')}</p>
      </div>,
    )

  if (o.side === 'recipient' && o.status === 'ready_for_pickup')
    sections.push(
      <button
        key="picked"
        type="button"
        disabled={busy}
        className={primaryBtn}
        onClick={() => void act(() => api.markPickedUp(o.id), 'order.confirmPickedUp')}
      >
        {t('order.markPickedUp')}
      </button>,
    )

  if (o.side === 'donor' && o.status === 'ready_for_pickup')
    sections.push(
      <form
        key="picked"
        className={box}
        onSubmit={submit(
          // Bangla keyboards type ০-৯; the server compares ASCII digits.
          () => api.markPickedUp(o.id, code.trim().replace(/[০-৯]/g, (d) => String('০১২৩৪৫৬৭৮৯'.indexOf(d)))),
          'order.confirmPickedUp',
        )}
      >
        <label className="block space-y-1">
          <span>{t('order.enterCode')}</span>
          <input
            className={`${input} text-center text-2xl tracking-[0.3em]`}
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9০-৯]{4}"
            maxLength={4}
            required
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        </label>
        <button type="submit" disabled={busy} className={primaryBtn}>
          {t('order.markPickedUp')}
        </button>
      </form>,
    )

  if (o.can_rate) {
    const options = o.side === 'donor' ? RECIPIENT_TAGS : DONOR_TAGS
    sections.push(
      <form
        key="rate"
        className={box}
        onSubmit={submit(() =>
          api.rateOrder(o.id, { stars, tags, comment: comment.trim() || null }),
        )}
      >
        <h3 className="font-semibold">
          {t('rating.title', { org: o.side === 'donor' ? o.recipient_name_bn : o.donor_name_bn })}
        </h3>
        <fieldset className="flex gap-1">
          <legend className="sr-only">{t('rating.stars')}</legend>
          {[1, 2, 3, 4, 5].map((n) => (
            <label key={n} className="cursor-pointer text-3xl">
              <input
                type="radio"
                name="stars"
                className="sr-only"
                required
                checked={stars === n}
                onChange={() => setStars(n)}
              />
              <span aria-hidden className={n <= stars ? 'text-amber-500' : 'text-gray-300'}>
                ★
              </span>
              <span className="sr-only">{t('rating.starsN', { n })}</span>
            </label>
          ))}
        </fieldset>
        <fieldset className="flex flex-wrap gap-2">
          <legend className="sr-only">{t('rating.tags')}</legend>
          {options.map((g) => (
            <label
              key={g}
              className={`cursor-pointer rounded-full px-3 py-1 text-sm ring-1 ${tags.includes(g) ? 'bg-green-50 text-green-900 ring-green-600' : 'ring-gray-300'}`}
            >
              <input
                type="checkbox"
                className="sr-only"
                checked={tags.includes(g)}
                onChange={() =>
                  setTags((x) => (x.includes(g) ? x.filter((y) => y !== g) : [...x, g]))
                }
              />
              {t(`rating.tag.${g}`)}
            </label>
          ))}
        </fieldset>
        <label className="block space-y-1">
          <span>{t('rating.comment')}</span>
          <textarea
            className={input}
            rows={2}
            maxLength={300}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
          />
        </label>
        <button type="submit" disabled={busy || stars === 0} className={primaryBtn}>
          {t('rating.submit')}
        </button>
      </form>,
    )
  }

  if (o.side === 'recipient' && o.status === 'picked_up')
    sections.push(
      <form
        key="receive"
        className={box}
        onSubmit={submit(async () =>
          api.receive(
            o.id,
            { qty_received: Number(received), condition },
            photo ? await compressPhoto(photo) : null,
          ),
        )}
      >
        <h3 className="font-semibold">{t('order.receive')}</h3>
        <label className="block space-y-1">
          <span>{t('order.qtyReceived', { unit })}</span>
          <input
            className={input}
            type="number"
            {...qtyInput(o.unit)}
            min={0}
            max={o.qty_accepted ?? undefined}
            required
{...fe.bind('qty_received')}
            value={received}
            onChange={(e) => setReceived(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="qty_received" />
        </label>
        <fieldset className="space-y-2">
          <legend>{t('order.condition')}</legend>
          {CONDITIONS.map((c) => (
            <label key={c} className="flex items-center gap-2">
              <input type="radio" checked={condition === c} onChange={() => setCondition(c)} />
              {t(`condition.${c}`)}
            </label>
          ))}
        </fieldset>
        <label className="block space-y-1">
          <span>{t('order.photo')}</span>
          <input
            type="file"
            accept="image/*"
            capture="environment"
            onChange={(e) => setPhoto(e.target.files?.[0] ?? null)}
          />
        </label>
        <button type="submit" disabled={busy} className={primaryBtn}>
          {t('order.confirmReceived')}
        </button>
      </form>,
    )

  const canCancel =
    CANCELLABLE.has(o.status) &&
    (o.side === 'recipient' || (o.side === 'donor' && o.status !== 'requested'))
  if (canCancel)
    sections.push(
      <form
        key="cancel"
        className={box}
        onSubmit={submit(() => api.cancelOrder(o.id, reason), 'order.confirmCancel')}
      >
        <label className="block space-y-1">
          <span>{t('order.cancelReason')}</span>
          <input
            className={input}
            required
            minLength={2}
            {...fe.bind('reason')}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="reason" />
        </label>
        <button type="submit" disabled={busy} className="text-red-800 underline">
          {t('order.cancel')}
        </button>
      </form>,
    )

  // Moderation (PLAN AD2): force-cancel before pickup; take the whole listing down.
  if (o.side === 'admin')
    sections.push(
      <div key="moderate" className={box}>
        <h3 className="font-semibold">{t('order.moderation')}</h3>
        {CANCELLABLE.has(o.status) && (
          <form
            className="space-y-2"
            onSubmit={submit(() => api.adminCancelOrder(o.id, reason.trim()), 'order.confirmAdminCancel')}
          >
            <label className="block space-y-1">
              <span>{t('order.cancelReason')}</span>
              <input
                className={input}
                required
                minLength={2}
                maxLength={500}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
            <button type="submit" disabled={busy} className="text-red-800 underline">
              {t('order.adminCancel')}
            </button>
          </form>
        )}
        <button
          type="button"
          disabled={busy}
          className="text-red-800 underline"
          onClick={() => {
            const why = window.prompt(t('order.takedownReason'))?.trim()
            if (!why || why.length < 2) return
            void act(async () => {
              await api.adminTakedown(o.listing_id, why)
              return api.order(o.id)
            })
          }}
        >
          {t('order.takedown')}
        </button>
      </div>,
    )

  if (o.side === 'admin' && o.status === 'disputed')
    sections.push(
      <form
        key="resolve"
        className={box}
        onSubmit={submit(() => api.resolveOrder(o.id, note, billable ? Number(billable) : null))}
      >
        <label className="block space-y-1">
          <span>{t('order.resolution')}</span>
          <textarea
            className={input}
            required
            minLength={2}
{...fe.bind('note')}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <FieldErr fields={fe.fields} name="note" />
        </label>
        {o.unit_price > 0 && (
          <label className="block space-y-1">
            <span>{t('order.billableQty', { unit })}</span>
            <input
              className={input}
              type="number"
              {...qtyInput(o.unit)}
              min={0}
              max={o.qty_received ?? undefined}
              placeholder={digits(String(o.qty_received ?? 0))}
{...fe.bind('billable_qty')}
              value={billable}
              onChange={(e) => setBillable(e.target.value)}
            />
            <FieldErr fields={fe.fields} name="billable_qty" />
            <span className="block text-sm text-gray-600">{t('order.billableHelp')}</span>
          </label>
        )}
        <button type="submit" disabled={busy} className={primaryBtn}>
          {t('order.resolve')}
        </button>
      </form>,
    )

  const qtyLine =
    o.qty_accepted === null
      ? t('order.qtyRequested', { qty: digits(String(o.qty_requested)), unit })
      : t('order.qtyAccepted', { qty: digits(String(o.qty_accepted)), unit })
  return (
    <div ref={fe.ref} className="space-y-4">
      {header}
      {/* Desktop: order details on the left, the message thread pinned on the right. */}
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_380px] lg:items-start">
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-2xl font-semibold tracking-tight text-gray-900">
              {o.listing_title}
            </h2>
            <span className="rounded-full bg-green-50 px-3 py-1 text-sm font-semibold text-green-800 ring-1 ring-green-200">
              {t(`orderStatus.${o.status}`)}
            </span>
          </div>
          <div className="space-y-1 rounded-xl bg-gray-50 p-4 text-sm text-gray-700">
            <p>
              {qtyLine} ·{' '}
              {o.unit_price === 0
                ? t('listing.free')
                : t('listing.perUnit', { price: digits(`৳${o.unit_price}`), unit })}
            </p>
            <p>
              {o.donor_name_bn} → {o.recipient_name_bn}{' '}
              {o.side !== 'recipient' && (
                <TrustBadge score={o.recipient_trust_score} count={o.recipient_ratings_count} />
              )}
            </p>
            {o.my_rating !== null && (
              <p>{t('rating.given', { stars: digits(String(o.my_rating)) })}</p>
            )}
            <p>{t('listing.until', { time: fmtTime(o.deadline) })}</p>
            {o.transport_agreed_at && o.transport_mode && (
              <p>
                {t(`delivery.${o.transport_mode}`)} · {digits(`৳${o.transport_cost}`)}
                {o.rider_name && ` · ${o.rider_name}`}
                {o.rider_phone && ` · ${digits(o.rider_phone)}`}
              </p>
            )}
            {o.qty_received !== null && o.condition && (
              <p>
                {t('order.qtyReceived', { unit })}: {digits(String(o.qty_received))} ·{' '}
                {t(`condition.${o.condition}`)}
              </p>
            )}
            {o.receipt_photo_url && (
              <a href={o.receipt_photo_url} target="_blank" rel="noreferrer" className="underline">
                {t('order.photo')}
              </a>
            )}
            {o.no_show_by && <p>{t(`order.noShowBy_${o.no_show_by}`)}</p>}
            {o.auto_completed && <p>{t('order.autoCompleted')}</p>}
            {o.cancel_reason && <p>{t('order.reasonShown', { reason: o.cancel_reason })}</p>}
            {o.resolution_note && <p>{t('order.resolutionShown', { note: o.resolution_note })}</p>}
          </div>

          {o.donor_contact && o.recipient_contact ? (
            <div className={`${box} grid grid-cols-1 gap-4`}>
              {o.side !== 'donor' && <ContactCard title={t('order.donor')} c={o.donor_contact} />}
              {o.side !== 'recipient' && (
                <ContactCard title={t('order.recipient')} c={o.recipient_contact} />
              )}
            </div>
          ) : (
            <p className="text-sm text-gray-500">{t('order.contactHidden')}</p>
          )}

          {sections}

          {o.events.length > 0 && (
            <details className={box}>
              <summary className="cursor-pointer font-semibold">{t('order.timeline')}</summary>
              <ol className="mt-3 space-y-2 border-l-2 border-gray-200 pl-4 text-sm">
                {o.events.map((e, i) => (
                  <li key={i}>
                    <p className="font-medium text-gray-900">{t(`orderStatus.${e.to_status}`)}</p>
                    <p className="text-gray-500">
                      {t(`order.actor_${e.actor_kind}`)} · {fmtTime(e.at)}
                    </p>
                  </li>
                ))}
              </ol>
            </details>
          )}
        </div>
        {o.side !== 'admin' && (
          <aside className="lg:sticky lg:top-24">
            <Messages orderId={o.id} />
          </aside>
        )}
      </div>
    </div>
  )
}

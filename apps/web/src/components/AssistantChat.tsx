import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router'
import { api, ApiError, type ChatCard } from '../api/client'
import { digits, fmtTime } from '../i18n'
import { input } from '../ui'
import { MatchCard } from './MatchCard'

type Turn = {
  role: 'user' | 'assistant'
  text: string
  cards: ChatCard[]
  error?: string
}

function Card({ card, close }: { card: ChatCard; close: () => void }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const box = 'space-y-2 rounded-xl border border-gray-200 bg-white p-3 text-sm'
  // Drafts never post anything: they open the normal form, where the user reviews and taps.
  const go = (to: string, state: unknown) => {
    close()
    navigate(to, { state })
  }
  switch (card.type) {
    case 'offers':
      return card.matches.length === 0 ? (
        <p className="text-sm text-gray-600">{t('chat.noResults')}</p>
      ) : (
        <div className="space-y-2">
          {card.matches.map((m) => (
            <MatchCard key={m.parts.map((p) => p.listing_id).join()} match={m} unit={card.unit} />
          ))}
        </div>
      )
    case 'orders':
      return (
        <div className={box}>
          {card.orders.length === 0 && <p className="text-gray-600">{t('chat.noResults')}</p>}
          {card.orders.map((o) => (
            <Link key={o.id} to={`/orders/${o.id}`} onClick={close} className="block underline">
              {o.title} · {digits(String(o.qty))} {t(`unit.${o.unit}`)} ·{' '}
              {t(`orderStatus.${o.status}`)}
            </Link>
          ))}
        </div>
      )
    case 'listings':
      return (
        <div className={box}>
          {card.listings.map((l) => (
            <p key={l.id}>
              {l.title} · {digits(String(l.qty_remaining))} {t(`unit.${l.unit}`)} ·{' '}
              {fmtTime(l.deadline)}
            </p>
          ))}
          <Link to="/listings/mine" onClick={close} className="font-semibold text-green-800">
            {t('chat.seeAll')}
          </Link>
        </div>
      )
    case 'listing_draft':
      return (
        <div className={box}>
          <p className="font-semibold">
            {t('chat.draftListing')}: {card.draft.title_bn}
          </p>
          <button
            type="button"
            className="w-full rounded-lg bg-green-700 py-2 font-semibold text-white transition hover:bg-green-800"
            onClick={() =>
              go('/listings/new', {
                parsed: {
                  draft: card.draft,
                  cap: card.cap,
                  clamped: card.clamped,
                },
              })
            }
          >
            {t('chat.review')}
          </button>
        </div>
      )
    case 'need_draft':
      return (
        <div className={box}>
          <p className="font-semibold">
            {t('chat.draftNeed')}: {card.draft.what}
          </p>
          <button
            type="button"
            className="w-full rounded-lg bg-green-700 py-2 font-semibold text-white transition hover:bg-green-800"
            onClick={() => go('/needs', { needDraft: card.draft })}
          >
            {t('chat.review')}
          </button>
        </div>
      )
  }
}

export function AssistantChat({ close }: { close: () => void }) {
  const { t } = useTranslation()
  const [turns, setTurns] = useState<Turn[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' })
  }, [turns])

  // Updates the reply being streamed (always the last turn).
  const patch = (f: (t: Turn) => Turn) =>
    setTurns((ts) => [...ts.slice(0, -1), f(ts[ts.length - 1])])

  async function send(msg: string) {
    if (!msg.trim() || busy) return
    setText('')
    setBusy(true)
    setTurns((ts) => [
      ...ts,
      { role: 'user', text: msg, cards: [] },
      { role: 'assistant', text: '', cards: [] },
    ])
    try {
      await api.assistantChat(msg, (e) => {
        if (e.type === 'text') patch((x) => ({ ...x, text: x.text + e.text }))
        else if (e.type === 'card') patch((x) => ({ ...x, cards: [...x.cards, e.card] }))
        else if (e.type === 'error') patch((x) => ({ ...x, error: e.code }))
      })
    } catch (e) {
      patch((x) => ({
        ...x,
        error: e instanceof ApiError ? e.code : 'unknown',
      }))
    } finally {
      setBusy(false)
    }
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void send(text)
  }
  const chips = [
    ['chat.chipFind', 'chat.chipFindText'],
    ['chat.chipPost', 'chat.chipPostText'],
    ['chat.chipOrders', 'chat.chipOrdersText'],
  ] as const

  return (
    <div
      role="dialog"
      aria-label={t('chat.title')}
      className="fixed inset-x-0 bottom-0 z-50 mx-auto flex h-[85dvh] max-w-md flex-col rounded-t-2xl border border-gray-200 bg-gray-50 shadow-xl lg:inset-x-auto lg:right-8 lg:bottom-8 lg:h-[70dvh] lg:w-[420px] lg:rounded-2xl"
    >
      <header className="flex items-center justify-between border-b border-gray-200 px-4 py-3">
        <h2 className="font-semibold text-green-800">{t('chat.title')}</h2>
        <button type="button" onClick={close} className="px-2 py-1 text-gray-600">
          {t('chat.close')}
        </button>
      </header>
      <div className="flex-1 space-y-3 overflow-y-auto px-4 py-3" aria-live="polite">
        {turns.length === 0 && <p className="text-gray-700">{t('chat.hello')}</p>}
        {turns.map((turn, i) => (
          <div key={i} className={turn.role === 'user' ? 'text-right' : 'space-y-2'}>
            {(turn.text || turn.role === 'user') && (
              <p
                className={`inline-block whitespace-pre-wrap rounded-2xl px-3 py-2 text-left ${turn.role === 'user' ? 'bg-green-700 text-white' : 'bg-white'}`}
              >
                {turn.text}
              </p>
            )}
            {turn.role === 'assistant' &&
              !turn.text &&
              !turn.error &&
              busy &&
              i === turns.length - 1 && <p className="text-gray-500">{t('loading')}</p>}
            {turn.cards.map((c, j) => (
              <Card key={j} card={c} close={close} />
            ))}
            {turn.error && (
              <p
                role="alert"
                className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-red-800"
              >
                {turn.error === 'ai_failed'
                  ? t('chat.failed')
                  : t(`errors.${turn.error}`, { defaultValue: t('errors.unknown') })}
              </p>
            )}
          </div>
        ))}
        <div ref={end} />
      </div>
      <div className="flex gap-2 overflow-x-auto px-4 pb-2">
        {chips.map(([label, msg]) => (
          <button
            key={label}
            type="button"
            disabled={busy}
            onClick={() => void send(t(msg))}
            className="shrink-0 rounded-full border border-green-700 bg-white px-3 py-2 text-sm text-green-800 disabled:opacity-60"
          >
            {t(label)}
          </button>
        ))}
      </div>
      <form onSubmit={submit} className="flex gap-2 border-t border-gray-200 p-3">
        <input
          className={input}
          value={text}
          maxLength={2000}
          onChange={(e) => setText(e.target.value)}
          placeholder={t('chat.placeholder')}
          aria-label={t('chat.placeholder')}
        />
        <button
          type="submit"
          disabled={busy || !text.trim()}
          className="rounded-lg bg-green-700 px-4 font-semibold text-white transition hover:bg-green-800 disabled:opacity-60"
        >
          {t('chat.send')}
        </button>
      </form>
    </div>
  )
}

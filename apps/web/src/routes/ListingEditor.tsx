import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'
import { api, ApiError, type AiDraft, type Listing, type NearNeed } from '../api/client'
import { useAuth } from '../auth'
import { AiPaste, type Parsed } from '../components/AiPaste'
import { ListingForm, type ListingDraft } from '../components/ListingForm'
import { fmtTime } from '../i18n'
import { copyDraft } from '../listingCopy'
import { errorBox } from '../ui'

const fromDraft = ({ notes, ...d }: AiDraft) => ({
  ...d,
  quantity: d.quantity ?? undefined,
  price_per_unit: d.price_per_unit ?? undefined,
  deadline: d.deadline ?? undefined,
  description: notes,
})

export function ListingEditor() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { id } = useParams()
  const navigate = useNavigate()
  const [existing, setExisting] = useState<Listing | null>(null)
  const [error, setError] = useState<string | null>(null)
  // A draft handed over by the assistant opens pre-filled, exactly like a pasted one.
  // "Offer for this need" (NeedsNear) hands over the need instead.
  const state = useLocation().state as { parsed?: Parsed; offerFor?: NearNeed } | null
  const [parsed, setParsed] = useState<Parsed | null>(state?.parsed ?? null)
  const offerFor = state?.offerFor
  const [parseCount, setParseCount] = useState(0) // remounts the form with each new draft
  const [key] = useState(() => crypto.randomUUID()) // Idempotency-Key: one listing per form
  // "Post again" (?copy=<listing id>), regular offers (?template=<id>) and announced events
  // (?event=<id>) pre-fill the form from our own data (undefined while loading).
  const [params] = useSearchParams()
  const copyId = params.get('copy')
  const templateId = params.get('template')
  const eventParam = params.get('event')
  const [copied, setCopied] = useState<ListingDraft | null | undefined>(
    copyId || templateId || eventParam ? undefined : null,
  )
  const [eventId, setEventId] = useState<string | undefined>() // set once the event is found

  useEffect(() => {
    if (!user || id || !(copyId || templateId || eventParam)) return
    if (eventParam) {
      api.myEvents().then(
        (es) => {
          const e = es.find((x) => x.id === eventParam && x.status === 'announced')
          setEventId(e?.id)
          // Only what the announcement knows; every food-safety field is entered fresh.
          setCopied(
            e
              ? {
                  kind: 'cooked_meal',
                  unit: 'portion',
                  title_bn: e.title_bn,
                  quantity: e.approx_portions, // a starting value the manager confirms
                  photos: [],
                  pickup_from: new Date().toISOString(),
                }
              : null,
          )
        },
        () => setCopied(null),
      )
      return
    }
    const source = templateId ? api.templates() : api.myListings()
    source.then(
      (xs) => {
        const x = xs.find((x) => x.id === (templateId ?? copyId))
        setCopied(x ? copyDraft(x) : null) // unknown id: plain empty form
      },
      () => setCopied(null),
    )
  }, [user, id, copyId, templateId, eventParam])

  useEffect(() => {
    if (!user || !id) return
    api.myListings().then(
      (ls) => {
        const l = ls.find((x) => x.id === id)
        if (l) setExisting(l)
        else setError('not_found')
      },
      (e) => setError(e instanceof ApiError ? e.code : 'unknown'),
    )
  }, [user, id])

  if (!user) return <Navigate to="/login" replace />
  const done = () => navigate('/listings/mine', { replace: true })

  return (
    <div className="space-y-5">
      <Link
        to="/listings/mine"
        className="inline-flex items-center text-sm font-medium text-gray-500 hover:text-green-800"
      >
        {t('nav.back')}
      </Link>
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">
        {t(id ? 'listing.editTitle' : 'listing.newTitle')}
      </h2>
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      {id ? (
        existing && (
          <ListingForm
            initial={existing}
            postedAt={existing.created_at}
            submitLabel={t('listing.save')}
            onSubmit={async (body) => {
              await api.editListing(existing.id, body)
              done()
            }}
          />
        )
      ) : (
        <>
          <AiPaste
            onParsed={(p) => {
              setParsed(p)
              setParseCount((n) => n + 1)
            }}
          />
          {!parsed && <p className="text-center text-gray-600">{t('ai.or')}</p>}
          {copied === undefined && !parsed ? (
            <p className="text-gray-500">{t('loading')}</p>
          ) : (
            <ListingForm
              key={parseCount}
              initial={
                parsed
                  ? fromDraft(parsed.draft)
                  : (copied ?? undefined) ||
                    (offerFor && {
                      kind: offerFor.category,
                      unit: offerFor.unit,
                      quantity: offerFor.quantity - offerFor.qty_covered,
                    })
              }
              highlight={parsed?.draft.uncertain_fields}
              notice={
                (offerFor && !parsed && (
                  <p className="rounded-xl bg-green-50 px-4 py-3 text-sm text-green-900">
                    {t('need.offerFor', { org: offerFor.org_name_bn, what: offerFor.what })}
                  </p>
                )) ||
                (parsed && (
                  <div className="space-y-1 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900">
                    <p>{t('ai.review')}</p>
                    {parsed.clamped && parsed.cap && (
                      <p className="font-semibold">
                        {t('ai.clamped', { time: fmtTime(parsed.cap) })}
                      </p>
                    )}
                  </div>
                ))
              }
              submitLabel={t('listing.publish')}
              onSubmit={async (body) => {
                await api.createListing(body, key, parsed?.parse_id, offerFor?.id, eventId)
                done()
              }}
            />
          )}
        </>
      )}
    </div>
  )
}

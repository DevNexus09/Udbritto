import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useLocation, useNavigate, useParams } from 'react-router'
import { api, ApiError, type AiDraft, type Listing } from '../api/client'
import { useAuth } from '../auth'
import { AiPaste, type Parsed } from '../components/AiPaste'
import { ListingForm } from '../components/ListingForm'
import { fmtTime } from '../i18n'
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
  const handed = (useLocation().state as { parsed?: Parsed } | null)?.parsed
  const [parsed, setParsed] = useState<Parsed | null>(handed ?? null)
  const [parseCount, setParseCount] = useState(0) // remounts the form with each new draft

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
          <ListingForm
            key={parseCount}
            initial={parsed ? fromDraft(parsed.draft) : undefined}
            highlight={parsed?.draft.uncertain_fields}
            notice={
              parsed && (
                <div className="space-y-1 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900">
                  <p>{t('ai.review')}</p>
                  {parsed.clamped && parsed.cap && (
                    <p className="font-semibold">
                      {t('ai.clamped', { time: fmtTime(parsed.cap) })}
                    </p>
                  )}
                </div>
              )
            }
            submitLabel={t('listing.publish')}
            onSubmit={async (body) => {
              await api.createListing(body, parsed?.parse_id)
              done()
            }}
          />
        </>
      )}
    </div>
  )
}

import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api, ApiError, DOC_KINDS, type DocKind } from '../api/client'
import { errorBox, input, primaryBtn } from '../ui'

const MAX_BYTES = 10 * 1024 * 1024 // the presigned PUT can't enforce size, so check here
const ACCEPT = 'application/pdf,image/jpeg,image/png,image/webp'

export function DocUpload({ onUploaded }: { onUploaded: () => void }) {
  const { t } = useTranslation()
  const [kind, setKind] = useState<DocKind>('trade_licence')
  const [file, setFile] = useState<File | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function upload() {
    if (!file) return
    if (file.size > MAX_BYTES) return setError('file_too_large')
    if (!ACCEPT.split(',').includes(file.type)) return setError('file_type')
    setBusy(true)
    setError(null)
    try {
      await api.uploadDoc(kind, file)
      setFile(null)
      onUploaded()
    } catch (e) {
      setError(e instanceof ApiError ? e.code : 'unknown')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <h3 className="font-semibold">{t('docs.uploadTitle')}</h3>
      <select className={input} value={kind} onChange={(e) => setKind(e.target.value as DocKind)}>
        {DOC_KINDS.map((k) => (
          <option key={k} value={k}>
            {t(`docKind.${k}`)}
          </option>
        ))}
      </select>
      <input
        type="file"
        accept={ACCEPT}
        aria-label={t('docs.file')}
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        className="block w-full"
      />
      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      <button
        type="button"
        disabled={!file || busy}
        onClick={() => void upload()}
        className={primaryBtn}
      >
        {busy ? t('docs.uploading') : t('docs.upload')}
      </button>
    </div>
  )
}

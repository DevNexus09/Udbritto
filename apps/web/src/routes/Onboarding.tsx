import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, useNavigate } from 'react-router'
import { api, ApiError, ORG_TYPES, type OrgType } from '../api/client'
import { useAuth } from '../auth'
import { FieldErr, useFieldErrors } from '../components/FormBits'
import { MapPicker, type LatLng } from '../components/MapPicker'
import { errorBox, input, primaryBtn } from '../ui'

export function Onboarding() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const navigate = useNavigate()
  const [type, setType] = useState<OrgType>('restaurant')
  const [nameBn, setNameBn] = useState('')
  const [nameEn, setNameEn] = useState('')
  const [address, setAddress] = useState('')
  const [zone, setZone] = useState('')
  const [phone, setPhone] = useState('')
  const [phoneAlt, setPhoneAlt] = useState('')
  const [pin, setPin] = useState<LatLng | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const fe = useFieldErrors()

  if (!user) return <Navigate to="/login" replace />

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!pin) return setError('pin_required')
    setBusy(true)
    setError(null)
    fe.clear()
    try {
      await api.createOrg({
        type,
        name_bn: nameBn.trim(),
        name_en: nameEn.trim() || undefined,
        address: address.trim(),
        zone: zone.trim() || undefined,
        contact_phone: phone.trim(),
        contact_phone_alt: phoneAlt.trim() || undefined,
        ...pin,
      })
      navigate('/', { replace: true })
    } catch (err) {
      setError(
        err instanceof ApiError ? (err.status === 422 ? 'invalid_form' : err.code) : 'unknown',
      )
      fe.take(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form ref={fe.ref} onSubmit={onSubmit} className="space-y-5">
      <h2 className="text-2xl font-semibold tracking-tight text-gray-900">
        {t('org.signupTitle')}
      </h2>

      <fieldset className="space-y-2">
        <legend className="mb-2">{t('org.type')}</legend>
        {ORG_TYPES.map((ot) => (
          <label
            key={ot}
            className="flex items-center gap-3 rounded-xl border border-gray-300 px-4 py-3"
          >
            <input type="radio" name="type" checked={type === ot} onChange={() => setType(ot)} />
            {t(`orgType.${ot}`)}
          </label>
        ))}
      </fieldset>

      <label className="block space-y-2">
        <span>{t('org.nameBn')}</span>
        <input
          className={input}
          required
          minLength={2}
{...fe.bind('name_bn')}
          value={nameBn}
          onChange={(e) => setNameBn(e.target.value)}
        />
        <FieldErr fields={fe.fields} name="name_bn" />
      </label>
      <label className="block space-y-2">
        <span>{t('org.nameEn')}</span>
        <input className={input} value={nameEn} onChange={(e) => setNameEn(e.target.value)} />
      </label>

      <div className="space-y-2">
        <span>{t('org.pin')}</span>
        <MapPicker value={pin} onChange={setPin} />
      </div>

      <label className="block space-y-2">
        <span>{t('org.address')}</span>
        <textarea
          className={input}
          required
          minLength={5}
          rows={2}
{...fe.bind('address')}
          value={address}
          onChange={(e) => setAddress(e.target.value)}
        />
        <FieldErr fields={fe.fields} name="address" />
      </label>
      <label className="block space-y-2">
        <span>{t('org.zone')}</span>
        <input
          className={input}
{...fe.bind('zone')}
          value={zone}
          placeholder={t('org.zonePlaceholder')}
          onChange={(e) => setZone(e.target.value)}
        />
        <FieldErr fields={fe.fields} name="zone" />
      </label>

      <label className="block space-y-2">
        <span>{t('org.contactPhone')}</span>
        <input
          className={input}
          type="tel"
          inputMode="tel"
          autoComplete="tel"
          required
          maxLength={32}
          placeholder="01XXXXXXXXX"
{...fe.bind('contact_phone')}
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
        />
        <FieldErr fields={fe.fields} name="contact_phone" />
        <span className="block text-sm text-gray-500">{t('org.contactPhoneHint')}</span>
      </label>
      <label className="block space-y-2">
        <span>{t('org.contactPhoneAlt')}</span>
        <input
          className={input}
          type="tel"
          inputMode="tel"
          maxLength={32}
          placeholder="01XXXXXXXXX"
{...fe.bind('contact_phone_alt')}
          value={phoneAlt}
          onChange={(e) => setPhoneAlt(e.target.value)}
        />
        <FieldErr fields={fe.fields} name="contact_phone_alt" />
      </label>

      {error && (
        <p role="alert" className={errorBox}>
          {t(`errors.${error}`, { defaultValue: t('errors.unknown') })}
        </p>
      )}
      <button type="submit" disabled={busy} className={primaryBtn}>
        {t('org.submit')}
      </button>
    </form>
  )
}

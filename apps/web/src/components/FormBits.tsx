import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../api/client'
import { errorBox, input } from '../ui'

/** Props a Field hands its input: the label points at `id`, the hint describes it. */
export type FieldProps = { id: string; 'aria-describedby'?: string }

export function Field({
  label,
  hint,
  children,
}: {
  label: string
  hint?: string
  children: (input: FieldProps) => ReactNode
}) {
  const id = useId()
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block font-medium text-gray-800">
        {label}
      </label>
      {children({ id, 'aria-describedby': hint ? `${id}-hint` : undefined })}
      {hint && (
        <p id={`${id}-hint`} className="text-sm text-gray-500">
          {hint}
        </p>
      )}
    </div>
  )
}

export function FormError({ code }: { code: string | null }) {
  const { t } = useTranslation()
  if (!code) return null
  return (
    <p role="alert" className={errorBox}>
      {t(`errors.${code}`, { defaultValue: t('errors.unknown') })}
    </p>
  )
}

export function Notice({ children }: { children: ReactNode }) {
  return (
    <p
      role="status"
      className="rounded-lg border border-green-200 bg-green-50 px-3 py-2 text-green-900"
    >
      {children}
    </p>
  )
}

type PasswordProps = {
  label: string
  value: string
  onChange: (v: string) => void
  autoComplete: 'current-password' | 'new-password'
  hint?: string
}

/** Password field with a show/hide toggle and a caps-lock warning. */
export function PasswordInput({ label, value, onChange, autoComplete, hint }: PasswordProps) {
  const { t } = useTranslation()
  const [shown, setShown] = useState(false)
  const [caps, setCaps] = useState(false)
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => setCaps(e.getModifierState('CapsLock'))
  return (
    <div className="space-y-1.5">
      <Field label={label} hint={hint}>
        {(field) => (
          <span className="relative block">
            <input
              {...field}
              className={`${input} pr-20`}
              type={shown ? 'text' : 'password'}
              autoComplete={autoComplete}
              maxLength={128}
              required
              value={value}
              onChange={(e) => onChange(e.target.value)}
              onKeyDown={onKey}
              onKeyUp={onKey}
              onBlur={() => setCaps(false)}
            />
            <button
              type="button"
              className="absolute inset-y-0 right-0 rounded-r-lg px-3 text-sm font-medium text-green-800 hover:bg-green-50"
              aria-pressed={shown}
              onClick={() => setShown((s) => !s)}
            >
              {shown ? t('password.hide') : t('password.show')}
            </button>
          </span>
        )}
      </Field>
      {caps && (
        <p role="status" className="text-sm font-medium text-amber-800">
          {t('password.capsLock')}
        </p>
      )}
    </div>
  )
}

// Pydantic error type -> errors.field.<key> (W3).
const FIELD_MSG: Record<string, string> = {
  missing: 'missing',
  string_too_short: 'too_short',
  string_too_long: 'too_long',
  greater_than: 'too_small',
  greater_than_equal: 'too_small',
  less_than: 'too_large',
  less_than_equal: 'too_large',
}

/** Server-side (422) field errors for one form: `bind(name)` on the input, `<FieldErr>` under
 * it. The first invalid field inside `ref` gets focus when errors arrive. */
export function useFieldErrors<T extends HTMLElement = HTMLFormElement>() {
  const [fields, setFields] = useState<Record<string, string>>({})
  const ref = useRef<T>(null)
  useEffect(() => {
    ref.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [fields])
  return {
    fields,
    ref,
    take: (e: unknown) => setFields(e instanceof ApiError ? e.fields : {}),
    clear: () => setFields({}),
    bind: (name: string) =>
      name in fields
        ? { name, 'aria-invalid': true as const, 'aria-describedby': `fe-${name}` }
        : { name },
  }
}

export function FieldErr({ fields, name }: { fields: Record<string, string>; name: string }) {
  const { t } = useTranslation()
  if (!(name in fields)) return null
  return (
    <span id={`fe-${name}`} className="block text-sm text-red-700">
      {t(`errors.field.${FIELD_MSG[fields[name]] ?? 'invalid'}`)}
    </span>
  )
}

import { createContext, use, useEffect, useRef, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { api, ApiError, hadSession, isAborted, onUnauthorized, refresh, type User } from './api/client'
import { useFieldErrors } from './components/FormBits'
import { forgetPush } from './push'

type AuthState = {
  user: User | null
  ready: boolean
  setUser: (u: User | null) => void
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  // Never signed in on this browser: nothing to restore, render at once.
  const [ready, setReady] = useState(() => !hadSession())
  const navigate = useNavigate()
  const signedIn = useRef(false)
  useEffect(() => {
    signedIn.current = user !== null
  }, [user])

  useEffect(() => {
    if (!hadSession()) return
    void refresh().then((u) => {
      setUser(u)
      setReady(true)
    })
  }, [])

  // The refresh cookie expired or was revoked mid-session: back to login, saying why.
  useEffect(() => {
    onUnauthorized(() => {
      if (!signedIn.current) return // logged-out visitors just see the page's own error
      signedIn.current = false
      setUser(null)
      void navigate('/login?expired=1', { replace: true })
    })
    return () => onUnauthorized(null)
  }, [navigate])

  async function logout() {
    await api.logout(await forgetPush()) // this device stops getting the user's notifications
    setUser(null)
  }

  return <AuthContext value={{ user, ready, setUser, logout }}>{children}</AuthContext>
}

export function useAuth(): AuthState {
  const ctx = use(AuthContext)
  if (!ctx) throw new Error('useAuth outside AuthProvider')
  return ctx
}

// Client-side mirrors of the API's rules (app/services/auth.py), so most mistakes show before
// a round trip. The server still decides: it also rejects the 10k most common passwords.
export const USERNAME_RE = /^[a-z0-9_.]{3,30}$/
export const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/

export function passwordProblem(password: string, username = '', email = ''): string | null {
  const n = [...password].length // code points, like Python's len()
  const low = password.toLowerCase()
  const same = [username, email].some((v) => v && low === v.trim().toLowerCase())
  return n < 10 || n > 128 || same ? 'password_weak' : null
}

/** Busy flag + translated error code (+ 422 field errors in `fe`) around one form action. */
export function useSubmit() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fe = useFieldErrors()
  async function run(fn: () => Promise<void>) {
    setBusy(true)
    setError(null)
    fe.clear()
    try {
      await fn()
    } catch (e) {
      if (!isAborted(e)) setError(e instanceof ApiError ? e.code : 'unknown')
      fe.take(e)
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, setError, run, fe }
}

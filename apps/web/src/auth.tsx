import { createContext, use, useEffect, useState, type ReactNode } from 'react'
import { api, ApiError, refresh, type User } from './api/client'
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
  const [ready, setReady] = useState(false)

  useEffect(() => {
    void refresh().then((u) => {
      setUser(u)
      setReady(true)
    })
  }, [])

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

/** Busy flag + translated error code around one async form action. */
export function useSubmit() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function run(fn: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e instanceof ApiError ? e.code : 'unknown')
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, setError, run }
}

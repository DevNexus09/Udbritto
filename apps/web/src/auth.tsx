import { createContext, use, useEffect, useState, type ReactNode } from 'react'
import { api, refresh, type User } from './api/client'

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
    await api.logout()
    setUser(null)
  }

  return <AuthContext value={{ user, ready, setUser, logout }}>{children}</AuthContext>
}

export function useAuth(): AuthState {
  const ctx = use(AuthContext)
  if (!ctx) throw new Error('useAuth outside AuthProvider')
  return ctx
}

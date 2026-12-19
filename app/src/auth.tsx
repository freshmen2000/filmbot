import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, applyTokens, dropSession, setLoggedOutHandler, setSession, type Me, type Tokens } from './api'
import { loadSession } from './storage'

type State = { status: 'loading' } | { status: 'out' } | { status: 'in'; me: Me }

interface AuthCtx {
  state: State
  signIn: (t: Tokens) => Promise<void>
  reloadMe: () => Promise<void>
  signOut: () => Promise<void>
  deleteAccount: () => Promise<void>
}

const Ctx = createContext<AuthCtx | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State>({ status: 'loading' })

  const reloadMe = useCallback(async () => {
    try {
      setState({ status: 'in', me: await api.me() })
    } catch {
      await dropSession()
      setState({ status: 'out' })
    }
  }, [])

  useEffect(() => {
    setLoggedOutHandler(() => setState({ status: 'out' }))
    ;(async () => {
      const saved = await loadSession()
      if (!saved) return setState({ status: 'out' })
      setSession(saved)
      await reloadMe()
    })()
  }, [reloadMe])

  const signIn = useCallback(
    async (t: Tokens) => {
      await applyTokens(t)
      await reloadMe()
    },
    [reloadMe],
  )

  const signOut = useCallback(async () => {
    await api.logout()
    await dropSession()
    setState({ status: 'out' })
  }, [])

  const deleteAccount = useCallback(async () => {
    await api.deleteMe()
    await dropSession()
    setState({ status: 'out' })
  }, [])

  return <Ctx.Provider value={{ state, signIn, reloadMe, signOut, deleteAccount }}>{children}</Ctx.Provider>
}

export function useAuth(): AuthCtx {
  const ctx = useContext(Ctx)
  if (!ctx) throw new Error('useAuth вне AuthProvider')
  return ctx
}

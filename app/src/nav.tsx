import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { App } from '@capacitor/app'
import { Preferences } from '@capacitor/preferences'
import type { Item } from './api'

export type Tab = 'home' | 'search' | 'quiz' | 'library' | 'profile'

export type Page =
  | { kind: 'movie'; id: number }
  | { kind: 'person'; id: number }
  | { kind: 'mood' }
  | { kind: 'frames' }
  | { kind: 'recap'; year: number }
  | { kind: 'match' }
  | { kind: 'results'; title: string; summary?: string | null; items: Item[]; cursor: string | null }

interface NavCtx {
  tab: Tab
  setTab: (t: Tab) => void
  stack: Page[]
  push: (p: Page) => void
  pop: () => void
}

const Ctx = createContext<NavCtx | null>(null)
const TAB_KEY = 'kinokot.tab'

export function NavProvider({ children }: { children: ReactNode }) {
  const [tab, setTabState] = useState<Tab>('home')
  const [stack, setStack] = useState<Page[]>([])
  const ref = useRef({ tab, stack })
  ref.current = { tab, stack }

  const push = useCallback((p: Page) => setStack((s) => [...s.slice(-14), p]), [])
  const pop = useCallback(() => setStack((s) => s.slice(0, -1)), [])
  const setTab = useCallback((t: Tab) => {
    setStack([])
    setTabState(t)
    void Preferences.set({ key: TAB_KEY, value: t })
  }, [])

  // После перезапуска (Android выгрузил приложение в фоне) открываем ту же вкладку.
  useEffect(() => {
    Preferences.get({ key: TAB_KEY }).then(({ value }) => {
      if (value && ['home', 'search', 'quiz', 'library', 'profile'].includes(value)) setTabState(value as Tab)
    })
  }, [])

  // Кнопка «назад» Android: закрыть страницу → вернуться на главную → свернуть приложение.
  useEffect(() => {
    const sub = App.addListener('backButton', () => {
      const { tab: t, stack: s } = ref.current
      if (s.length) setStack(s.slice(0, -1))
      else if (t !== 'home') setTabState('home')
      else void App.minimizeApp()
    })
    return () => void sub.then((h) => h.remove())
  }, [])

  return <Ctx.Provider value={{ tab, setTab, stack, push, pop }}>{children}</Ctx.Provider>
}

export function useNav(): NavCtx {
  const ctx = useContext(Ctx)
  if (!ctx) throw new Error('useNav вне NavProvider')
  return ctx
}

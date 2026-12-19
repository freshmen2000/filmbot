import { Capacitor } from '@capacitor/core'
import { clearSession, saveSession, type Session } from './storage'

export const API_URL = (import.meta.env.VITE_API_URL || 'http://192.168.0.128:8090').replace(/\/$/, '')

export type Provider = 'telegram' | 'yandex' | 'vk'

export interface Tokens {
  access_token: string
  refresh_token: string
  account_id: number
}

export interface Me {
  id: number
  display_name: string | null
  avatar_url: string | null
  providers: Provider[]
  telegram_id: number | null
  guest: boolean
}

export interface FlowStart {
  flow_id: string
  open_url: string
  confirm_code: string | null
  expires_in: number
}

export type FlowStatus =
  | { status: 'pending' | 'expired' }
  | { status: 'done'; tokens: Tokens; switched_account: boolean }
  | { status: 'denied' | 'error'; error?: string | null }

export class ApiError extends Error {
  constructor(public status: number, public code: string) {
    super(code)
  }
}

const ERRORS: Record<string, string> = {
  network: 'Нет связи с сервером КиноКота. Проверьте интернет.',
  rate_limited: 'Слишком много попыток. Подождите немного.',
  identity_taken: 'Этот аккаунт уже привязан к другому профилю КиноКота.',
  provider_already_linked: 'Этот способ входа уже привязан.',
  provider_unavailable: 'Этот способ входа сейчас недоступен.',
  provider_error: 'Сервис входа ответил ошибкой. Попробуйте ещё раз.',
  user_denied: 'Вход отменён.',
  access_denied: 'Вход отменён.',
}

export function errorText(e: unknown): string {
  const code = e instanceof ApiError ? e.code : typeof e === 'string' ? e : 'network'
  return ERRORS[code] ?? `Ошибка: ${code}`
}

export const deviceName = () => (Capacitor.getPlatform() === 'web' ? 'Браузер' : 'Android')

// --- сессия и автоматическое обновление токена ---------------------------------------

let session: Session | null = null
let refreshing: Promise<boolean> | null = null
let onLoggedOut: () => void = () => {}

export function setSession(s: Session | null) {
  session = s
}

export function setLoggedOutHandler(fn: () => void) {
  onLoggedOut = fn
}

export async function applyTokens(t: Tokens): Promise<void> {
  session = { access: t.access_token, refresh: t.refresh_token, accountId: t.account_id }
  await saveSession(session)
}

export async function dropSession(): Promise<void> {
  session = null
  await clearSession()
}

async function call(path: string, init: RequestInit = {}, auth = false): Promise<Response> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (auth && session) headers.Authorization = `Bearer ${session.access}`
  try {
    return await fetch(API_URL + path, { ...init, headers })
  } catch {
    throw new ApiError(0, 'network')
  }
}

async function parse<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new ApiError(res.status, (data && data.error) || `http_${res.status}`)
  return data as T
}

/** Один refresh на всех: параллельные запросы ждут один и тот же результат. */
function refreshOnce(): Promise<boolean> {
  if (!refreshing) {
    refreshing = (async () => {
      if (!session) return false
      try {
        const t = await parse<Tokens>(
          await call('/v1/auth/refresh', { method: 'POST', body: JSON.stringify({ refresh_token: session.refresh }) }),
        )
        await applyTokens(t)
        return true
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          await dropSession()
          onLoggedOut()
        }
        return false
      } finally {
        refreshing = null
      }
    })()
  }
  return refreshing
}

async function authed<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res = await call(path, init, true)
  if (res.status === 401 && session && (await refreshOnce())) res = await call(path, init, true)
  return parse<T>(res)
}

// --- эндпоинты --------------------------------------------------------------------

export const api = {
  providers: async () => (await parse<{ providers: string[] }>(await call('/v1/auth/providers'))).providers,

  guest: async () =>
    parse<Tokens>(await call('/v1/auth/guest', { method: 'POST', body: JSON.stringify({ device: deviceName() }) })),

  startFlow: async (provider: Provider, link: boolean) => {
    const init = { method: 'POST', body: JSON.stringify({ provider, link, device: deviceName() }) }
    return link ? authed<FlowStart>('/v1/auth/flows', init) : parse<FlowStart>(await call('/v1/auth/flows', init))
  },

  pollFlow: async (flowId: string) => parse<FlowStatus>(await call(`/v1/auth/flows/${encodeURIComponent(flowId)}`)),

  me: () => authed<Me>('/v1/me'),

  deleteMe: () => authed<void>('/v1/me', { method: 'DELETE' }),

  logout: async () => {
    if (!session) return
    await call('/v1/auth/logout', { method: 'POST', body: JSON.stringify({ refresh_token: session.refresh }) }).catch(
      () => undefined,
    )
  },
}

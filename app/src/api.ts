import { Capacitor } from '@capacitor/core'
import { lang, t } from './i18n'
import { clearSession, saveSession, type Session } from './storage'

export const API_URL = (import.meta.env.VITE_API_URL || 'https://xn--h1adblfb2a.xn--p1ai').replace(/\/$/, '')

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

export interface Item {
  id: number
  title: string
  year: string | number | null
  rating: number | null
  genres: string[]
  overview: string
  poster: string | null
  my_rating?: number | null
  score?: number
}

export interface Paged {
  items: Item[]
  cursor: string | null
}

export interface PersonItem {
  id: number
  name: string
  photo: string | null
  known_for: string[]
}

export interface SearchResult extends Paged {
  kind: 'results' | 'selection' | 'people' | 'empty'
  summary: string | null
  people: PersonItem[]
}

export interface LibStatus {
  status: 'want' | 'watched'
  rating: number | null
}

export interface Movie {
  id: number
  title: string
  original_title: string | null
  year: string | null
  runtime: number | null
  genres: string[]
  countries: string[]
  rating: number
  votes: number
  tagline: string | null
  overview: string
  poster: string | null
  backdrop: string | null
  director: { id: number; name: string } | null
  cast: { id: number; name: string; character: string | null; photo: string | null }[]
  trailer: { key: string; url: string; name: string | null } | null
  facts: string[]
  wiki_url: string | null
  status: LibStatus | null
}

export interface Person {
  id: number
  name: string
  photo: string | null
  bio: string
  birthday: string | null
  place: string | null
  view: 'best' | 'new' | 'films'
  items: Item[]
}

export interface MoodQuestion {
  key: string
  text: string
  multi: boolean
  options: { value: string; label: string }[]
}

export interface Library {
  items: Item[]
  next_page: number | null
  counts: { want: number; watched: number }
  shared_with_bot: boolean
}

export interface LibStats {
  films: number
  minutes: number
  avg_rating: number | null
  top_genre: string | null
  best: { title: string; rating: number } | null
}

export interface FramesResult {
  found: boolean
  sure?: boolean
  frames?: number
  indexed_movies: number
  items: Item[]
}

export interface QuizQuestion {
  qid: string
  kind: string
  text: string
  options: string[]
  image: string | null
  movie_id: number
}

export interface RoomPlayer {
  id: number
  name: string
  score: number
  right: number
  host: boolean
  active: boolean
  answered: boolean
  result: { choice: number | null; points: number } | null
}

export interface Room {
  code: string
  phase: 'lobby' | 'question' | 'reveal' | 'end'
  num: number
  total: number
  is_host: boolean
  joined: boolean
  players: RoomPlayer[]
  my_choice: number | null
  question: { qid: string; text: string; options: string[]; image: string | null; kind: string; time_left: number } | null
  reveal: { correct: number; explain: string; movie_id: number; next_in: number } | null
}

export interface MatchRoom {
  code: string
  phase: 'lobby' | 'swiping'
  source: 'popular' | 'watchlist'
  genre: number | null
  is_host: boolean
  joined: boolean
  total: number
  players: { id: number; name: string; host: boolean; active: boolean; progress: number; done: boolean }[]
  deck: Item[]
  my_pos: number
  my_likes: number[]
  matches: Item[]
  all_done: boolean
  ranking: { movie: Item; likes: number; of: number }[]
}

export interface DigestItem {
  date: string
  kind: 'pick' | 'anniversary' | 'quiz' | 'recap'
  movie_id: number | null
  title: string
  body: string
}

export interface QuizAnswer {
  right: boolean
  correct: number
  explain: string
  movie_id: number
}

/** Картинки приходят относительными адресами (/v1/img/...) — их отдаёт наш сервер. */
export const imgUrl = (p: string | null | undefined): string | undefined =>
  p ? (p.startsWith('/') ? API_URL + p : p) : undefined

export interface Suggestion {
  type: 'movie' | 'person'
  id: number
  title: string
  subtitle: string
  image: string | null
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
  tmdb_unavailable: 'База фильмов сейчас не отвечает. Попробуйте через минуту.',
  vision_unavailable: 'Распознавание кадров сейчас не работает. Попробуйте позже.',
  frames_disabled: 'Поиск по кадру выключен на сервере.',
  frames_index_empty: 'Индекс кадров ещё готовится.',
  bad_image: 'Не получилось прочитать картинку.',
  quiz_unavailable: 'Не получилось придумать вопрос. Попробуйте ещё раз.',
  question_expired: 'Вопрос устарел — берём следующий.',
  not_found: 'Ничего не нашлось.',
  unauthorized: 'Нужно войти заново.',
  account_gone: 'Аккаунт не найден. Войдите заново.',
  room_not_found: 'Комната не найдена. Проверьте код.',
  room_full: 'В комнате уже 10 игроков.',
  room_finished: 'Игра в этой комнате уже закончилась.',
  not_host: 'Это может сделать только ведущий.',
  question_closed: 'Вопрос уже закрыт.',
  not_in_room: 'Вы не в этой комнате.',
  room_busy: 'Сервер занят, попробуйте ещё раз.',
  nothing_found: 'Ничего не нашлось.',
}

export function errorText(e: unknown): string {
  const code = e instanceof ApiError ? e.code : typeof e === 'string' ? e : 'network'
  return ERRORS[code] ? t(ERRORS[code]) : t('Ошибка: {code}', { code })
}

export const deviceName = () => (Capacitor.getPlatform() === 'web' ? t('Браузер') : 'Android')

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
  const headers: Record<string, string> = { 'Content-Type': 'application/json', 'X-Lang': lang() }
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

  // --- фильмы ---
  feed: () => authed<{ sections: { key: string; title: string; items: Item[] }[] }>('/v1/feed'),
  random: () => authed<Item>('/v1/random'),
  suggest: (q: string) => authed<{ items: Suggestion[] }>(`/v1/suggest?q=${encodeURIComponent(q)}`),
  search: (q: string) => authed<SearchResult>(`/v1/search?q=${encodeURIComponent(q)}`),
  more: (cursor: string) => authed<Paged>(`/v1/more?cursor=${encodeURIComponent(cursor)}`),
  moodQuestions: () => authed<{ questions: MoodQuestion[] }>('/v1/mood'),
  mood: (answers: Record<string, string | string[]>) =>
    authed<Paged>('/v1/mood', { method: 'POST', body: JSON.stringify(answers) }),
  movie: (id: number) => authed<Movie>(`/v1/movies/${id}`),
  similar: (id: number) => authed<{ items: Item[] }>(`/v1/movies/${id}/similar`),
  person: (id: number, view: Person['view'] = 'best') => authed<Person>(`/v1/people/${id}?view=${view}`),
  library: (status: 'want' | 'watched', page = 0) => authed<Library>(`/v1/library?status=${status}&page=${page}`),
  libraryStats: () => authed<LibStats>('/v1/library/stats'),
  setStatus: (id: number, body: { status?: 'want' | 'watched'; rating?: number }) =>
    authed<LibStatus>(`/v1/library/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  removeFromLibrary: (id: number) => authed<void>(`/v1/library/${id}`, { method: 'DELETE' }),
  frames: (images: string[]) =>
    authed<FramesResult>('/v1/frames', { method: 'POST', body: JSON.stringify({ images }) }),
  quizQuestion: (exclude: number[]) => authed<QuizQuestion>(`/v1/quiz/question?exclude=${exclude.join(',')}`),
  quizAnswer: (qid: string, choice: number) =>
    authed<QuizAnswer>('/v1/quiz/answer', { method: 'POST', body: JSON.stringify({ qid, choice }) }),

  // --- онлайн-квиз ---
  roomCreate: (total: number, name?: string) =>
    authed<Room>('/v1/rooms', { method: 'POST', body: JSON.stringify({ total, name: name || null }) }),
  roomJoin: (code: string, name?: string) =>
    authed<Room>(`/v1/rooms/${encodeURIComponent(code)}/join`, { method: 'POST', body: JSON.stringify({ name: name || null }) }),
  room: (code: string) => authed<Room>(`/v1/rooms/${encodeURIComponent(code)}`),
  roomStart: (code: string) => authed<Room>(`/v1/rooms/${encodeURIComponent(code)}/start`, { method: 'POST' }),
  roomAnswer: (code: string, qid: string, choice: number) =>
    authed<Room>(`/v1/rooms/${encodeURIComponent(code)}/answer`, { method: 'POST', body: JSON.stringify({ qid, choice }) }),
  roomLeave: (code: string) => authed<{ ok: boolean }>(`/v1/rooms/${encodeURIComponent(code)}/leave`, { method: 'POST' }),
  roomKick: (code: string, player: number) =>
    authed<Room>(`/v1/rooms/${encodeURIComponent(code)}/kick`, { method: 'POST', body: JSON.stringify({ player }) }),

  matchCreate: (source: string, genre: number | null, name?: string) =>
    authed<MatchRoom>('/v1/match', { method: 'POST', body: JSON.stringify({ source, genre, name: name || null }) }),
  matchJoin: (code: string, name?: string) =>
    authed<MatchRoom>(`/v1/match/${encodeURIComponent(code)}/join`, { method: 'POST', body: JSON.stringify({ name: name || null }) }),
  match: (code: string) => authed<MatchRoom>(`/v1/match/${encodeURIComponent(code)}`),
  matchStart: (code: string) => authed<MatchRoom>(`/v1/match/${encodeURIComponent(code)}/start`, { method: 'POST' }),
  matchSwipe: (code: string, movie_id: number, like: boolean) =>
    authed<MatchRoom>(`/v1/match/${encodeURIComponent(code)}/swipe`, { method: 'POST', body: JSON.stringify({ movie_id, like }) }),
  matchLeave: (code: string) => authed<{ ok: boolean }>(`/v1/match/${encodeURIComponent(code)}/leave`, { method: 'POST' }),

  recap: (year: number) => authed<{ year: number; films: number; slides: string[] }>(`/v1/recap/${year}`),

  digest: (dates: string[]) => authed<{ items: DigestItem[] }>(`/v1/digest?dates=${dates.join(',')}`),

  logout: async () => {
    if (!session) return
    await call('/v1/auth/logout', { method: 'POST', body: JSON.stringify({ refresh_token: session.refresh }) }).catch(
      () => undefined,
    )
  },
}

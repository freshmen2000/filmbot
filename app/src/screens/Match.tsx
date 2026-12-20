import { useCallback, useEffect, useRef, useState } from 'react'
import { Preferences } from '@capacitor/preferences'
import { AppLauncher } from '@capacitor/app-launcher'
import { Capacitor } from '@capacitor/core'
import { ApiError, api, errorText, imgUrl, type Item, type MatchRoom } from '../api'
import { useAuth } from '../auth'
import { t } from '../i18n'
import { useNav } from '../nav'
import { Loading, PageHeader } from '../ui'

/**
 * «Что смотрим вместе»: комната по коду, все свайпают одну колоду. Совпадение — фильм, который лайкнули все.
 */

const CODE_KEY = 'kinokot.match'
const NAME_KEY = 'kinokot.room.name'
const SITE = 'https://xn--h1adblfb2a.xn--p1ai'
const GENRES: [number, string][] = [
  [35, 'комедия'], [28, 'боевик'], [18, 'драма'], [878, 'фантастика'], [53, 'триллер'], [27, 'ужасы'],
  [10749, 'мелодрама'], [16, 'мультфильм'], [12, 'приключения'], [80, 'криминал'], [9648, 'детектив'], [14, 'фэнтези'],
]

export default function Match() {
  const { state } = useAuth()
  const { push } = useNav()
  const [code, setCode] = useState<string | null>(null)
  const [room, setRoom] = useState<MatchRoom | null>(null)
  const [ready, setReady] = useState(false)
  const [name, setName] = useState('')
  const [source, setSource] = useState<'popular' | 'watchlist'>('watchlist')
  const [genre, setGenre] = useState<number | null>(null)
  const [joinCode, setJoinCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [pos, setPos] = useState(0)
  const [newMatch, setNewMatch] = useState<Item | null>(null)
  const known = useRef<Set<number>>(new Set())
  const [drag, setDrag] = useState(0)
  const start = useRef<number | null>(null)

  useEffect(() => {
    Promise.all([Preferences.get({ key: CODE_KEY }), Preferences.get({ key: NAME_KEY })]).then(([c, n]) => {
      if (c.value) setCode(c.value)
      setName(n.value || (state.status === 'in' ? state.me.display_name ?? '' : ''))
      setReady(true)
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const loaded = useRef(false)
  const apply = useCallback((r: MatchRoom) => {
    setRoom(r)
    setPos((p) => Math.max(p, r.my_pos))
    const fresh = r.matches.filter((m) => !known.current.has(m.id))
    if (loaded.current && fresh.length) setNewMatch(fresh[fresh.length - 1])  // первое открытие — без всплывашки
    loaded.current = true
    r.matches.forEach((m) => known.current.add(m.id))
  }, [])

  const forget = useCallback(async () => {
    setRoom(null)
    setCode(null)
    setPos(0)
    known.current = new Set()
    await Preferences.remove({ key: CODE_KEY })
  }, [])

  useEffect(() => {
    if (!code) return
    let alive = true
    const tick = async () => {
      try {
        const r = await api.match(code)
        if (!alive) return
        if (!r.joined) return void forget()
        apply(r)
      } catch (e) {
        if (alive && e instanceof ApiError && e.status === 404) {
          setErr(errorText(e))
          void forget()
        }
      }
    }
    void tick()
    const id = setInterval(tick, 2000)
    return () => {
      alive = false
      clearInterval(id)
    }
  }, [code, apply, forget])

  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    setErr(null)
    try {
      await fn()
    } catch (e) {
      setErr(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  const enter = async (r: MatchRoom) => {
    apply(r)
    setCode(r.code)
    await Preferences.set({ key: CODE_KEY, value: r.code })
    if (name.trim()) await Preferences.set({ key: NAME_KEY, value: name.trim() })
  }
  const leave = async () => {
    if (!window.confirm(t('Выйти из комнаты?'))) return
    if (code) await api.matchLeave(code).catch(() => undefined)
    await forget()
  }
  const invite = async (c: string) => {
    const text = `${t('Выбираем, что посмотреть, в КиноКоте! Код комнаты: {code}', { code: c })}\n${t('Открой КиноКот → «Вместе» → «Войти по коду»')}`
    const url = `https://t.me/share/url?url=${encodeURIComponent(SITE)}&text=${encodeURIComponent(text)}`
    if (Capacitor.isNativePlatform()) await AppLauncher.openUrl({ url }).catch(() => window.open(url, '_blank'))
    else window.open(url, '_blank')
  }

  if (!ready) return <Loading />

  // --- создание / вход ---------------------------------------------------------------------
  if (!code || !room) {
    if (code && !room) return <Loading />
    return (
      <div className="screen-body">
        <PageHeader title={t('🍿 Что смотрим вместе')} />
        <p className="muted">
          {t('Каждый листает одни и те же фильмы на своём телефоне: ❤️ — хочу, ✕ — нет. Как только всем понравился один фильм — совпадение!')}
        </p>
        <section className="card">
          <h3>{t('Ваше имя в игре')}</h3>
          <div className="player-row">
            <input value={name} maxLength={24} placeholder={t('Игрок')} onChange={(e) => setName(e.target.value)} />
          </div>
        </section>
        <section className="card">
          <h3>{t('Откуда брать фильмы')}</h3>
          <div className="segmented">
            <button className={source === 'watchlist' ? 'on' : ''} onClick={() => setSource('watchlist')}>
              {t('Наши «Хочу посмотреть»')}
            </button>
            <button className={source === 'popular' ? 'on' : ''} onClick={() => setSource('popular')}>
              {t('Популярное')}
            </button>
          </div>
          <p className="fine">
            {source === 'watchlist'
              ? t('Общая колода из списков всех участников. Если там мало фильмов, добавим популярные.')
              : t('Хорошие популярные фильмы, можно выбрать жанр.')}
          </p>
          <div className="chips">
            <button className={`chip ${genre === null ? 'on' : ''}`} onClick={() => setGenre(null)}>
              {t('Любой жанр')}
            </button>
            {GENRES.map(([id, g]) => (
              <button key={id} className={`chip ${genre === id ? 'on' : ''}`} onClick={() => setGenre(id)}>
                {t(g)}
              </button>
            ))}
          </div>
          <button
            className="btn accent wide"
            disabled={busy}
            onClick={() => run(async () => enter(await api.matchCreate(source, genre, name.trim())))}
          >
            {busy ? t('Создаю комнату…') : t('Создать комнату')}
          </button>
        </section>
        <section className="card">
          <h3>{t('Войти по коду')}</h3>
          <div className="player-row">
            <input
              className="code-input"
              value={joinCode}
              maxLength={4}
              placeholder="ABCD"
              autoCapitalize="characters"
              onChange={(e) => setJoinCode(e.target.value.toUpperCase().replace(/[^A-Z]/g, ''))}
            />
            <button
              className="btn accent small"
              disabled={busy || joinCode.length !== 4}
              onClick={() => run(async () => enter(await api.matchJoin(joinCode, name.trim())))}
            >
              {t('Войти')}
            </button>
          </div>
        </section>
        {err && <p className="error">{err}</p>}
      </div>
    )
  }

  const header = (
    <div className="quiz-top">
      <span className="room-code-small">#{room.code}</span>
      <span>{room.phase === 'swiping' ? `${Math.min(pos, room.total)}/${room.total}` : ''}</span>
      <button className="link" onClick={leave}>
        {t('Выйти')}
      </button>
    </div>
  )

  // --- лобби -----------------------------------------------------------------------------------
  if (room.phase === 'lobby') {
    return (
      <div className="screen-body">
        {header}
        <div className="handoff">
          <p className="muted">{t('Код комнаты')}</p>
          <div className="room-code">{room.code}</div>
          <p className="muted">{t('Пусть остальные откроют КиноКот → «Вместе» → «Войти по коду».')}</p>
          <button className="btn small accent" onClick={() => invite(room.code)}>
            {t('📨 Пригласить в Telegram')}
          </button>
        </div>
        <section className="card">
          <h3>{t('В комнате ({n})', { n: room.players.length })}</h3>
          {room.players.map((p) => (
            <div key={p.id} className={`player-row ${p.active ? '' : 'dim'}`}>
              <span className="room-name">
                {p.name}
                {p.host && <small> · {t('ведущий')}</small>}
              </span>
            </div>
          ))}
        </section>
        {err && <p className="error">{err}</p>}
        {room.is_host ? (
          <button className="btn accent wide" disabled={busy} onClick={() => run(async () => apply(await api.matchStart(room.code)))}>
            {busy ? t('Собираю колоду…') : t('Начать — все в сборе')}
          </button>
        ) : (
          <p className="muted center-text">{t('Ждём, когда ведущий начнёт…')}</p>
        )}
      </div>
    )
  }

  // --- свайпы -----------------------------------------------------------------------------------
  const card = room.deck[pos]
  const swipe = (like: boolean) => {
    if (!card) return
    setPos((p) => p + 1)
    setDrag(0)
    api.matchSwipe(room.code, card.id, like).then(apply).catch((e) => setErr(errorText(e)))
  }
  const others = room.players.filter((p) => p.done).length

  return (
    <div className="screen-body match">
      {header}
      {card ? (
        <>
          <div
            className="match-card"
            style={{ transform: `translateX(${drag}px) rotate(${drag / 20}deg)` }}
            onPointerDown={(e) => (start.current = e.clientX)}
            onPointerMove={(e) => start.current !== null && setDrag(e.clientX - start.current)}
            onPointerUp={() => {
              start.current = null
              if (drag > 90) swipe(true)
              else if (drag < -90) swipe(false)
              else setDrag(0)
            }}
            onPointerCancel={() => {
              start.current = null
              setDrag(0)
            }}
          >
            {imgUrl(card.poster) && <img src={imgUrl(card.poster)} alt="" draggable={false} />}
            <div className="match-info">
              <h2>{card.title}</h2>
              <p className="muted">
                {[card.year, card.rating ? `★ ${card.rating}` : null, card.genres.join(', ')].filter(Boolean).join(' · ')}
              </p>
              <p className="match-overview">{card.overview}</p>
            </div>
            {drag > 40 && <span className="match-stamp like">❤️</span>}
            {drag < -40 && <span className="match-stamp nope">✕</span>}
          </div>
          <div className="match-buttons">
            <button className="match-btn nope" aria-label={t('Не хочу')} onClick={() => swipe(false)}>
              ✕
            </button>
            <button className="match-btn info" aria-label={t('О фильме')} onClick={() => push({ kind: 'movie', id: card.id })}>
              ℹ
            </button>
            <button className="match-btn like" aria-label={t('Хочу')} onClick={() => swipe(true)}>
              ❤️
            </button>
          </div>
        </>
      ) : (
        <div className="card center-text">
          <h3>{room.all_done ? t('Все досмотрели колоду') : t('Вы всё пролистали!')}</h3>
          {!room.all_done && (
            <p className="muted">{t('Ждём остальных: закончили {a} из {n}', { a: others, n: room.players.length })}</p>
          )}
          {room.all_done && !room.matches.length && room.ranking.length > 0 && (
            <>
              <p className="muted">{t('Полного совпадения нет, но вот что понравилось больше всего:')}</p>
              {room.ranking.map((x) => (
                <button key={x.movie.id} className="match-row" onClick={() => push({ kind: 'movie', id: x.movie.id })}>
                  {imgUrl(x.movie.poster) && <img src={imgUrl(x.movie.poster)} alt="" />}
                  <span>{x.movie.title}</span>
                  <b>❤️ {x.likes}/{x.of}</b>
                </button>
              ))}
            </>
          )}
          {room.all_done && room.is_host && (
            <button className="btn ghost wide" disabled={busy} onClick={() => run(async () => {
              setPos(0)
              known.current = new Set()
              apply(await api.matchStart(room.code))
            })}>
              {t('🔁 Новая колода')}
            </button>
          )}
        </div>
      )}

      {room.matches.length > 0 && (
        <section className="card">
          <h3>{t('🎉 Совпадения ({n})', { n: room.matches.length })}</h3>
          {room.matches.map((m) => (
            <button key={m.id} className="match-row" onClick={() => push({ kind: 'movie', id: m.id })}>
              {imgUrl(m.poster) && <img src={imgUrl(m.poster)} alt="" />}
              <span>{m.title}</span>
              <b>{m.year}</b>
            </button>
          ))}
        </section>
      )}

      <p className="fine center-text">
        {room.players.map((p) => `${p.name} ${p.progress}/${room.total}`).join(' · ')}
      </p>
      {err && <p className="error">{err}</p>}

      {newMatch && (
        <div className="match-pop" onClick={() => setNewMatch(null)}>
          <div className="match-pop-card" onClick={(e) => e.stopPropagation()}>
            <h2>{t('🎉 Совпадение!')}</h2>
            <p className="muted">{t('Этот фильм хотят посмотреть все')}</p>
            {imgUrl(newMatch.poster) && <img src={imgUrl(newMatch.poster)} alt="" />}
            <h3>{newMatch.title}</h3>
            <div className="actions-row">
              <button className="btn accent small" onClick={() => { push({ kind: 'movie', id: newMatch.id }); setNewMatch(null) }}>
                {t('О фильме')}
              </button>
              <button className="btn ghost small" onClick={() => setNewMatch(null)}>
                {t('Листать дальше')}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

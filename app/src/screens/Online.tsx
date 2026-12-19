import { useCallback, useEffect, useRef, useState } from 'react'
import { Preferences } from '@capacitor/preferences'
import { AppLauncher } from '@capacitor/app-launcher'
import { Capacitor } from '@capacitor/core'
import { ApiError, api, errorText, imgUrl, type Room } from '../api'
import { useAuth } from '../auth'
import { t } from '../i18n'
import { useNav } from '../nav'
import { Loading } from '../ui'

/**
 * Онлайн-квиз: комната по коду из 4 букв, у каждого свой телефон.
 * Сервер ведёт игру сам (таймер 20 с, очки за скорость), приложение раз в секунду спрашивает состояние.
 */

const CODE_KEY = 'kinokot.room'
const NAME_KEY = 'kinokot.room.name'
const SITE = 'https://xn--h1adblfb2a.xn--p1ai'
const TOTALS = [5, 10, 15]
const COLORS = ['#ffb347', '#2aabee', '#ff6b9a', '#7bd88f', '#b48cff', '#ffd166', '#4dd0e1', '#ff8a65', '#c5e1a5', '#f48fb1']

export async function savedRoom(): Promise<string | null> {
  const { value } = await Preferences.get({ key: CODE_KEY })
  return value || null
}

export default function Online({ onExit, initialCode }: { onExit: () => void; initialCode?: string | null }) {
  const { state } = useAuth()
  const { push } = useNav()
  const [code, setCode] = useState<string | null>(initialCode ?? null)
  const [room, setRoom] = useState<Room | null>(null)
  const [name, setName] = useState('')
  const [total, setTotal] = useState(10)
  const [joinCode, setJoinCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [offline, setOffline] = useState(false)
  const [copied, setCopied] = useState(false)
  const [now, setNow] = useState(Date.now())
  const deadline = useRef(0)

  useEffect(() => {
    Preferences.get({ key: NAME_KEY }).then(({ value }) => {
      const me = state.status === 'in' ? state.me.display_name : null
      setName(value || me || '')
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const enter = useCallback(async (r: Room) => {
    setRoom(r)
    setCode(r.code)
    await Preferences.set({ key: CODE_KEY, value: r.code })
    if (name.trim()) await Preferences.set({ key: NAME_KEY, value: name.trim() })
  }, [name])

  const forget = useCallback(async () => {
    setRoom(null)
    setCode(null)
    await Preferences.remove({ key: CODE_KEY })
  }, [])

  const apply = (r: Room) => {
    setRoom(r)
    const left = r.question?.time_left ?? r.reveal?.next_in ?? 0
    deadline.current = Date.now() + left * 1000
  }

  // Опрос состояния комнаты раз в секунду
  useEffect(() => {
    if (!code) return
    let alive = true
    const tick = async () => {
      try {
        const r = await api.room(code)
        if (!alive) return
        if (!r.joined) {
          await forget() // нас выгнали или мы вышли с другого устройства
          return
        }
        apply(r)
        setOffline(false)
      } catch (e) {
        if (!alive) return
        if (e instanceof ApiError && e.status === 404) {
          await forget()
          setErr(errorText(e))
        } else setOffline(true)
      }
    }
    void tick()
    const id = setInterval(tick, 1000)
    return () => {
      alive = false
      clearInterval(id)
    }
  }, [code, forget])

  // Секунды на экране тикают сами, между ответами сервера
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 250)
    return () => clearInterval(id)
  }, [])
  const secondsLeft = Math.max(0, Math.ceil((deadline.current - now) / 1000))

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

  const create = () => run(async () => enter(await api.roomCreate(total, name.trim())))
  const join = () => run(async () => enter(await api.roomJoin(joinCode.trim().toUpperCase(), name.trim())))
  const startGame = () => code && run(async () => apply(await api.roomStart(code)))
  const answer = (i: number) =>
    room?.question && code && run(async () => apply(await api.roomAnswer(code, room.question!.qid, i)))
  const leave = async () => {
    if (!window.confirm(t('Выйти из комнаты?'))) return
    if (code) await api.roomLeave(code).catch(() => undefined)
    await forget()
    onExit()
  }
  const kick = (id: number, who: string) =>
    code && window.confirm(t('Выгнать {name}?', { name: who })) && run(async () => apply(await api.roomKick(code, id)))

  const inviteText = (c: string) =>
    `${t('Сыграем в КиноКвиз? Код комнаты: {code}', { code: c })}\n${t('Открой КиноКот → Квиз → Онлайн с друзьями и введи код {code}', { code: c })}`
  const shareTelegram = async (c: string) => {
    const url = `https://t.me/share/url?url=${encodeURIComponent(SITE)}&text=${encodeURIComponent(inviteText(c))}`
    if (Capacitor.isNativePlatform()) await AppLauncher.openUrl({ url }).catch(() => window.open(url, '_blank'))
    else window.open(url, '_blank')
  }
  const copy = async (c: string) => {
    try {
      await navigator.clipboard.writeText(inviteText(c))
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      /* буфер обмена недоступен — ничего страшного */
    }
  }

  // --- вход в комнату ------------------------------------------------------------------
  if (!code) {
    return (
      <div className="screen-body">
        <div className="row-head">
          <h1>{t('🌐 Онлайн-квиз')}</h1>
          <button className="link" onClick={onExit}>
            {t('Отмена')}
          </button>
        </div>
        <p className="muted">{t('Каждый на своём телефоне — по коду комнаты, хоть из разных городов.')}</p>
        <section className="card">
          <h3>{t('Ваше имя в игре')}</h3>
          <div className="player-row">
            <input value={name} maxLength={24} placeholder={t('Игрок')} onChange={(e) => setName(e.target.value)} />
          </div>
        </section>
        <section className="card">
          <h3>{t('Вопросов в игре')}</h3>
          <div className="segmented">
            {TOTALS.map((n) => (
              <button key={n} className={total === n ? 'on' : ''} onClick={() => setTotal(n)}>
                {n}
              </button>
            ))}
          </div>
          <button className="btn accent wide" disabled={busy} onClick={create}>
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
            <button className="btn accent small" disabled={busy || joinCode.length !== 4} onClick={join}>
              {busy ? t('Вхожу…') : t('Войти')}
            </button>
          </div>
        </section>
        {err && <p className="error">{err}</p>}
      </div>
    )
  }

  if (!room) return <Loading text={offline ? t('Нет связи — переподключаюсь…') : t('Загружаю…')} />

  const players = room.players
  const active = players.filter((p) => p.active)
  const colorOf = (id: number) => COLORS[Math.abs(id) % COLORS.length]
  const header = (
    <div className="quiz-top">
      <span className="room-code-small">#{room.code}</span>
      {room.phase !== 'lobby' && room.phase !== 'end' && <span>{t('Вопрос {n}/{total}', { n: room.num, total: room.total })}</span>}
      <button className="link" onClick={leave}>
        {t('Выйти')}
      </button>
    </div>
  )
  const table = (withPoints: boolean) => (
    <div className="card board">
      {players.map((p, i) => (
        <div key={p.id} className={`board-row ${p.active ? '' : 'dim'}`}>
          <span>{i === 0 && p.score > 0 ? '🥇' : i === 1 && p.score > 0 ? '🥈' : i === 2 && p.score > 0 ? '🥉' : `${i + 1}.`}</span>
          <span className="room-name">
            <span className="dot" style={{ background: colorOf(p.id) }} />
            {p.name}
            {p.host && <small> · {t('ведущий')}</small>}
            {!p.active && <small> · {t('не в сети')}</small>}
          </span>
          <span className="muted">{withPoints && p.result && p.result.points > 0 ? `+${p.result.points}` : ''}</span>
          <b className="pts">{p.score}</b>
        </div>
      ))}
    </div>
  )

  // --- ожидание игроков ------------------------------------------------------------------
  if (room.phase === 'lobby') {
    return (
      <div className="screen-body">
        {header}
        <div className="handoff">
          <p className="muted">{t('Код комнаты')}</p>
          <div className="room-code">{room.code}</div>
          <p className="muted">{t('Позовите друзей: пусть откроют КиноКот → Квиз → Онлайн и введут код.')}</p>
          <div className="actions-row">
            <button className="btn small accent" onClick={() => shareTelegram(room.code)}>
              {t('📨 Пригласить в Telegram')}
            </button>
            <button className="btn small ghost" onClick={() => copy(room.code)}>
              {copied ? t('Скопировано') : t('Скопировать приглашение')}
            </button>
          </div>
        </div>
        <section className="card">
          <h3>{t('Ждём игроков ({n}/10)', { n: players.length })}</h3>
          <div className="actions">
            {players.map((p) => (
              <div key={p.id} className={`player-row ${p.active ? '' : 'dim'}`}>
                <span className="dot" style={{ background: colorOf(p.id) }} />
                <span className="room-name">
                  {p.name}
                  {p.host && <small> · {t('ведущий')}</small>}
                  {!p.active && <small> · {t('не в сети')}</small>}
                </span>
                {room.is_host && !p.host && (
                  <button className="link" onClick={() => kick(p.id, p.name)}>
                    ✕
                  </button>
                )}
              </div>
            ))}
          </div>
        </section>
        {err && <p className="error">{err}</p>}
        {room.is_host ? (
          <button className="btn accent wide" disabled={busy} onClick={startGame}>
            {busy ? t('Готовлю вопрос…') : t('Начать игру')}
          </button>
        ) : (
          <p className="muted center-text">{t('Ждём, когда ведущий начнёт игру…')}</p>
        )}
        {offline && <p className="fine center-text">{t('Нет связи — переподключаюсь…')}</p>}
      </div>
    )
  }

  // --- итоги -----------------------------------------------------------------------------
  if (room.phase === 'end') {
    const winner = players[0]
    return (
      <div className="screen-body center-col">
        {header}
        <div className="logo">🏆</div>
        {winner && <h1>{t('{name} побеждает!', { name: winner.name })}</h1>}
        {table(false)}
        {err && <p className="error">{err}</p>}
        {room.is_host ? (
          <button className="btn accent wide" disabled={busy} onClick={startGame}>
            {t('🔁 Реванш')}
          </button>
        ) : (
          <p className="muted">{t('Ведущий может начать новую партию.')}</p>
        )}
        <button className="btn ghost wide" onClick={leave}>
          {t('Выйти')}
        </button>
      </div>
    )
  }

  // --- вопрос и разбор ----------------------------------------------------------------------
  const q = room.question
  const rev = room.reveal
  const mine = room.my_choice
  const answeredCount = active.filter((p) => p.answered).length
  return (
    <div className="screen-body quiz">
      {header}
      <div className="progress">
        <div style={{ width: `${((room.num - (rev ? 0 : 1)) / room.total) * 100}%` }} />
      </div>
      {q && (
        <>
          <div className="turn-name">
            <span className="muted small-text">{t('Ответили {a} из {n}', { a: answeredCount, n: active.length })}</span>
            {!rev && <span className={`timer ${secondsLeft <= 5 ? 'hot' : ''}`}>{secondsLeft}</span>}
          </div>
          {imgUrl(q.image) && <img className={`quiz-img ${q.kind === 'who' ? 'portrait' : ''}`} src={imgUrl(q.image)} alt="" />}
          <h2 className="quiz-q">{q.text}</h2>
          <div className="actions">
            {q.options.map((o, i) => {
              let cls = 'btn option'
              if (rev) {
                if (i === rev.correct) cls += ' right'
                else if (i === mine) cls += ' wrong'
              } else if (i === mine) cls += ' picked'
              return (
                <button key={i} className={cls} disabled={mine !== null || !!rev || busy} onClick={() => answer(i)}>
                  {o}
                </button>
              )
            })}
          </div>
          {!rev && mine !== null && <p className="muted center-text">{t('Ответ принят — ждём остальных')}</p>}
        </>
      )}
      {rev && (
        <>
          <div className="card">
            <h3>{mine === rev.correct ? t('✅ Верно!') : mine === null ? t('⏰ Время вышло') : t('❌ Мимо')}</h3>
            <p className="muted">{rev.explain}</p>
            <button className="btn small ghost" onClick={() => push({ kind: 'movie', id: rev.movie_id })}>
              {t('О фильме')}
            </button>
          </div>
          <h3>{t('Таблица')}</h3>
          {table(true)}
          <p className="fine center-text">
            {room.num >= room.total
              ? t('Итоги через {s} с', { s: secondsLeft })
              : t('Следующий вопрос через {s} с', { s: secondsLeft })}
          </p>
        </>
      )}
      {err && <p className="error">{err}</p>}
      {offline && <p className="fine center-text">{t('Нет связи — переподключаюсь…')}</p>}
    </div>
  )
}

import { useCallback, useEffect, useRef, useState } from 'react'
import { Preferences } from '@capacitor/preferences'
import { api, errorText, imgUrl, type QuizAnswer, type QuizQuestion } from '../api'
import { ErrorBox, Loading } from '../ui'
import { t } from '../i18n'

/**
 * КиноКвиз компанией на одном телефоне: игроки (или команды) отвечают по очереди, телефон передаётся по кругу.
 * Очки: 10 за верный ответ + до 5 за скорость. Вопрос скрыт, пока игрок не нажмёт «Я готов» — чтобы не подсмотрели.
 */

const KEY = 'kinokot.party.state'
const TTL = 50 * 60 * 1000
const TIME = 25 // секунд на ответ
const COLORS = ['#ffb347', '#2aabee', '#ff6b9a', '#7bd88f', '#b48cff', '#ffd166', '#4dd0e1', '#ff8a65']
const ROUND_OPTIONS = [3, 5, 7]

interface Player {
  name: string
  score: number
  right: number
  fastest: number | null // лучшее время верного ответа, с
}

type Phase = 'setup' | 'handoff' | 'question' | 'result' | 'end'

interface State {
  phase: Phase
  teams: boolean
  rounds: number
  players: Player[]
  turn: number // номер хода с 0; игрок = turn % players.length
  used: number[]
  q: QuizQuestion | null
  answer: { choice: number; res: QuizAnswer; secs: number; points: number } | null
  ts: number
}

const fresh = (names: string[], teams: boolean, rounds: number): State => ({
  phase: 'handoff',
  teams,
  rounds,
  players: names.map((name) => ({ name, score: 0, right: 0, fastest: null })),
  turn: 0,
  used: [],
  q: null,
  answer: null,
  ts: Date.now(),
})

export async function hasSavedParty(): Promise<boolean> {
  const { value } = await Preferences.get({ key: KEY })
  if (!value) return false
  try {
    const st = JSON.parse(value) as State
    return st.phase !== 'setup' && st.phase !== 'end' && Date.now() - st.ts < TTL
  } catch {
    return false
  }
}

export default function Party({ onExit }: { onExit: () => void }) {
  const [st, setSt] = useState<State | null>(null)
  const [names, setNames] = useState<string[]>(['', ''])
  const [teams, setTeams] = useState(false)
  const [rounds, setRounds] = useState(5)
  const [err, setErr] = useState<string | null>(null)
  const [left, setLeft] = useState(TIME)
  const shownAt = useRef(0)
  const prefetch = useRef<Promise<QuizQuestion> | null>(null)
  const loaded = useRef(false)
  const answered = useRef(-1) // номер хода, на который ответ уже отправлен (таймер не отправит второй раз)
  const loading = useRef(false)

  // Восстановление игры после выгрузки приложения
  useEffect(() => {
    Preferences.get({ key: KEY })
      .then(({ value }) => {
        if (!value) return
        const saved = JSON.parse(value) as State
        if (Date.now() - saved.ts > TTL || saved.phase === 'end') return
        // Вопрос, который был на экране, показываем заново с полным временем.
        setSt({ ...saved, phase: saved.phase === 'question' ? 'handoff' : saved.phase })
      })
      .catch(() => undefined)
      .finally(() => {
        loaded.current = true
      })
  }, [])

  useEffect(() => {
    if (!loaded.current) return
    if (st && st.phase !== 'setup') void Preferences.set({ key: KEY, value: JSON.stringify({ ...st, ts: Date.now() }) })
    else void Preferences.remove({ key: KEY })
  }, [st])

  const fetchQuestion = useCallback((used: number[]) => api.quizQuestion(used), [])

  const total = st ? st.rounds * st.players.length : 0
  const current = st ? st.players[st.turn % st.players.length] : null
  const color = st ? COLORS[st.turn % st.players.length % COLORS.length] : COLORS[0]

  // Вопрос для следующего игрока готовим заранее — пока телефон передают.
  const ensureQuestion = useCallback(
    async (state: State) => {
      if (state.q || loading.current) return
      loading.current = true
      try {
        const q = await (prefetch.current ?? fetchQuestion(state.used))
        prefetch.current = null
        setSt((s) => (s && !s.q ? { ...s, q, used: [...s.used, q.movie_id] } : s))
      } catch (e) {
        prefetch.current = null
        setErr(errorText(e))
      } finally {
        loading.current = false
      }
    },
    [fetchQuestion],
  )

  useEffect(() => {
    if (st?.phase === 'handoff' && !st.q && !err) void ensureQuestion(st)
  }, [st, err, ensureQuestion])

  // Таймер
  useEffect(() => {
    if (st?.phase !== 'question') return
    const t = setInterval(() => {
      const l = Math.max(0, TIME - Math.floor((Date.now() - shownAt.current) / 1000))
      setLeft(l)
      if (l === 0) void choose(-1)
    }, 250)
    return () => clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [st?.phase, st?.turn])

  const start = () => {
    // Пустые поля — имена по умолчанию («Игрок 2»), повторы различаем номером.
    const label = teams ? t('Команда') : t('Игрок')
    const list = names.map((n, i) => n.trim() || `${label} ${i + 1}`)
    const uniq = list.map((n, i) => (list.indexOf(n) !== i ? `${n} ${i + 1}` : n))
    setErr(null)
    prefetch.current = null
    answered.current = -1
    setSt(fresh(uniq, teams, rounds))
  }

  const ready = () => {
    if (!st?.q) return
    shownAt.current = Date.now()
    setLeft(TIME)
    setSt({ ...st, phase: 'question' })
  }

  const busy = useRef(false)
  const choose = async (i: number) => {
    if (!st?.q || st.phase !== 'question' || busy.current || answered.current === st.turn) return
    busy.current = true
    answered.current = st.turn
    const secs = (Date.now() - shownAt.current) / 1000
    try {
      // -1 (время вышло) отправляем как заведомо неверный вариант, чтобы узнать правильный ответ
      const res = await api.quizAnswer(st.q.qid, i < 0 ? st.q.options.length : i)
      const points = res.right ? 10 + Math.max(0, Math.round(5 * (1 - secs / TIME))) : 0
      const players = st.players.map((p, idx) =>
        idx === st.turn % st.players.length && res.right
          ? { ...p, score: p.score + points, right: p.right + 1, fastest: Math.min(p.fastest ?? 99, secs) }
          : p,
      )
      setSt({ ...st, players, phase: 'result', answer: { choice: i, res, secs, points } })
      if (st.turn + 1 < total) prefetch.current = fetchQuestion(st.used)
    } catch (e) {
      answered.current = -1
      setErr(errorText(e))
    } finally {
      busy.current = false
    }
  }

  const nextTurn = () => {
    if (!st) return
    if (st.turn + 1 >= total) setSt({ ...st, phase: 'end', q: null, answer: null })
    else setSt({ ...st, turn: st.turn + 1, phase: 'handoff', q: null, answer: null })
  }

  const rematch = () => {
    if (!st) return
    prefetch.current = null
    answered.current = -1
    setSt(fresh(st.players.map((p) => p.name), st.teams, st.rounds))
  }

  const quit = () => {
    void Preferences.remove({ key: KEY })
    onExit()
  }

  // --- настройка -------------------------------------------------------------------
  if (!st || st.phase === 'setup') {
    const label = teams ? t('Команда') : t('Игрок')
    return (
      <div className="screen-body">
        <div className="row-head">
          <h1>{t('🎉 Компанией')}</h1>
          <button className="link" onClick={onExit}>
            {t('Отмена')}
          </button>
        </div>
        <p className="muted">{t('Один телефон на всех: отвечаете по очереди и передаёте телефон дальше.')}</p>
        <div className="segmented">
          <button className={!teams ? 'on' : ''} onClick={() => setTeams(false)}>
            {t('🙋 Каждый за себя')}
          </button>
          <button className={teams ? 'on' : ''} onClick={() => setTeams(true)}>
            {t('👥 Командами')}
          </button>
        </div>
        <section className="card">
          <h3>{teams ? t('Команды') : t('Игроки')}</h3>
          <div className="actions">
            {names.map((n, i) => (
              <div key={i} className="player-row">
                <span className="dot" style={{ background: COLORS[i % COLORS.length] }} />
                <input
                  value={n}
                  maxLength={24}
                  placeholder={`${label} ${i + 1}`}
                  onChange={(e) => setNames(names.map((x, j) => (j === i ? e.target.value : x)))}
                />
                {names.length > 2 && (
                  <button className="link" onClick={() => setNames(names.filter((_, j) => j !== i))}>
                    ✕
                  </button>
                )}
              </div>
            ))}
            {names.length < 8 && (
              <button className="btn ghost small" onClick={() => setNames([...names, ''])}>
                {teams ? t('＋ Добавить команду') : t('＋ Добавить игрока')}
              </button>
            )}
          </div>
        </section>
        <section className="card">
          <h3>{teams ? t('Вопросов на команду') : t('Вопросов на игрока')}</h3>
          <div className="segmented">
            {ROUND_OPTIONS.map((r) => (
              <button key={r} className={rounds === r ? 'on' : ''} onClick={() => setRounds(r)}>
                {r}
              </button>
            ))}
          </div>
          <p className="fine">
            {t('{n} секунд на ответ. Верно — 10 очков и до 5 бонусных за скорость.', { n: TIME })}
          </p>
        </section>
        {err && <p className="error">{err}</p>}
        <button className="btn accent" onClick={start}>
          {t('Начать игру')}
        </button>
      </div>
    )
  }

  const board = [...st.players].sort((a, b) => b.score - a.score)

  // --- итоги -------------------------------------------------------------------------
  if (st.phase === 'end') {
    const medals = ['🥇', '🥈', '🥉']
    const fastest = st.players.filter((p) => p.fastest != null).sort((a, b) => (a.fastest ?? 99) - (b.fastest ?? 99))[0]
    return (
      <div className="screen-body center-col">
        <div className="logo">🏆</div>
        <h1>{t('{name} побеждает!', { name: board[0].name })}</h1>
        <div className="card board">
          {board.map((p, i) => (
            <div key={p.name + i} className="board-row">
              <span>{medals[i] ?? `${i + 1}.`}</span>
              <b>{p.name}</b>
              <span className="muted">
                {t('{r}/{total} верно', { r: p.right, total: st.rounds })}
              </span>
              <b className="pts">{p.score}</b>
            </div>
          ))}
        </div>
        {fastest && (
          <p className="muted">
            {t('⚡ Самый быстрый ответ: {name} — {t} с', { name: fastest.name, t: fastest.fastest!.toFixed(1) })}
          </p>
        )}
        <button className="btn accent wide" onClick={rematch}>
          {t('🔁 Реванш')}
        </button>
        <button className="btn ghost wide" onClick={quit}>
          {t('Выйти')}
        </button>
      </div>
    )
  }

  // --- ход ---------------------------------------------------------------------------
  const head = (
    <>
      <div className="quiz-top">
        <span>
          {t('Ход {n}/{total}', { n: st.turn + 1, total })}
        </span>
        <button className="link" onClick={() => window.confirm(t('Закончить игру?')) && quit()}>
          {t('Закончить')}
        </button>
      </div>
      <div className="progress">
        <div style={{ width: `${(st.turn / total) * 100}%` }} />
      </div>
      <div className="mini-board">
        {st.players.map((p, i) => (
          <span key={i} className={i === st.turn % st.players.length ? 'on' : ''} style={{ borderColor: COLORS[i % COLORS.length] }}>
            {p.name}: <b>{p.score}</b>
          </span>
        ))}
      </div>
    </>
  )

  if (st.phase === 'handoff') {
    return (
      <div className="screen-body">
        {head}
        <div className="handoff" style={{ borderColor: color }}>
          <p className="muted">{t('Передайте телефон')}</p>
          <h1 style={{ color }}>{current!.name}</h1>
          <p className="muted">{t('Вопрос появится, когда нажмёте кнопку. Остальные — не подглядывать! 🙈')}</p>
          {err ? (
            <ErrorBox
              text={err}
              onRetry={() => {
                setErr(null)
                void ensureQuestion(st)
              }}
            />
          ) : st.q ? (
            <button className="btn accent wide" onClick={ready}>
              {t('Я готов(а)!')}
            </button>
          ) : (
            <Loading text={t('Готовлю вопрос…')} />
          )}
        </div>
      </div>
    )
  }

  const q = st.q!
  const answer = st.answer
  return (
    <div className="screen-body quiz">
      {head}
      <div className="turn-name" style={{ color }}>
        {current!.name}
        {st.phase === 'question' && <span className={`timer ${left <= 5 ? 'hot' : ''}`}>{left}</span>}
      </div>
      {imgUrl(q.image) && <img className={`quiz-img ${q.kind === 'who' ? 'portrait' : ''}`} src={imgUrl(q.image)} alt="" />}
      <h2 className="quiz-q">{q.text}</h2>
      <div className="actions">
        {q.options.map((o, i) => {
          let cls = 'btn option'
          if (answer) {
            if (i === answer.res.correct) cls += ' right'
            else if (i === answer.choice) cls += ' wrong'
          }
          return (
            <button key={i} className={cls} disabled={!!answer} onClick={() => choose(i)}>
              {o}
            </button>
          )
        })}
      </div>
      {answer && (
        <div className="card">
          <h3>
            {answer.res.right
              ? t('✅ Верно! +{p}', { p: answer.points })
              : answer.choice < 0
                ? t('⏰ Время вышло')
                : t('❌ Мимо')}
          </h3>
          <p className="muted">{answer.res.explain}</p>
          <button className="btn accent wide" onClick={nextTurn}>
            {st.turn + 1 >= total
              ? t('Итоги 🏆')
              : t('Дальше: {name} →', { name: st.players[(st.turn + 1) % st.players.length].name })}
          </button>
        </div>
      )}
      {err && <ErrorBox text={err} />}
    </div>
  )
}

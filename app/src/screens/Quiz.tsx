import { useCallback, useEffect, useRef, useState } from 'react'
import { Preferences } from '@capacitor/preferences'
import { api, errorText, imgUrl, type QuizAnswer, type QuizQuestion } from '../api'
import { useNav } from '../nav'
import { ErrorBox, Loading } from '../ui'
import { t } from '../i18n'
import Online, { savedRoom } from './Online'
import Party, { hasSavedParty } from './Party'

const TOTAL = 10
const BEST_KEY = 'kinokot.quiz.best'
// Игра сохраняется: Android может выгрузить приложение, пока человек в другом приложении.
const STATE_KEY = 'kinokot.quiz.state'
const STATE_TTL = 50 * 60 * 1000 // вопрос на сервере живёт час

interface Saved {
  num: number
  score: number
  used: number[]
  q: QuizQuestion | null
  answer: { choice: number; res: QuizAnswer } | null
  ts: number
}

type Phase = 'intro' | 'play' | 'end'

export default function Quiz() {
  const { push } = useNav()
  const [phase, setPhase] = useState<Phase>('intro')
  const [num, setNum] = useState(0)
  const [score, setScore] = useState(0)
  const [q, setQ] = useState<QuizQuestion | null>(null)
  const [answer, setAnswer] = useState<{ choice: number; res: QuizAnswer } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [best, setBest] = useState(0)
  const used = useRef<number[]>([])
  const prefetch = useRef<Promise<QuizQuestion> | null>(null)

  const restored = useRef(false)
  const [party, setParty] = useState(false)
  const [online, setOnline] = useState<{ code: string | null } | null>(null)

  useEffect(() => {
    hasSavedParty().then((yes) => yes && setParty(true))
    savedRoom().then((code) => code && setOnline({ code }))
    // Уведомление «Сыграем?» или ссылка-приглашение открывают онлайн-режим
    const open = () => setOnline((o) => o ?? { code: null })
    window.addEventListener('kinokot:online', open)
    return () => window.removeEventListener('kinokot:online', open)
  }, [])

  useEffect(() => {
    Preferences.get({ key: BEST_KEY }).then(({ value }) => setBest(Number(value) || 0))
    Preferences.get({ key: STATE_KEY })
      .then(({ value }) => {
        if (!value) return
        const st = JSON.parse(value) as Saved
        if (Date.now() - st.ts > STATE_TTL || !st.q) return
        used.current = st.used
        setNum(st.num)
        setScore(st.score)
        setQ(st.q)
        setAnswer(st.answer)
        setPhase('play')
      })
      .catch(() => undefined)
      .finally(() => {
        restored.current = true
      })
  }, [])

  useEffect(() => {
    if (!restored.current) return
    if (phase === 'play' && q) {
      const st: Saved = { num, score, used: used.current, q, answer, ts: Date.now() }
      void Preferences.set({ key: STATE_KEY, value: JSON.stringify(st) })
    } else if (phase !== 'play') {
      void Preferences.remove({ key: STATE_KEY })
    }
  }, [phase, num, score, q, answer])

  const fetchNext = useCallback(() => {
    const p = api.quizQuestion(used.current)
    p.then((x) => used.current.push(x.movie_id)).catch(() => undefined)
    return p
  }, [])

  const load = useCallback(async () => {
    setErr(null)
    setQ(null)
    setAnswer(null)
    try {
      const next = await (prefetch.current ?? fetchNext())
      prefetch.current = null
      setQ(next)
    } catch (e) {
      prefetch.current = null
      setErr(errorText(e))
    }
  }, [fetchNext])

  const start = () => {
    used.current = []
    prefetch.current = null
    setNum(1)
    setScore(0)
    setPhase('play')
    void load()
  }

  const choose = async (i: number) => {
    if (!q || answer) return
    try {
      const res = await api.quizAnswer(q.qid, i)
      setAnswer({ choice: i, res })
      if (res.right) setScore((s) => s + 1)
      if (num < TOTAL) prefetch.current = fetchNext() // следующий вопрос готовим, пока человек читает пояснение
    } catch (e) {
      setErr(errorText(e))
    }
  }

  const next = async () => {
    if (num >= TOTAL) {
      const final = score
      if (final > best) {
        setBest(final)
        await Preferences.set({ key: BEST_KEY, value: String(final) })
      }
      setPhase('end')
      return
    }
    setNum(num + 1)
    void load()
  }

  if (online) return <Online initialCode={online.code} onExit={() => setOnline(null)} />
  if (party) return <Party onExit={() => setParty(false)} />

  if (phase === 'intro' || phase === 'end') {
    const isNewBest = phase === 'end' && score >= best && score > 0
    return (
      <div className="screen-body center-col">
        <div className="logo">🧠</div>
        <h1>{t('КиноКвиз')}</h1>
        {phase === 'end' ? (
          <>
            <p className="big">
              {t('{s} из {total}', { s: score, total: TOTAL })}
            </p>
            <p className="muted">
              {score >= 9 ? t('Киноман уровня «бог»! 🏆') : score >= 6 ? t('Отличный результат! 🎬') : t('Неплохо — ещё разок? 🍿')}
            </p>
            {isNewBest && <p className="note">{t('Новый рекорд!')}</p>}
          </>
        ) : (
          <p className="muted">{t('10 вопросов: кадры без надписей, описания, слоганы, актёры, годы. Проверьте себя!')}</p>
        )}
        {best > 0 && <p className="muted">{t('Ваш рекорд: {s} из {total}', { s: best, total: TOTAL })}</p>}
        <button className="btn accent wide" onClick={start}>
          {phase === 'end' ? t('Сыграть ещё') : t('🙋 Играть одному')}
        </button>
        <button className="btn wide party-btn" onClick={() => setParty(true)}>
          {t('🎉 Компанией на одном телефоне')}
        </button>
        <button className="btn wide online-btn" onClick={() => setOnline({ code: null })}>
          {t('🌐 Онлайн с друзьями')}
        </button>
        <p className="fine">{t('Каждый на своём телефоне — по коду комнаты, хоть из разных городов.')}</p>
      </div>
    )
  }

  return (
    <div className="screen-body quiz">
      <div className="quiz-top">
        <span>
          {t('Вопрос {n}/{total}', { n: num, total: TOTAL })}
        </span>
        <span>{t('Очки: {s}', { s: score })}</span>
      </div>
      <div className="progress">
        <div style={{ width: `${((num - 1) / TOTAL) * 100}%` }} />
      </div>
      {err && <ErrorBox text={err} onRetry={load} />}
      {!q && !err && <Loading text={t('Придумываю вопрос…')} />}
      {q && (
        <>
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
              <h3>{answer.res.right ? t('✅ Верно!') : t('❌ Мимо')}</h3>
              <p className="muted">{answer.res.explain}</p>
              <div className="actions-row">
                <button className="btn small ghost" onClick={() => push({ kind: 'movie', id: answer.res.movie_id })}>
                  {t('О фильме')}
                </button>
                <button className="btn small accent" onClick={next}>
                  {num >= TOTAL ? t('Итоги') : t('Дальше →')}
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}

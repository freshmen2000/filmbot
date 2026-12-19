import { useState } from 'react'
import { api, errorText } from '../api'
import { useNav } from '../nav'
import { ErrorBox, Loading, Row, useLoad } from '../ui'

export default function Home() {
  const { push } = useNav()
  const feed = useLoad(() => api.feed())
  const [rnd, setRnd] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const random = async () => {
    setBusy(true)
    setRnd(null)
    try {
      const m = await api.random()
      push({ kind: 'movie', id: m.id })
    } catch (e) {
      setRnd(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="screen-body">
      <header className="home-head">
        <h1>🐈 КиноКот</h1>
        <p className="muted">Что посмотрим сегодня?</p>
      </header>
      <div className="quick">
        <button className="quick-btn" onClick={() => push({ kind: 'mood' })}>
          <span>🎭</span>Под настроение
        </button>
        <button className="quick-btn" disabled={busy} onClick={random}>
          <span>🎲</span>
          {busy ? 'Выбираю…' : 'Случайный'}
        </button>
        <button className="quick-btn" onClick={() => push({ kind: 'frames' })}>
          <span>📷</span>По кадру
        </button>
      </div>
      {rnd && <p className="error">{rnd}</p>}
      {feed.loading && <Loading />}
      {feed.error && <ErrorBox text={feed.error} onRetry={feed.reload} />}
      {feed.data?.sections.map((s) => (
        <Row
          key={s.key}
          title={s.title}
          items={s.items.slice(0, 12)}
          onMore={() => push({ kind: 'results', title: s.title, items: s.items, cursor: null })}
        />
      ))}
      <p className="fine center-text">Данные о фильмах — TMDB. Этот продукт использует API TMDB, но не одобрен и не сертифицирован TMDB.</p>
    </div>
  )
}

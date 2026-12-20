import { useState } from 'react'
import { api, errorText } from '../api'
import { useNav } from '../nav'
import { ErrorBox, Loading, Row, useLoad } from '../ui'
import { t } from '../i18n'
import { recapSeason, recapYear } from './Recap'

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
        <h1>🐈 {t('КиноКот')}</h1>
        <p className="muted">{t('Что посмотрим сегодня?')}</p>
      </header>
      <div className="quick">
        <button className="quick-btn" onClick={() => push({ kind: 'mood' })}>
          <span>🎭</span>{t('Под настроение')}
        </button>
        <button className="quick-btn" disabled={busy} onClick={random}>
          <span>🎲</span>
          {busy ? t('Выбираю…') : t('Случайный')}
        </button>
        <button className="quick-btn" onClick={() => push({ kind: 'frames' })}>
          <span>📷</span>{t('По кадру')}
        </button>
        <button className="quick-btn" onClick={() => push({ kind: 'match' })}>
          <span>🍿</span>{t('Вместе')}
        </button>
      </div>
      {recapSeason() && (
        <button className="recap-banner" onClick={() => push({ kind: 'recap', year: recapYear() })}>
          <span className="recap-banner-year">{recapYear()}</span>
          <span>
            <b>{t('Ваш {year} в кино', { year: recapYear() })}</b>
            <small>{t('Кино-итоги года: фильм года, топ, цифры — можно поделиться в сторис')}</small>
          </span>
        </button>
      )}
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
      <p className="fine center-text">{t('Данные о фильмах — TMDB. Этот продукт использует API TMDB, но не одобрен и не сертифицирован TMDB.')}</p>
    </div>
  )
}

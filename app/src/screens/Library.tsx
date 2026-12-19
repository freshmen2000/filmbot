import { useState } from 'react'
import { api, errorText, type Item } from '../api'
import { useNav } from '../nav'
import { recapYear } from './Recap'
import { ErrorBox, Loading, MovieTile, useLoad } from '../ui'
import { t } from '../i18n'

export default function Library() {
  const { setTab, push } = useNav()
  const [status, setStatus] = useState<'want' | 'watched'>('want')
  const lib = useLoad(() => api.library(status), [status])
  const stats = useLoad(() => api.libraryStats())
  const [extra, setExtra] = useState<Item[]>([])
  const [page, setPage] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const nextPage = page ?? lib.data?.next_page ?? null
  const items = [...(lib.data?.items ?? []), ...extra]

  const switchTo = (s: 'want' | 'watched') => {
    setExtra([])
    setPage(null)
    setStatus(s)
  }

  const more = async () => {
    if (nextPage == null) return
    setBusy(true)
    setErr(null)
    try {
      const res = await api.library(status, nextPage)
      setExtra([...extra, ...res.items])
      setPage(res.next_page ?? -1)
    } catch (e) {
      setErr(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const s = stats.data
  const counts = lib.data?.counts

  return (
    <div className="screen-body">
      <h1>{t('Мои фильмы')}</h1>
      {s && s.films > 0 && (
        <section className="card stats">
          <div>
            <b>{s.films}</b>
            <span>{t('просмотрено')}</span>
          </div>
          <div>
            <b>{Math.round(s.minutes / 60)}</b>
            <span>{t('часов кино')}</span>
          </div>
          {s.avg_rating && (
            <div>
              <b>{s.avg_rating}</b>
              <span>{t('средняя оценка')}</span>
            </div>
          )}
          {s.top_genre && <p className="muted full">{t('Любимый жанр: {g}', { g: s.top_genre })}</p>}
          <button className="btn small ghost full" onClick={() => push({ kind: 'recap', year: recapYear() })}>
            {t('🎬 Кино-итоги {year}', { year: recapYear() })}
          </button>
        </section>
      )}
      {lib.data?.shared_with_bot && <p className="fine">{t('🔗 Общий список с ботом @KinoKot4u_bot')}</p>}

      <div className="segmented">
        <button className={status === 'want' ? 'on' : ''} onClick={() => switchTo('want')}>
          {t('Хочу посмотреть')} {counts ? `· ${counts.want}` : ''}
        </button>
        <button className={status === 'watched' ? 'on' : ''} onClick={() => switchTo('watched')}>
          {t('Просмотрено')} {counts ? `· ${counts.watched}` : ''}
        </button>
      </div>

      {lib.loading && <Loading />}
      {lib.error && <ErrorBox text={lib.error} onRetry={lib.reload} />}
      {!lib.loading && lib.data && !items.length && (
        <div className="card center-text">
          <p className="muted">
            {status === 'want'
              ? t('Здесь будут фильмы, которые вы отметили «Хочу посмотреть».')
              : t('Оцените просмотренный фильм в его карточке — он появится здесь.')}
          </p>
          <button className="btn small" onClick={() => setTab('home')}>
            {t('Найти фильм')}
          </button>
        </div>
      )}
      <div className="grid">
        {items.map((m) => (
          <MovieTile key={m.id} m={m} />
        ))}
      </div>
      {err && <p className="error">{err}</p>}
      {nextPage != null && nextPage >= 0 && (
        <button className="btn ghost" disabled={busy} onClick={more}>
          {busy ? t('Загружаю…') : t('Показать ещё')}
        </button>
      )}
    </div>
  )
}

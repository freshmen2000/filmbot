import { useState } from 'react'
import { AppLauncher } from '@capacitor/app-launcher'
import { Browser } from '@capacitor/browser'
import { Capacitor } from '@capacitor/core'
import { api, errorText, imgUrl, type LibStatus } from '../api'
import { useNav } from '../nav'
import { ErrorBox, fmtRuntime, Img, Loading, PageHeader, Poster, Row, useLoad } from '../ui'
import { t } from '../i18n'

async function openExternal(url: string) {
  if (Capacitor.getPlatform() === 'web') {
    window.open(url, '_blank', 'noopener')
    return
  }
  try {
    const { completed } = await AppLauncher.openUrl({ url })
    if (completed) return
  } catch {
    /* нет приложения — откроем во встроенном браузере */
  }
  await Browser.open({ url })
}

export default function Movie({ id }: { id: number }) {
  const { push } = useNav()
  const movie = useLoad(() => api.movie(id), [id])
  const similar = useLoad(() => api.similar(id), [id])
  const [status, setStatus] = useState<LibStatus | null | undefined>(undefined)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [showAllFacts, setShowAllFacts] = useState(false)

  const m = movie.data
  const st = status === undefined ? m?.status ?? null : status

  const change = async (fn: () => Promise<LibStatus | null>) => {
    setBusy(true)
    setErr(null)
    try {
      setStatus(await fn())
    } catch (e) {
      setErr(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  if (movie.loading) return (<><PageHeader /><Loading /></>)
  if (movie.error || !m) return (<><PageHeader /><ErrorBox text={movie.error || t('Ошибка')} onRetry={movie.reload} /></>)

  const meta = [m.year, fmtRuntime(m.runtime), m.genres.slice(0, 3).join(', ')].filter(Boolean).join(' · ')
  const facts = showAllFacts ? m.facts : m.facts.slice(0, 3)

  return (
    <>
      <PageHeader />
      {imgUrl(m.backdrop) && <img className="backdrop" src={imgUrl(m.backdrop)} alt="" onError={(e) => (e.currentTarget.style.display = 'none')} />}
      <div className="screen-body movie">
        <div className="movie-head">
          <Poster src={m.poster} alt={m.title} />
          <div>
            <h2>{m.title}</h2>
            {m.original_title && m.original_title !== m.title && <p className="muted">{m.original_title}</p>}
            <p className="muted">{meta}</p>
            {m.countries.length > 0 && <p className="muted">{m.countries.join(', ')}</p>}
            {m.votes > 0 && (
              <p className="rating">
                ★ {m.rating} <span className="muted">({m.votes.toLocaleString('ru-RU')})</span>
              </p>
            )}
          </div>
        </div>

        {m.tagline && <p className="tagline">«{m.tagline.replace(/^[«"„“'\s]+|[»"“”'\s]+$/g, '')}»</p>}

        <div className="actions-row">
          {m.trailer && (
            <button className="btn small" onClick={() => openExternal(m.trailer!.url)}>
              {t('▶ Трейлер')}
            </button>
          )}
          {!st ? (
            <button className="btn small accent" disabled={busy} onClick={() => change(() => api.setStatus(id, { status: 'want' }))}>
              {t('➕ Хочу посмотреть')}
            </button>
          ) : (
            <button
              className="btn small ghost"
              disabled={busy}
              onClick={() => change(async () => (await api.removeFromLibrary(id), null))}
            >
              {st.status === 'want' ? t('✓ В «Хочу посмотреть»') : t('✓ Просмотрено')} · {t('убрать')}
            </button>
          )}
        </div>

        <section className="card">
          <h3>{st?.rating ? t('Ваша оценка: {r}', { r: st.rating }) : t('Посмотрели? Оцените')}</h3>
          <div className="stars">
            {Array.from({ length: 10 }, (_, i) => i + 1).map((n) => (
              <button
                key={n}
                className={`star ${st?.rating && n <= st.rating ? 'on' : ''}`}
                disabled={busy}
                onClick={() => change(() => api.setStatus(id, { rating: n }))}
              >
                {n}
              </button>
            ))}
          </div>
        </section>
        {err && <p className="error">{err}</p>}

        {m.overview && <p className="overview">{m.overview}</p>}

        {m.director && (
          <p>
            <span className="muted">{t('Режиссёр: ')}</span>
            <button className="link" onClick={() => push({ kind: 'person', id: m.director!.id })}>
              {m.director.name}
            </button>
          </p>
        )}

        {m.cast.length > 0 && (
          <section>
            <h3>{t('В ролях')}</h3>
            <div className="row-scroll people">
              {m.cast.map((c) => (
                <button key={c.id} className="person-chip" onClick={() => push({ kind: 'person', id: c.id })}>
                  <Img src={c.photo} className="ph" fallback="🎭" />
                  <span>{c.name}</span>
                  {c.character && <small>{c.character}</small>}
                </button>
              ))}
            </div>
          </section>
        )}

        {m.facts.length > 0 && (
          <section className="card">
            <h3>{t('🧐 Факты')}</h3>
            <ul className="facts">
              {facts.map((f, i) => (
                <li key={i}>{f}</li>
              ))}
            </ul>
            <div className="links-row">
              {m.facts.length > 3 && !showAllFacts && (
                <button className="link" onClick={() => setShowAllFacts(true)}>
                  {t('Ещё факты ↓')}
                </button>
              )}
              {m.wiki_url && (
                <button className="link" onClick={() => openExternal(m.wiki_url!)}>
                  {t('Статья в Википедии ↗')}
                </button>
              )}
            </div>
          </section>
        )}

        {similar.data && <Row title={t('Похожие фильмы')} items={similar.data.items} />}
      </div>
    </>
  )
}

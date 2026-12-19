import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { api, errorText, imgUrl, type Item, type PersonItem } from './api'
import { useNav } from './nav'
import { t } from './i18n'

/** Загрузка данных: {data, error, loading, reload}. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const run = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setData(await fn())
    } catch (e) {
      setError(errorText(e))
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  useEffect(() => {
    void run()
  }, [run])
  return { data, setData, error, loading, reload: run }
}

export const Spinner = () => <div className="spinner" />

export function Loading({ text }: { text?: string }) {
  return (
    <div className="loading">
      <Spinner />
      {text && <p className="muted">{text}</p>}
    </div>
  )
}

export function ErrorBox({ text, onRetry }: { text: string; onRetry?: () => void }) {
  return (
    <div className="card error-box">
      <p>{text}</p>
      {onRetry && (
        <button className="btn ghost small" onClick={onRetry}>
          {t('Повторить')}
        </button>
      )}
    </div>
  )
}

/** Картинка с заглушкой: если не загрузилась — эмодзи вместо «битой» иконки. */
export function Img({ src, className, fallback = '🎬' }: { src: string | null | undefined; className: string; fallback?: string }) {
  const url = imgUrl(src)
  const [failed, setFailed] = useState(false)
  useEffect(() => setFailed(false), [url])
  if (!url || failed) return <div className={`${className} empty`}>{fallback}</div>
  return <img className={className} src={url} alt="" loading="lazy" onError={() => setFailed(true)} />
}

export function Poster({ src }: { src: string | null; alt?: string }) {
  return <Img src={src} className="poster" />
}

export function MovieTile({ m }: { m: Item }) {
  const { push } = useNav()
  return (
    <button className="tile" onClick={() => push({ kind: 'movie', id: m.id })}>
      <Poster src={m.poster} alt={m.title} />
      {m.my_rating ? <span className="badge mine">★ {m.my_rating}</span> : m.rating ? <span className="badge">★ {m.rating}</span> : null}
      <span className="tile-title">{m.title}</span>
      {m.year && <span className="tile-year">{m.year}</span>}
    </button>
  )
}

export function Row({ title, items, onMore }: { title: string; items: Item[]; onMore?: () => void }) {
  if (!items.length) return null
  return (
    <section className="row">
      <div className="row-head">
        <h3>{title}</h3>
        {onMore && (
          <button className="link" onClick={onMore}>
            {t('Все')}
          </button>
        )}
      </div>
      <div className="row-scroll">
        {items.map((m) => (
          <MovieTile key={m.id} m={m} />
        ))}
      </div>
    </section>
  )
}

/** Сетка фильмов с подгрузкой «Показать ещё» по курсору. */
export function Grid({ items, cursor }: { items: Item[]; cursor?: string | null }) {
  const [list, setList] = useState(items)
  const [next, setNext] = useState(cursor ?? null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    setList(items)
    setNext(cursor ?? null)
  }, [items, cursor])
  const more = async () => {
    if (!next) return
    setBusy(true)
    setErr(null)
    try {
      const page = await api.more(next)
      const seen = new Set(list.map((m) => m.id))
      setList([...list, ...page.items.filter((m) => !seen.has(m.id))])
      setNext(page.cursor)
    } catch (e) {
      setErr(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <div className="grid">
        {list.map((m) => (
          <MovieTile key={m.id} m={m} />
        ))}
      </div>
      {err && <p className="error">{err}</p>}
      {next && (
        <button className="btn ghost" disabled={busy} onClick={more}>
          {busy ? t('Загружаю…') : t('Показать ещё')}
        </button>
      )}
    </>
  )
}

export function PeopleRow({ people }: { people: PersonItem[] }) {
  const { push } = useNav()
  if (!people.length) return null
  return (
    <div className="row-scroll people">
      {people.map((p) => (
        <button key={p.id} className="person-chip" onClick={() => push({ kind: 'person', id: p.id })}>
          <Img src={p.photo} className="ph" fallback="🎭" />
          <span>{p.name}</span>
        </button>
      ))}
    </div>
  )
}

export function PageHeader({ title, right }: { title?: string; right?: ReactNode }) {
  const { pop } = useNav()
  return (
    <header className="page-head">
      <button className="back" onClick={pop} aria-label={t('Назад')}>
        ←
      </button>
      {title && <h2>{title}</h2>}
      <span className="spacer" />
      {right}
    </header>
  )
}

export function fmtRuntime(min: number | null): string {
  if (!min) return ''
  const h = Math.floor(min / 60)
  const m = min % 60
  return h ? (m ? t('{h} ч {m} мин', { h, m }) : t('{h} ч', { h })) : t('{m} мин', { m })
}

import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, errorText, type SearchResult, type Suggestion } from '../api'
import { useNav } from '../nav'
import { ErrorBox, Grid, Img, Loading, PeopleRow } from '../ui'

const EXAMPLES = [
  'комедия на вечер с друзьями',
  'фильмы как Интерстеллар',
  'лучшие фильмы Нолана',
  'советская фантастика',
  'Брат',
  'триллер до полутора часов',
]

export default function Search() {
  const { push } = useNav()
  const [q, setQ] = useState('')
  const [res, setRes] = useState<SearchResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [sugg, setSugg] = useState<Suggestion[]>([])
  const typing = useRef(false)

  // Подсказки по мере ввода: через 300 мс после последней буквы, от 2 символов.
  useEffect(() => {
    const query = q.trim()
    if (!typing.current || query.length < 2) {
      setSugg([])
      return
    }
    let alive = true
    const t = setTimeout(() => {
      api
        .suggest(query)
        .then((r) => alive && typing.current && setSugg(r.items))
        .catch(() => alive && setSugg([]))
    }, 300)
    return () => {
      alive = false
      clearTimeout(t)
    }
  }, [q])

  const openSuggestion = (x: Suggestion) => {
    typing.current = false
    setSugg([])
    push(x.type === 'movie' ? { kind: 'movie', id: x.id } : { kind: 'person', id: x.id })
  }

  const run = async (text: string) => {
    const query = text.trim()
    if (!query) return
    typing.current = false
    setSugg([])
    setQ(query)
    setBusy(true)
    setErr(null)
    setRes(null)
    try {
      setRes(await api.search(query))
    } catch (e) {
      setErr(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(q)
  }

  return (
    <div className="screen-body">
      <form className="search-bar" onSubmit={submit}>
        <input
          value={q}
          onChange={(e) => {
            typing.current = true
            setQ(e.target.value)
          }}
          placeholder="Название, актёр или «что-то как…»"
          enterKeyHint="search"
          maxLength={300}
        />
        <button className="btn small" type="submit" disabled={busy}>
          Найти
        </button>
      </form>
      {sugg.length > 0 && (
        <div className="suggest">
          {sugg.map((x) => (
            <button key={`${x.type}${x.id}`} className="suggest-item" onClick={() => openSuggestion(x)}>
              <Img src={x.image} className={x.type === 'person' ? 'sugg-img round' : 'sugg-img'} fallback={x.type === 'person' ? '🎭' : '🎬'} />
              <span className="sugg-text">
                <b>{x.title}</b>
                <small>{x.subtitle}</small>
              </span>
            </button>
          ))}
        </div>
      )}
      <button className="btn ghost" onClick={() => push({ kind: 'frames' })}>
        📷 Найти фильм по кадру
      </button>

      {busy && <Loading text="Думаю над запросом…" />}
      {err && <ErrorBox text={err} onRetry={() => run(q)} />}

      {!busy && !res && !err && (
        <section>
          <h3>Можно спросить так</h3>
          <div className="chips">
            {EXAMPLES.map((x) => (
              <button key={x} className="chip" onClick={() => run(x)}>
                {x}
              </button>
            ))}
          </div>
        </section>
      )}

      {res && (
        <>
          {res.summary && <p className="note">{res.summary}</p>}
          <PeopleRow people={res.people} />
          {res.items.length > 0 && <Grid items={res.items} cursor={res.cursor} />}
          {res.kind === 'empty' || (!res.items.length && !res.people.length) ? (
            <p className="muted">Ничего не нашлось 😿 Попробуйте сформулировать иначе или пройдите опрос «Под настроение».</p>
          ) : null}
        </>
      )}
    </div>
  )
}

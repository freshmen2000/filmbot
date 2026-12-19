import { useState } from 'react'
import { api, imgUrl, type Person as P } from '../api'
import { ErrorBox, Grid, Loading, PageHeader, useLoad } from '../ui'

const VIEWS: { key: P['view']; label: string }[] = [
  { key: 'best', label: '🏆 Лучшее' },
  { key: 'new', label: '🆕 Новинки' },
  { key: 'films', label: '🎞 Все' },
]

export default function Person({ id }: { id: number }) {
  const [view, setView] = useState<P['view']>('best')
  const person = useLoad(() => api.person(id, view), [id, view])
  const [bioOpen, setBioOpen] = useState(false)
  const p = person.data

  return (
    <>
      <PageHeader title={p?.name} />
      <div className="screen-body">
        {person.error && <ErrorBox text={person.error} onRetry={person.reload} />}
        {p && (
          <div className="person-head">
            {imgUrl(p.photo) ? <img className="portrait" src={imgUrl(p.photo)} alt="" /> : <div className="portrait">🎭</div>}
            <div>
              <h2>{p.name}</h2>
              {p.birthday && <p className="muted">Родился(ась): {new Date(p.birthday).toLocaleDateString('ru-RU')}</p>}
              {p.place && <p className="muted">{p.place}</p>}
            </div>
          </div>
        )}
        {p?.bio && (
          <p className={`bio ${bioOpen ? 'open' : ''}`} onClick={() => setBioOpen(!bioOpen)}>
            {p.bio}
          </p>
        )}
        <div className="segmented">
          {VIEWS.map((v) => (
            <button key={v.key} className={v.key === view ? 'on' : ''} onClick={() => setView(v.key)}>
              {v.label}
            </button>
          ))}
        </div>
        {person.loading && <Loading />}
        {p && !person.loading && (p.items.length ? <Grid items={p.items} /> : <p className="muted">Здесь пока пусто.</p>)}
      </div>
    </>
  )
}

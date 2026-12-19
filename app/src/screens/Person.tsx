import { useState } from 'react'
import { api, type Person as P } from '../api'
import { ErrorBox, Grid, Img, Loading, PageHeader, useLoad } from '../ui'
import { t, locale } from '../i18n'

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
            <Img src={p.photo} className="portrait" fallback="🎭" />
            <div>
              <h2>{p.name}</h2>
              {p.birthday && <p className="muted">{t('Родился(ась): {d}', { d: new Date(p.birthday).toLocaleDateString(locale()) })}</p>}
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
              {t(v.label)}
            </button>
          ))}
        </div>
        {person.loading && <Loading />}
        {p && !person.loading && (p.items.length ? <Grid items={p.items} /> : <p className="muted">{t('Здесь пока пусто.')}</p>)}
      </div>
    </>
  )
}

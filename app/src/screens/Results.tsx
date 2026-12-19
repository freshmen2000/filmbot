import type { Item } from '../api'
import { Grid, PageHeader } from '../ui'
import { t } from '../i18n'

export default function Results(p: { title: string; summary?: string | null; items: Item[]; cursor: string | null }) {
  return (
    <>
      <PageHeader title={p.title} />
      <div className="screen-body">
        {p.summary && <p className="note">{p.summary}</p>}
        {p.items.length ? <Grid items={p.items} cursor={p.cursor} /> : <p className="muted">{t('Ничего не нашлось 😿')}</p>}
      </div>
    </>
  )
}

import { useRef, useState } from 'react'
import { api, errorText, type FramesResult } from '../api'
import { useNav } from '../nav'
import { Loading, PageHeader, Poster } from '../ui'
import { t } from '../i18n'

const MAX = 3
const SIDE = 1280

/** Уменьшаем фото на телефоне до 1280 px (JPEG): быстрее загрузка, распознаванию этого хватает. */
function shrink(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const img = new Image()
    img.onload = () => {
      const k = Math.min(1, SIDE / Math.max(img.width, img.height))
      const canvas = document.createElement('canvas')
      canvas.width = Math.round(img.width * k)
      canvas.height = Math.round(img.height * k)
      canvas.getContext('2d')!.drawImage(img, 0, 0, canvas.width, canvas.height)
      URL.revokeObjectURL(url)
      resolve(canvas.toDataURL('image/jpeg', 0.85))
    }
    img.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error('bad_image'))
    }
    img.src = url
  })
}

export default function Frames() {
  const { push } = useNav()
  const input = useRef<HTMLInputElement>(null)
  const [shots, setShots] = useState<string[]>([])
  const [res, setRes] = useState<FramesResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const pick = async (files: FileList | null) => {
    if (!files?.length) return
    setErr(null)
    setRes(null)
    try {
      const added = await Promise.all(Array.from(files).slice(0, MAX - shots.length).map(shrink))
      setShots([...shots, ...added].slice(0, MAX))
    } catch {
      setErr(errorText('bad_image'))
    }
    if (input.current) input.current.value = ''
  }

  const find = async () => {
    setBusy(true)
    setErr(null)
    try {
      setRes(await api.frames(shots))
    } catch (e) {
      setErr(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const top = res?.items[0]

  return (
    <>
      <PageHeader title={t('Поиск по кадру')} />
      <div className="screen-body">
        <p className="muted">
          {t('Выберите 1–3 кадра из одного фильма: скриншоты без рамок, подписей и интерфейса плеера. Чем больше кадров, тем точнее.')}
        </p>
        <input ref={input} type="file" accept="image/*" multiple hidden onChange={(e) => pick(e.target.files)} />
        <div className="shots">
          {shots.map((s, i) => (
            <div key={i} className="shot">
              <img src={s} alt="" />
              <button onClick={() => setShots(shots.filter((_, j) => j !== i))} aria-label={t('Убрать')}>
                ✕
              </button>
            </div>
          ))}
          {shots.length < MAX && (
            <button className="shot add" onClick={() => input.current?.click()}>
              ＋<span>{t('кадр')}</span>
            </button>
          )}
        </div>
        <button className="btn accent" disabled={!shots.length || busy} onClick={find}>
          {busy ? t('Ищу…') : shots.length > 1 ? t('Найти фильм по {n} кадрам', { n: shots.length }) : t('Найти фильм')}
        </button>
        {busy && <Loading text={t('Сравниваю с десятками тысяч кадров…')} />}
        {err && <p className="error">{err}</p>}

        {res && !res.found && (
          <div className="card">
            <h3>{t('Не узнаю этот кадр 😿')}</h3>
            <p className="muted">
              {t('Лучше всего получается с кадрами из известных фильмов. Попробуйте другой кадр или добавьте ещё 1–2 из того же фильма.')}
            </p>
          </div>
        )}

        {res?.found && top && (
          <>
            <section className="card found" onClick={() => push({ kind: 'movie', id: top.id })}>
              <p className="muted">{res.sure ? t('🎯 Это, скорее всего:') : t('🤔 Больше всего похоже на:')}</p>
              <div className="movie-head">
                <Poster src={top.poster} alt={top.title} />
                <div>
                  <h2>{top.title}</h2>
                  {top.year && <p className="muted">{top.year}</p>}
                  <p className="muted">{t('Сходство кадра: {p}%', { p: Math.round((top.score ?? 0) * 100) })}</p>
                  <span className="link">{t('Открыть карточку →')}</span>
                </div>
              </div>
            </section>
            {!res.sure && shots.length < MAX && <p className="muted">{t('Добавьте ещё кадр из этого фильма — так я буду точнее.')}</p>}
            {res.items.length > 1 && (
              <section>
                <h3>{t('Ещё возможные варианты')}</h3>
                <div className="list">
                  {res.items.slice(1).map((m) => (
                    <button key={m.id} className="list-item" onClick={() => push({ kind: 'movie', id: m.id })}>
                      🎬 {m.title} {m.year ? `(${m.year})` : ''}
                    </button>
                  ))}
                </div>
              </section>
            )}
          </>
        )}
      </div>
    </>
  )
}

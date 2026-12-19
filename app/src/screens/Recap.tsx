import { useEffect, useState } from 'react'
import { Capacitor } from '@capacitor/core'
import { Directory, Filesystem } from '@capacitor/filesystem'
import { Share } from '@capacitor/share'
import { api, errorText } from '../api'
import { t } from '../i18n'
import { useNav } from '../nav'
import { ErrorBox, Loading, useLoad } from '../ui'

/** Год, за который показываем итоги: в декабре — текущий, в январе–ноябре — прошлый. */
export function recapYear(now = new Date()): number {
  return now.getMonth() === 11 ? now.getFullYear() : now.getFullYear() - 1
}

/** Баннер «Кино-итоги» — с 1 декабря по 31 января. */
export function recapSeason(now = new Date()): boolean {
  return now.getMonth() === 11 || now.getMonth() === 0
}

export default function Recap({ year }: { year: number }) {
  const { pop } = useNav()
  const recap = useLoad(() => api.recap(year), [year])
  const [i, setI] = useState(0)
  const [note, setNote] = useState<string | null>(null)
  const slides = recap.data?.slides ?? []

  useEffect(() => setI(0), [slides.length])

  if (recap.loading) return <Loading text={t('Собираю ваши итоги…')} />
  if (recap.error) return <ErrorBox text={recap.error} onRetry={recap.reload} />
  if (!slides.length) {
    return (
      <div className="screen-body center-col">
        <div className="logo">🎬</div>
        <h1>{t('Кино-итоги {year}', { year })}</h1>
        <p className="muted center-text">
          {t('Пока нечего подводить: отметьте фильмы, которые посмотрели в этом году, — в их карточке «Посмотрели? Оцените».')}
        </p>
        <button className="btn ghost wide" onClick={pop}>
          {t('Назад')}
        </button>
      </div>
    )
  }

  const go = (d: number) => setI((x) => Math.min(slides.length - 1, Math.max(0, x + d)))
  const fileName = (n: number) => `kinokot-${year}-${n + 1}.jpg`

  const share = async (all: boolean) => {
    setNote(null)
    const list = all ? slides.map((_, n) => n) : [i]
    try {
      if (Capacitor.isNativePlatform()) {
        const files: string[] = []
        for (const n of list) {
          const res = await Filesystem.writeFile({ path: fileName(n), data: slides[n], directory: Directory.Cache })
          files.push(res.uri)
        }
        await Share.share({ title: t('Мои кино-итоги {year}', { year }), files })
      } else {
        for (const n of list) {
          const a = document.createElement('a')
          a.href = `data:image/jpeg;base64,${slides[n]}`
          a.download = fileName(n)
          a.click()
        }
      }
    } catch (e) {
      // Пользователь закрыл окно «Поделиться» — это не ошибка
      const msg = String((e as Error)?.message ?? e)
      if (!/cancel/i.test(msg)) setNote(errorText(e))
    }
  }

  return (
    <div className="recap">
      <div className="recap-bars">
        {slides.map((_, n) => (
          <span key={n} className={n <= i ? 'on' : ''} />
        ))}
      </div>
      <button className="recap-close" aria-label={t('Закрыть')} onClick={pop}>
        ✕
      </button>
      <div className="recap-stage">
        <img src={`data:image/jpeg;base64,${slides[i]}`} alt={t('Кино-итоги {year}', { year })} />
        <button className="recap-tap left" aria-label={t('Назад')} onClick={() => go(-1)} />
        <button className="recap-tap right" aria-label={t('Дальше')} onClick={() => go(1)} />
      </div>
      <div className="recap-actions">
        <button className="btn accent" onClick={() => share(false)}>
          {t('📤 Поделиться')}
        </button>
        {slides.length > 1 && (
          <button className="btn ghost" onClick={() => share(true)}>
            {t('Все слайды')}
          </button>
        )}
      </div>
      {note && <p className="error center-text">{note}</p>}
    </div>
  )
}

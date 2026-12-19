import { Capacitor } from '@capacitor/core'
import { LocalNotifications } from '@capacitor/local-notifications'
import { Preferences } from '@capacitor/preferences'
import { api } from './api'
import { lang, t } from './i18n'

/**
 * Локальные уведомления раз в 2–3 дня вечером: «Фильм на вечер» по вкусу, «N лет назад вышел …», «Сыграем в квиз?».
 * Планирует сам телефон (без Google push): при каждом открытии приложения добираем расписание на ~10 дней вперёд.
 * Тексты на конкретные даты присылает сервер (/v1/digest).
 */

const KEY = 'kinokot.notify'
const FIRST_ID = 1000
const COUNT = 4
const CHANNEL = 'kinokot-tips'
// Язык + версия расписания: при смене любого из них уже запланированные уведомления пересоздаются
const PLAN_TAG = () => `${lang()}:2`

export const notificationsSupported = () => Capacitor.isNativePlatform()

export async function notificationsEnabled(): Promise<boolean> {
  const { value } = await Preferences.get({ key: KEY })
  return value !== 'off'
}

const ymd = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

async function ids(): Promise<number[]> {
  const { notifications } = await LocalNotifications.getPending()
  return notifications.map((n) => n.id).filter((id) => id >= FIRST_ID && id < FIRST_ID + 100)
}

async function cancelAll(): Promise<void> {
  const pending = await ids()
  if (pending.length) await LocalNotifications.cancel({ notifications: pending.map((id) => ({ id })) })
}

/** Добрать расписание. force — пересоздать (после смены языка или включения). */
export async function scheduleDigest(force = false): Promise<void> {
  if (!notificationsSupported() || !(await notificationsEnabled())) return
  try {
    const perm = await LocalNotifications.checkPermissions()
    if (perm.display !== 'granted') return
    // Сменили язык или обновили приложение с новыми типами уведомлений — пересоздаём расписание
    const { value: plannedLang } = await Preferences.get({ key: KEY + '.lang' })
    if (plannedLang !== PLAN_TAG()) force = true
    const pending = await ids()
    if (!force && pending.length >= 2) return
    await cancelAll()

    // Даты: через 2–3 дня, потом ещё через 2–3, … В 19:00–20:00 по времени телефона.
    const slots: Date[] = []
    const day = new Date()
    for (let i = 0; i < COUNT; i++) {
      day.setDate(day.getDate() + 2 + Math.round(Math.random()))
      const at = new Date(day)
      at.setHours(19, Math.floor(Math.random() * 60), 0, 0)
      slots.push(at)
    }
    const { items } = await api.digest(slots.map(ymd))
    const byDate = new Map(items.map((x) => [x.date, x]))
    const notifications = slots.flatMap((at, i) => {
      const x = byDate.get(ymd(at))
      return x
        ? [{
            id: FIRST_ID + i,
            title: x.title,
            body: x.body,
            schedule: { at, allowWhileIdle: false },
            channelId: CHANNEL,
            smallIcon: 'ic_stat_kinokot',
            iconColor: '#FFB347',
            extra: { kind: x.kind, movie_id: x.movie_id },
          }]
        : []
    })
    if (notifications.length) await LocalNotifications.schedule({ notifications })
    await Preferences.set({ key: KEY + '.lang', value: PLAN_TAG() })
  } catch {
    // нет сети или плагин недоступен — попробуем при следующем открытии
  }
}

/** Первый запуск: спрашиваем разрешение (Android 13+) и включаем уведомления, если человек согласился. */
export async function initNotifications(onOpen: (extra: { kind?: string; movie_id?: number | null }) => void) {
  if (!notificationsSupported()) return
  try {
    await LocalNotifications.createChannel({
      id: CHANNEL,
      name: t('Уведомления'),
      description: t('Раз в 2–3 дня вечером: фильм на вечер по вашему вкусу, юбилеи фильмов и приглашение в квиз.'),
      importance: 3,
    })
    await LocalNotifications.addListener('localNotificationActionPerformed', (e) => onOpen(e.notification.extra ?? {}))
    const { value } = await Preferences.get({ key: KEY })
    if (value === null) {
      const perm = await LocalNotifications.requestPermissions()
      await Preferences.set({ key: KEY, value: perm.display === 'granted' ? 'on' : 'off' })
    }
    await scheduleDigest()
  } catch {
    /* плагин недоступен в этой сборке */
  }
}

/** Переключатель в профиле. Возвращает итоговое состояние (false, если разрешение не дали). */
export async function setNotifications(on: boolean): Promise<boolean> {
  if (!on) {
    await Preferences.set({ key: KEY, value: 'off' })
    await cancelAll().catch(() => undefined)
    return false
  }
  const perm = await LocalNotifications.requestPermissions()
  if (perm.display !== 'granted') {
    await Preferences.set({ key: KEY, value: 'off' })
    return false
  }
  await Preferences.set({ key: KEY, value: 'on' })
  await scheduleDigest(true)
  return true
}

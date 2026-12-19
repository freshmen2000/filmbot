import { Preferences } from '@capacitor/preferences'

// Сессия хранится в приватном хранилище приложения (SharedPreferences на Android, localStorage в браузере).
// План: перейти на Android Keystore (плагин secure storage) перед публикацией в магазинах.
const KEY = 'kinokot.session.v1'

export interface Session {
  access: string
  refresh: string
  accountId: number
}

export async function loadSession(): Promise<Session | null> {
  const { value } = await Preferences.get({ key: KEY })
  if (!value) return null
  try {
    return JSON.parse(value) as Session
  } catch {
    return null
  }
}

export async function saveSession(session: Session): Promise<void> {
  await Preferences.set({ key: KEY, value: JSON.stringify(session) })
}

export async function clearSession(): Promise<void> {
  await Preferences.remove({ key: KEY })
}

import { useEffect, useState } from 'react'
import { Capacitor } from '@capacitor/core'
import { API_URL, api, errorText, type Provider } from '../api'
import { useAuth } from '../auth'
import { useLoginFlow, type Waiting } from '../flow'

export const PROVIDER_LABEL: Record<Provider, string> = {
  telegram: 'Telegram',
  yandex: 'Яндекс ID',
  vk: 'VK ID',
}

// Яндекс и VK возвращают пользователя только на https (или localhost). Пока API по http — с телефона они не работают.
export const oauthBlocked = (p: Provider) => p !== 'telegram' && API_URL.startsWith('http://') && Capacitor.getPlatform() !== 'web'

export function WaitingCard({ w, onCancel }: { w: Waiting; onCancel: () => void }) {
  return (
    <div className="card waiting">
      {w.provider === 'telegram' ? (
        <>
          <p>Откройте бота КиноКот в Telegram и проверьте код:</p>
          <div className="code">{(w.code || '').split('').join(' ')}</div>
          <p className="muted">Нажмите «✅ Это я», только если в боте тот же код. Потом вернитесь сюда.</p>
        </>
      ) : (
        <p>Подтвердите вход на странице {PROVIDER_LABEL[w.provider]} и вернитесь в приложение.</p>
      )}
      <div className="spinner" aria-label="Ждём подтверждения" />
      <button className="btn ghost" onClick={onCancel}>
        Отмена
      </button>
    </div>
  )
}

export default function Login() {
  const { signIn } = useAuth()
  const [providers, setProviders] = useState<Provider[]>(['telegram', 'yandex'])
  const [guestBusy, setGuestBusy] = useState(false)
  const flow = useLoginFlow(async (t) => signIn(t))

  useEffect(() => {
    api
      .providers()
      .then((list) => setProviders(list.filter((p): p is Provider => p !== 'guest')))
      .catch(() => undefined)
  }, [])

  const asGuest = async () => {
    setGuestBusy(true)
    flow.setError(null)
    try {
      await signIn(await api.guest())
    } catch (e) {
      flow.setError(errorText(e))
    } finally {
      setGuestBusy(false)
    }
  }

  return (
    <main className="screen login">
      <img className="logo-img" src="/icon-192.png" alt="КиноКот" />
      <h1>КиноКот</h1>
      <p className="muted">Фильмы под настроение, поиск по кадру и киноквизы</p>

      {flow.waiting ? (
        <WaitingCard w={flow.waiting} onCancel={flow.cancel} />
      ) : (
        <div className="actions">
          {providers.map((p) => (
            <button
              key={p}
              className={`btn provider ${p}`}
              disabled={oauthBlocked(p)}
              onClick={() => flow.start(p)}
            >
              Войти через {PROVIDER_LABEL[p]}
              {oauthBlocked(p) && <small>заработает после подключения домена</small>}
            </button>
          ))}
          <button className="btn ghost" disabled={guestBusy} onClick={asGuest}>
            {guestBusy ? 'Входим…' : 'Продолжить без регистрации'}
          </button>
        </div>
      )}

      {flow.error && <p className="error">{flow.error}</p>}
      <p className="fine">
        Без регистрации можно искать фильмы и играть. Вход нужен, чтобы сохранить библиотеку и связать её с ботом.
      </p>
    </main>
  )
}

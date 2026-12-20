import { useEffect, useState } from 'react'
import { Capacitor } from '@capacitor/core'
import { API_URL, api, errorText, type Provider } from '../api'
import { useAuth } from '../auth'
import { useLoginFlow, type Waiting } from '../flow'
import { t } from '../i18n'

export const PROVIDER_LABEL: Record<Provider, string> = {
  telegram: 'Telegram',
  get yandex() {
    return t('Яндекс ID')
  },
  vk: 'VK ID',
}

// Яндекс и VK возвращают пользователя только на https (или localhost). Пока API по http — с телефона они не работают.
export const oauthBlocked = (p: Provider) => p !== 'telegram' && API_URL.startsWith('http://') && Capacitor.getPlatform() !== 'web'

export function WaitingCard({ w, onCancel }: { w: Waiting; onCancel: () => void }) {
  return (
    <div className="card waiting">
      {w.provider === 'telegram' ? (
        <>
          <p>{t('Откройте бота КиноКот в Telegram и проверьте код:')}</p>
          <div className="code">{(w.code || '').split('').join(' ')}</div>
          <p className="muted">{t('Нажмите «✅ Это я», только если в боте тот же код. Потом вернитесь сюда.')}</p>
        </>
      ) : (
        <p>{t('Подтвердите вход на странице {p} и вернитесь в приложение.', { p: PROVIDER_LABEL[w.provider] })}</p>
      )}
      {/* В браузере всплывающее окно могут заблокировать — даём ссылку, которую человек откроет сам */}
      {Capacitor.getPlatform() === 'web' && w.url && (
        <a className="btn accent" href={w.url} target="_blank" rel="noopener">
          {w.provider === 'telegram' ? t('Открыть Telegram') : t('Открыть страницу входа')}
        </a>
      )}
      <div className="spinner" aria-label={t('Ждём подтверждения')} />
      <button className="btn ghost" onClick={onCancel}>
        {t('Отмена')}
      </button>
    </div>
  )
}

export default function Login() {
  const { signIn } = useAuth()
  const [providers, setProviders] = useState<Provider[]>(['telegram', 'yandex'])
  const [guestBusy, setGuestBusy] = useState(false)
  const flow = useLoginFlow(async (tokens) => signIn(tokens))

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
      <img className="logo-img" src="/icon-192.png" alt={t('КиноКот')} />
      <h1>{t('КиноКот')}</h1>
      <p className="muted">{t('Фильмы под настроение, поиск по кадру и киноквизы')}</p>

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
              {t('Войти через {p}', { p: PROVIDER_LABEL[p] })}
              {oauthBlocked(p) && <small>{t('заработает после подключения домена')}</small>}
            </button>
          ))}
          <button className="btn ghost" disabled={guestBusy} onClick={asGuest}>
            {guestBusy ? t('Входим…') : t('Продолжить без регистрации')}
          </button>
        </div>
      )}

      {flow.error && <p className="error">{flow.error}</p>}
      <p className="fine">
        {t('Без регистрации можно искать фильмы и играть. Вход нужен, чтобы сохранить библиотеку и связать её с ботом.')}
      </p>
    </main>
  )
}

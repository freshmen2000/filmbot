import { useState } from 'react'
import { errorText, type Me, type Provider } from '../api'
import { useAuth } from '../auth'
import { useLoginFlow } from '../flow'
import { oauthBlocked, PROVIDER_LABEL, WaitingCard } from './Login'

const ALL: Provider[] = ['telegram', 'yandex', 'vk']

export default function Profile({ me }: { me: Me }) {
  const { signIn, signOut, deleteAccount } = useAuth()
  const [note, setNote] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const flow = useLoginFlow(async (t, switched) => {
    await signIn(t)
    setNote(switched ? 'Вы вошли в уже существующий профиль КиноКота.' : 'Способ входа привязан.')
  })

  const missing = ALL.filter((p) => !me.providers.includes(p))
  const name = me.display_name || (me.guest ? 'Гость' : 'Киноман')

  const onDelete = async () => {
    if (!window.confirm('Удалить аккаунт КиноКота? Профиль и способы входа будут удалены безвозвратно.')) return
    setBusy(true)
    try {
      await deleteAccount()
    } catch (e) {
      setNote(errorText(e))
      setBusy(false)
    }
  }

  return (
    <main className="screen with-tabs">
      <header className="profile">
        {me.avatar_url ? <img className="avatar" src={me.avatar_url} alt="" /> : <div className="avatar">🐈</div>}
        <div>
          <h2>{name}</h2>
          <p className="muted">
            {me.guest ? 'Гостевой профиль' : `Вход: ${me.providers.map((p) => PROVIDER_LABEL[p]).join(', ')}`}
          </p>
        </div>
      </header>

      {note && <p className="note">{note}</p>}

      {flow.waiting ? (
        <WaitingCard w={flow.waiting} onCancel={flow.cancel} />
      ) : (
        missing.length > 0 && (
          <section className="card">
            <h3>{me.guest ? 'Сохраните прогресс' : 'Добавить способ входа'}</h3>
            <p className="muted">
              {me.guest
                ? 'Гостевой профиль живёт только на этом телефоне. Привяжите вход — и библиотека не потеряется.'
                : 'Чтобы входить, даже если один из сервисов недоступен.'}
            </p>
            <div className="actions">
              {missing.map((p) => (
                <button key={p} className={`btn provider ${p}`} disabled={oauthBlocked(p)} onClick={() => flow.start(p, true)}>
                  Привязать {PROVIDER_LABEL[p]}
                  {oauthBlocked(p) && <small>после подключения домена</small>}
                </button>
              ))}
            </div>
          </section>
        )
      )}
      {flow.error && <p className="error">{flow.error}</p>}

      <section className="card">
        <h3>О приложении</h3>
        <p className="muted">
          КиноКот {__APP_VERSION__}. Есть и бот в Telegram — @KinoKot4u_bot: если привязать Telegram, «Мои фильмы» будут
          общими в боте и в приложении.
        </p>
        <p className="fine">Данные о фильмах — TMDB. Этот продукт использует API TMDB, но не одобрен и не сертифицирован TMDB.</p>
      </section>

      <div className="actions bottom">
        <button className="btn ghost" disabled={busy} onClick={signOut}>
          Выйти
        </button>
        <button className="btn danger" disabled={busy} onClick={onDelete}>
          Удалить аккаунт
        </button>
      </div>
    </main>
  )
}

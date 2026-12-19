import { useEffect, useState } from 'react'
import { api, errorText, type Me, type Provider } from '../api'
import { useAuth } from '../auth'
import { useLoginFlow } from '../flow'
import { oauthBlocked, PROVIDER_LABEL, WaitingCard } from './Login'
import { lang, setLang, t, type Lang } from '../i18n'
import { notificationsEnabled, notificationsSupported, setNotifications } from '../notify'

const ALL: Provider[] = ['telegram', 'yandex', 'vk']

export default function Profile({ me }: { me: Me }) {
  const { signIn, signOut, deleteAccount } = useAuth()
  const [note, setNote] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const flow = useLoginFlow(async (tokens, switched) => {
    await signIn(tokens)
    setNote(switched ? t('Вы вошли в уже существующий профиль КиноКота.') : t('Способ входа привязан.'))
  })

  const [notify, setNotify] = useState(false)
  const [notifyNote, setNotifyNote] = useState<string | null>(null)
  useEffect(() => {
    notificationsEnabled().then(setNotify)
  }, [])
  const toggleNotify = async () => {
    setNotifyNote(null)
    const result = await setNotifications(!notify).catch(() => false)
    setNotify(result)
    if (!notify && !result) setNotifyNote(t('Разрешите уведомления для КиноКота в настройках телефона.'))
  }
  const LANGS: { key: Lang; label: string }[] = [
    { key: 'ru', label: 'Русский' },
    { key: 'en', label: 'English' },
  ]

  // Привязать можно только то, что включено на сервере (например, VK ID — когда задан VK_CLIENT_ID)
  const [available, setAvailable] = useState<Provider[]>(['telegram'])
  useEffect(() => {
    api
      .providers()
      .then((list) => setAvailable(ALL.filter((p) => list.includes(p))))
      .catch(() => undefined)
  }, [])
  const missing = available.filter((p) => !me.providers.includes(p))
  const name = me.display_name || (me.guest ? t('Гость') : t('Киноман'))

  const onDelete = async () => {
    if (!window.confirm(t('Удалить аккаунт КиноКота? Профиль и способы входа будут удалены безвозвратно.'))) return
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
            {me.guest ? t('Гостевой профиль') : t('Вход: {list}', { list: me.providers.map((p) => PROVIDER_LABEL[p]).join(', ') })}
          </p>
        </div>
      </header>

      {note && <p className="note">{note}</p>}

      {flow.waiting ? (
        <WaitingCard w={flow.waiting} onCancel={flow.cancel} />
      ) : (
        missing.length > 0 && (
          <section className="card">
            <h3>{me.guest ? t('Сохраните прогресс') : t('Добавить способ входа')}</h3>
            <p className="muted">
              {me.guest
                ? t('Гостевой профиль живёт только на этом телефоне. Привяжите вход — и библиотека не потеряется.')
                : t('Чтобы входить, даже если один из сервисов недоступен.')}
            </p>
            <div className="actions">
              {missing.map((p) => (
                <button key={p} className={`btn provider ${p}`} disabled={oauthBlocked(p)} onClick={() => flow.start(p, true)}>
                  {t('Привязать {p}', { p: PROVIDER_LABEL[p] })}
                  {oauthBlocked(p) && <small>{t('после подключения домена')}</small>}
                </button>
              ))}
            </div>
          </section>
        )
      )}
      {flow.error && <p className="error">{flow.error}</p>}

      <section className="card">
        <h3>{t('Язык')}</h3>
        <div className="segmented">
          {LANGS.map((l) => (
            <button key={l.key} className={lang() === l.key ? 'on' : ''} onClick={() => lang() !== l.key && setLang(l.key)}>
              {l.label}
            </button>
          ))}
        </div>
      </section>

      <section className="card">
        <div className="setting-row">
          <h3>{t('Уведомления')}</h3>
          {notificationsSupported() && (
            <button
              className={`switch ${notify ? 'on' : ''}`}
              role="switch"
              aria-checked={notify}
              aria-label={notify ? t('Включены') : t('Выключены')}
              onClick={toggleNotify}
            />
          )}
        </div>
        <p className="muted">
          {notificationsSupported()
            ? t('Раз в 2–3 дня вечером: фильм на вечер по вашему вкусу, юбилеи фильмов и приглашение в квиз.')
            : t('Уведомления приходят только в приложении для Android.')}
        </p>
        {notifyNote && <p className="error">{notifyNote}</p>}
      </section>

      <section className="card">
        <h3>{t('О приложении')}</h3>
        <p className="muted">
          {t('КиноКот {v}. Есть и бот в Telegram — @KinoKot4u_bot: если привязать Telegram, «Мои фильмы» будут общими в боте и в приложении.', { v: __APP_VERSION__ })}
        </p>
        <p className="fine">{t('Данные о фильмах — TMDB. Этот продукт использует API TMDB, но не одобрен и не сертифицирован TMDB.')}</p>
      </section>

      <div className="actions bottom">
        <button className="btn ghost" disabled={busy} onClick={signOut}>
          {t('Выйти')}
        </button>
        <button className="btn danger" disabled={busy} onClick={onDelete}>
          {t('Удалить аккаунт')}
        </button>
      </div>
    </main>
  )
}

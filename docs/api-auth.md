# API КиноКота: вход в приложение (v3.0)

Базовый адрес: `API_PUBLIC_URL` (сейчас в домашней сети — `http://192.168.0.128:8090`).
Все ответы — JSON, ошибки — `{"error": "<код>"}` с HTTP-статусом. Swagger: `/docs` (при `API_DOCS=1`).

## Токены
- `access_token` — JWT на 15 минут, передаётся в заголовке `Authorization: Bearer <access_token>`.
- `refresh_token` — на 30 дней, **одноразовый**: каждый `/v1/auth/refresh` выдаёт новую пару.
  Если старый refresh пришёл повторно (признак кражи), отзывается вся цепочка — нужно войти заново.
- В приложении хранить в защищённом хранилище (Android Keystore), не в localStorage.

## Способы входа
| Способ | Как |
|---|---|
| Гость | `POST /v1/auth/guest {"device": "Pixel 7"}` → токены сразу |
| Telegram / Яндекс ID / VK ID | поток входа (ниже) |

`GET /v1/auth/providers` → `{"providers": ["guest", "telegram", "yandex", "vk"]}` — какие кнопки показывать.

## Поток входа (Telegram, Яндекс, VK — одинаково)
1. `POST /v1/auth/flows {"provider": "telegram" | "yandex" | "vk", "device": "Pixel 7", "link": false}`
   → `{"flow_id", "open_url", "confirm_code", "expires_in": 300}`
   - `link: true` + `Authorization` — привязать способ входа к текущему аккаунту (например, гость → Telegram).
2. Приложение открывает `open_url` (Telegram — бот с кнопкой «✅ Это я», Яндекс/VK — их страница входа)
   и для Telegram показывает `confirm_code` крупно: «Сверьте код в боте».
3. Приложение раз в 2 секунды опрашивает `GET /v1/auth/flows/{flow_id}`:
   - `{"status": "pending"}` — ждём;
   - `{"status": "done", "tokens": {...}, "switched_account": false}` — вход выполнен;
     `switched_account: true` — гость вошёл в уже существующий аккаунт (данные гостя пока не переносятся);
   - `denied` — пользователь отказался; `error` (`identity_taken`, `provider_error`, …); `expired` — 5 минут прошло.
   Результат отдаётся **один раз**.

`flow_id` знает только приложение; в `open_url` его нет — поэтому перехват ссылки не даёт токенов.
Яндекс и VK возвращают пользователя на `/v1/auth/callback/{provider}` (страница «Готово, вернитесь в приложение»),
обмен кода на токен и проверка `client_id` — на сервере (PKCE S256, секреты не попадают в приложение).

## Аккаунт
- `GET /v1/me` → `{"id", "display_name", "avatar_url", "providers": [...], "telegram_id", "guest"}`
- `DELETE /v1/me` → 204: удаляет аккаунт, привязки и сессии (требование Google Play / RuStore).
- `POST /v1/auth/logout {"refresh_token"}` → 204.

## Лимиты (на IP, в час)
гость — 10, потоки входа — 30, refresh — 120. Превышение — `429 rate_limited`.

## Хранение
`app_accounts`, `app_identities (provider, subject)`, `app_sessions` (только SHA-256 refresh-токенов) — в `bot/schema.sql`.
Персональные данные: имя и аватар от провайдера, id у провайдера. Почту и телефон не запрашиваем.

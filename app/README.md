# КиноКот — приложение (Android, позже iOS и веб)

React + Vite + Capacitor. Ходит в API КиноКота (`../api`, описание — `../docs/api-auth.md`).

## v0.1
- Вход: гость, Telegram (через бота, с кодом сверки), Яндекс ID, VK ID — кнопки берутся из `/v1/auth/providers`.
- Профиль: имя и аватар, привязка других способов входа, выход, удаление аккаунта.
- Токены обновляются сами (refresh с ротацией); при отзыве сессии — возврат на экран входа.

Пока API доступно по `http://192.168.0.128:8090`, приложение работает только в домашнем Wi-Fi,
а Яндекс/VK на телефоне отключены (они требуют https). Когда будет домен — `VITE_API_URL=https://<домен>`
и убрать `cleartext: true` из `capacitor.config.ts`.

## Первая настройка (один раз, на devbox)
```bash
cd ~/filmbot/app
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD":/app -w /app node:22 bash setup.sh
cd ~/filmbot && git add app .github/workflows/app.yml .dockerignore && git commit -m "app v0.1" && git push
```

## Сборка APK
GitHub → Actions → **app** → последний запуск → Artifacts → `kinokot-debug-apk` (zip с `app-debug.apk`).
Собирается при каждом push в `app/`. Адрес API — переменная репозитория `KINOKOT_API_URL`
(Settings → Secrets and variables → Actions → Variables), по умолчанию домашний.

Установка на телефон: скачать, распаковать, открыть `app-debug.apk`, разрешить установку из этого источника.
Это отладочная сборка (подписана тестовым ключом) — для RuStore понадобится релизный ключ подписи.

## Разработка в браузере
```bash
docker run --rm -it -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD":/app -w /app -p 5173:5173 node:22 npm run dev
```
Открыть `http://192.168.0.128:5173` (API должен разрешать этот origin: `API_CORS_ORIGINS` в `../.env`).

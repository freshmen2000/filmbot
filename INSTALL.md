# КиноКот v3.7 (сервер) + приложение v1.4 — подготовка к RuStore

## 1. Код (devbox)
    cd ~/filmbot
    unzip -o ~/kinokot-v3.7-app-v1.4.zip -d /tmp/k && cp -r /tmp/k/kinokot-v3.7-app-v1.4/. . && rm -rf /tmp/k
    git rm -q app/add-notifications.sh app/upgrade-android9.sh
    sed -i 's/"--proxy-headers"\]/"--proxy-headers", "--no-access-log"]/' docker-compose.yml
    sed -i 's/"version": "1.3.0"/"version": "1.4.0"/' app/package.json
    python3 app/android-hardening.py

## 2. VK ID
id.vk.ru/business/go → создать приложение, платформа «Web»:
- базовый домен: xn--h1adblfb2a.xn--p1ai
- доверенный Redirect URL: https://xn--h1adblfb2a.xn--p1ai/v1/auth/callback/vk
В .env: VK_CLIENT_ID=<ID приложения> (ID публичный, защищённого ключа не нужно — PKCE).

    docker compose up -d --build bot api
    sleep 5; curl -s https://xn--h1adblfb2a.xn--p1ai/v1/auth/providers

## 3. Сайт: главная, /privacy, /delete
Заполните deploy/edge/site.env (ФИО и почта для пользователей — они будут на сайте), затем:

    ./deploy/edge/site-deploy.sh

## 4. Сторож «дом недоступен»
    ./deploy/edge/watchdog/install.sh
Должно прийти сообщение в Telegram от бота.

## 5. APK 1.4.0
    git add -A && git commit -m "v3.7 / app 1.4: VK ID, сайт, privacy, сторож" && git push

Текст карточки, чек-лист и список скриншотов для RuStore — docs/rustore.md.

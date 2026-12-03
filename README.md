# KinoKot — Telegram-бот для подбора фильмов

[@KinoKot4u_bot](https://t.me/KinoKot4u_bot) подбирает фильм под настроение за 20 секунд, ведёт список «Посмотреть позже» и запоминает оценки и отзывы.

## Возможности (v1)

- **Фильм под настроение** — опрос из 5 вопросов → подборка из 5 фильмов в одном сообщении-карусели
- **Карточка фильма** — постер, рейтинг, жанры, режиссёр, актёры, описание, трейлер, похожие фильмы
- **Мои фильмы** — «Посмотреть позже» и «Просмотрено» с оценкой 1–10 и отзывом, личная статистика
- **Поиск** свободным текстом и **случайный фильм**

В планах: актёры и фильмография, интересные факты, ежемесячные «Кино-итоги», КиноКвиз для бесед.

## Стек

| Слой | Технологии |
|---|---|
| Бот | Python 3.12, aiogram 3, httpx |
| Данные | PostgreSQL 16 (asyncpg), Redis 7 (FSM, кэш TMDB, rate limit) |
| Внешние API | TMDB, Telegram Bot API — через xray-клиент (VLESS Reality) |
| Инфраструктура | Docker Compose (dev), k3s + Argo CD (prod, в работе) |
| CI | GitHub Actions: ruff, сборка образа |

## Архитектура

```
Telegram ⇄ xray-клиент ⇄ VPS (NL) ⇄ Telegram API / TMDB
              ▲
   бот (aiogram) ── PostgreSQL
              └──── Redis
```

Бот работает на домашнем сервере (Proxmox). Внешний трафик идёт через собственный VPS: у провайдера подменяется DNS для TMDB.

## Запуск

```bash
cp .env.example .env          # заполнить BOT_TOKEN, TMDB_TOKEN, POSTGRES_PASSWORD, XRAY_*
set -a; . ./.env; set +a
envsubst < xray/config.template.json > xray/config.json
docker compose up -d --build
docker compose logs -f bot
```

## Структура

```
bot/
├── main.py          # точка входа, сборка Dispatcher
├── config.py        # переменные окружения
├── db.py, schema.sql# PostgreSQL: пользователи, списки, снимки фильмов
├── tmdb.py          # клиент TMDB с кэшем в Redis
├── carousel.py      # выборка и показ подборки
├── ui.py            # тексты, клавиатуры, рендер сообщений
├── middlewares.py   # учёт пользователей, ограничение частоты
└── handlers/        # опрос, карусель, карточка, отзывы, списки, поиск
```

## Данные

Данные о фильмах предоставлены [TMDB](https://www.themoviedb.org). Этот продукт использует TMDB API, но не одобрен и не сертифицирован TMDB.

## Лицензия

MIT

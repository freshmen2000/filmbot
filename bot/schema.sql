-- Схема KinoKot. Применяется при старте бота, все команды идемпотентны.
-- Таблицы для квиза и Кино-итогов создаются уже в v1, чтобы история копилась с первого дня.

CREATE TABLE IF NOT EXISTS users (
    id              BIGINT PRIMARY KEY,            -- Telegram user id
    username        TEXT,
    first_name      TEXT,
    language        TEXT,
    timezone        TEXT NOT NULL DEFAULT 'Europe/Moscow',
    reports_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    active          BOOLEAN NOT NULL DEFAULT TRUE,  -- FALSE, если пользователь заблокировал бота
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Снимок фильма на момент добавления: нужен итогам (жанры, актёры, длительность)
-- без повторных запросов к TMDB.
CREATE TABLE IF NOT EXISTS movie_snapshots (
    tmdb_id        INTEGER PRIMARY KEY,
    title          TEXT NOT NULL,
    original_title TEXT,
    year           INTEGER,
    runtime        INTEGER,
    genre_ids      INTEGER[] NOT NULL DEFAULT '{}',
    genre_names    TEXT[] NOT NULL DEFAULT '{}',
    countries      TEXT[] NOT NULL DEFAULT '{}',
    director       TEXT,
    cast_names     TEXT[] NOT NULL DEFAULT '{}',
    cast_ids       INTEGER[] NOT NULL DEFAULT '{}',
    vote_average   REAL,
    vote_count     INTEGER,
    poster_path    TEXT,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS user_movies (
    user_id    BIGINT  NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tmdb_id    INTEGER NOT NULL REFERENCES movie_snapshots(tmdb_id),
    status     TEXT    NOT NULL CHECK (status IN ('want', 'watched')),
    rating     SMALLINT CHECK (rating BETWEEN 1 AND 10),
    review     TEXT,
    added_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    watched_at TIMESTAMPTZ,
    PRIMARY KEY (user_id, tmdb_id)
);
CREATE INDEX IF NOT EXISTS user_movies_status_idx  ON user_movies (user_id, status);
CREATE INDEX IF NOT EXISTS user_movies_watched_idx ON user_movies (watched_at);

-- Ответы опроса «под настроение»: источник «настроения месяца».
CREATE TABLE IF NOT EXISTS mood_answers (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    mood       TEXT,
    company    TEXT,
    duration   TEXT,
    era        TEXT,
    excludes   TEXT[] NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS mood_answers_user_idx ON mood_answers (user_id, created_at);

-- Заготовки под КиноКвиз (v1.2) и Кино-итоги (v1.1).
CREATE TABLE IF NOT EXISTS quiz_games (
    id          BIGSERIAL PRIMARY KEY,
    chat_id     BIGINT NOT NULL,
    mode        TEXT NOT NULL,
    pack        TEXT,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS quiz_scores (
    game_id BIGINT NOT NULL REFERENCES quiz_games(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL,
    points  INTEGER NOT NULL DEFAULT 0,
    correct INTEGER NOT NULL DEFAULT 0,
    place   INTEGER,
    PRIMARY KEY (game_id, user_id)
);

CREATE TABLE IF NOT EXISTS reports (
    user_id  BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    period   TEXT   NOT NULL,              -- '2026-12' или '2026'
    sent_at  TIMESTAMPTZ,
    file_ids TEXT[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (user_id, period)
);

CREATE TABLE IF NOT EXISTS media_cache (
    tmdb_path TEXT PRIMARY KEY,
    file_id   TEXT NOT NULL
);

-- Поиск по кадру (v2.2): отпечатки кадров TMDB моделью SigLIP so400m (1152 измерения).
-- Нужен образ PostgreSQL с pgvector (pgvector/pgvector:pg16). При смене модели — новая размерность и переиндексация.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS frame_movies (
    tmdb_id    INTEGER PRIMARY KEY,
    title      TEXT NOT NULL,
    year       INTEGER,
    frames     INTEGER NOT NULL DEFAULT 0,
    indexed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS frames (
    id        BIGSERIAL PRIMARY KEY,
    tmdb_id   INTEGER NOT NULL REFERENCES frame_movies(tmdb_id) ON DELETE CASCADE,
    path      TEXT NOT NULL UNIQUE,
    embedding halfvec(1152) NOT NULL
);
CREATE INDEX IF NOT EXISTS frames_tmdb ON frames (tmdb_id);
CREATE INDEX IF NOT EXISTS frames_hnsw ON frames USING hnsw (embedding halfvec_cosine_ops);

-- Оценки поиска по кадру (v2.2.1): угадал ли бот. По ним считаем точность и подбираем пороги.
CREATE TABLE IF NOT EXISTS frame_feedback (
    id           BIGSERIAL PRIMARY KEY,
    user_id      BIGINT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    verdict      TEXT NOT NULL CHECK (verdict IN ('ok', 'alt', 'no')),  -- угадал / есть среди вариантов / мимо
    frames_count SMALLINT NOT NULL,
    sure         BOOLEAN NOT NULL,             -- бот говорил «похоже, это» (true) или «не уверен» (false)
    top_tmdb_id  INTEGER NOT NULL,
    top_score    REAL NOT NULL,
    top_best     REAL NOT NULL,
    second_score REAL,
    candidates   JSONB NOT NULL
);

-- Кадры из официальных трейлеров (v2.3): какие фильмы уже обработаны.
CREATE TABLE IF NOT EXISTS trailer_runs (
    tmdb_id      INTEGER PRIMARY KEY,
    status       TEXT NOT NULL,          -- ok / no_trailer / unavailable / no_frames
    frames       INTEGER NOT NULL DEFAULT 0,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Подсказка по лицам (v2.4): портреты актёров из TMDB → отпечатки ArcFace (512 измерений).
-- Используются только чтобы поднять в выдаче фильмы с похожим актёром; лица пользователей не сохраняются.
CREATE TABLE IF NOT EXISTS movie_cast (
    tmdb_id   INTEGER NOT NULL REFERENCES frame_movies(tmdb_id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL,
    ord       SMALLINT NOT NULL,
    PRIMARY KEY (tmdb_id, person_id)
);
CREATE INDEX IF NOT EXISTS movie_cast_person ON movie_cast (person_id);

CREATE TABLE IF NOT EXISTS actor_faces (
    id        BIGSERIAL PRIMARY KEY,
    person_id INTEGER NOT NULL,
    path      TEXT NOT NULL UNIQUE,
    embedding halfvec(512) NOT NULL
);
CREATE INDEX IF NOT EXISTS actor_faces_person ON actor_faces (person_id);
CREATE INDEX IF NOT EXISTS actor_faces_hnsw ON actor_faces USING hnsw (embedding halfvec_cosine_ops);

CREATE TABLE IF NOT EXISTS actor_runs (   -- чьи портреты уже обработаны (в т. ч. без найденного лица)
    person_id    INTEGER PRIMARY KEY,
    faces        INTEGER NOT NULL DEFAULT 0,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- КиноКвиз командами (v2.5): итог каждой команды в игре.
CREATE TABLE IF NOT EXISTS quiz_team_results (
    game_id  BIGINT NOT NULL REFERENCES quiz_games(id) ON DELETE CASCADE,
    team_no  SMALLINT NOT NULL,
    name     TEXT NOT NULL,
    points   INTEGER NOT NULL,
    members  BIGINT[] NOT NULL,
    PRIMARY KEY (game_id, team_no)
);

-- ===== Приложение и веб-версия (v3.0): аккаунты, привязки к провайдерам, сессии ======================
-- Аккаунт приложения отдельный от users (там id = Telegram id). Гость = аккаунт без привязок.
CREATE TABLE IF NOT EXISTS app_accounts (
    id           BIGSERIAL PRIMARY KEY,
    display_name TEXT,
    avatar_url   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Кто стоит за аккаунтом: telegram (subject = Telegram id), yandex, vk (subject = id у провайдера).
CREATE TABLE IF NOT EXISTS app_identities (
    provider   TEXT   NOT NULL CHECK (provider IN ('telegram', 'yandex', 'vk')),
    subject    TEXT   NOT NULL,
    account_id BIGINT NOT NULL REFERENCES app_accounts (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (provider, subject)
);
CREATE INDEX IF NOT EXISTS app_identities_account ON app_identities (account_id);

-- Refresh-токены (только SHA-256). family — цепочка ротаций одного входа: повтор старого токена
-- отзывает всю цепочку.
CREATE TABLE IF NOT EXISTS app_sessions (
    id           BIGSERIAL PRIMARY KEY,
    account_id   BIGINT NOT NULL REFERENCES app_accounts (id) ON DELETE CASCADE,
    family       UUID   NOT NULL,
    refresh_hash BYTEA  NOT NULL UNIQUE,
    device       TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ NOT NULL,
    revoked_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS app_sessions_family ON app_sessions (family);
CREATE INDEX IF NOT EXISTS app_sessions_account ON app_sessions (account_id);

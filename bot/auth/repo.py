"""SQL для аккаунтов приложения (таблицы app_* в schema.sql)."""
from datetime import datetime, timedelta, timezone


class IdentityTaken(Exception):
    """Этот аккаунт провайдера уже привязан к другому аккаунту КиноКота."""


class AccountRepo:
    def __init__(self, pool):
        self.pool = pool

    # --- аккаунты --------------------------------------------------------

    async def create_account(self, name: str | None = None, avatar_url: str | None = None) -> int:
        return await self.pool.fetchval(
            "INSERT INTO app_accounts (display_name, avatar_url) VALUES ($1, $2) RETURNING id", name, avatar_url)

    async def get_account(self, account_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT a.id, a.display_name, a.avatar_url, a.created_at,
                   COALESCE(array_agg(i.provider ORDER BY i.provider) FILTER (WHERE i.provider IS NOT NULL),
                            '{}') AS providers,
                   max(i.subject) FILTER (WHERE i.provider = 'telegram') AS telegram_id
              FROM app_accounts a LEFT JOIN app_identities i ON i.account_id = a.id
             WHERE a.id = $1
             GROUP BY a.id
            """, account_id)
        if not row:
            return None
        data = dict(row)
        data["providers"] = list(data["providers"])
        data["telegram_id"] = int(data["telegram_id"]) if data["telegram_id"] else None
        return data

    async def update_profile(self, account_id: int, name: str | None, avatar_url: str | None) -> None:
        await self.pool.execute(
            """UPDATE app_accounts SET display_name = COALESCE($2, display_name),
                      avatar_url = COALESCE($3, avatar_url), last_seen = now() WHERE id = $1""",
            account_id, name, avatar_url)

    async def touch(self, account_id: int) -> None:
        await self.pool.execute("UPDATE app_accounts SET last_seen = now() WHERE id = $1", account_id)

    async def delete_account(self, account_id: int) -> None:
        # Библиотека аккаунта без Telegram живёт под users.id = -id аккаунта. Библиотеку Telegram-пользователя
        # не трогаем: она общая с ботом. Привязки и сессии удаляются каскадом (ON DELETE CASCADE).
        await self.pool.execute("DELETE FROM users WHERE id = $1", -account_id)
        await self.pool.execute("DELETE FROM app_accounts WHERE id = $1", account_id)

    # --- библиотека фильмов (таблицы бота users / user_movies) ------------------------------

    async def ensure_library_user(self, uid: int, name: str | None) -> None:
        """Строка в users для библиотеки. Отрицательный id — аккаунт приложения без Telegram:
        ему не шлём Кино-итоги и рассылки (active = FALSE)."""
        await self.pool.execute(
            """INSERT INTO users (id, first_name, active, reports_enabled) VALUES ($1, $2, $3, $3)
               ON CONFLICT (id) DO NOTHING""", uid, name, uid > 0)

    async def move_library(self, from_uid: int, to_uid: int) -> None:
        """Перенос библиотеки (гость → Telegram или в существующий аккаунт). Совпадения — в пользу цели."""
        if from_uid == to_uid:
            return
        async with self.pool.acquire() as conn, conn.transaction():
            if not await conn.fetchval("SELECT 1 FROM user_movies WHERE user_id = $1 LIMIT 1", from_uid):
                return
            await conn.execute(
                """INSERT INTO users (id, active, reports_enabled) VALUES ($1, $2, $2) ON CONFLICT (id) DO NOTHING""",
                to_uid, to_uid > 0)
            await conn.execute(
                """INSERT INTO user_movies (user_id, tmdb_id, status, rating, review, added_at, watched_at)
                   SELECT $2, tmdb_id, status, rating, review, added_at, watched_at FROM user_movies
                    WHERE user_id = $1
                   ON CONFLICT (user_id, tmdb_id) DO NOTHING""", from_uid, to_uid)
            await conn.execute("DELETE FROM user_movies WHERE user_id = $1", from_uid)

    # --- привязки к провайдерам -------------------------------------------

    async def find_identity(self, provider: str, subject: str) -> int | None:
        return await self.pool.fetchval(
            "SELECT account_id FROM app_identities WHERE provider = $1 AND subject = $2", provider, subject)

    async def add_identity(self, account_id: int, provider: str, subject: str) -> None:
        inserted = await self.pool.fetchval(
            """INSERT INTO app_identities (provider, subject, account_id) VALUES ($1, $2, $3)
               ON CONFLICT (provider, subject) DO NOTHING RETURNING account_id""",
            provider, subject, account_id)
        if inserted is None and await self.find_identity(provider, subject) != account_id:
            raise IdentityTaken(provider)

    async def has_provider(self, account_id: int, provider: str) -> bool:
        return bool(await self.pool.fetchval(
            "SELECT 1 FROM app_identities WHERE account_id = $1 AND provider = $2", account_id, provider))

    # --- сессии (refresh-токены) -------------------------------------------

    async def create_session(self, account_id: int, family: str, refresh_hash: bytes, device: str | None,
                             ttl_seconds: int) -> None:
        await self.pool.execute(
            """INSERT INTO app_sessions (account_id, family, refresh_hash, device, expires_at)
               VALUES ($1, $2, $3, $4, $5)""",
            account_id, family, refresh_hash, device,
            datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds))

    async def session_by_hash(self, refresh_hash: bytes) -> dict | None:
        row = await self.pool.fetchrow(
            """SELECT id, account_id, family::text AS family, device, expires_at, revoked_at
                 FROM app_sessions WHERE refresh_hash = $1""", refresh_hash)
        return dict(row) if row else None

    async def revoke_session(self, session_id: int) -> bool:
        """True, если сессию отозвали сейчас (а не кто-то раньше) — защита от гонки при ротации."""
        return bool(await self.pool.fetchval(
            "UPDATE app_sessions SET revoked_at = now() WHERE id = $1 AND revoked_at IS NULL RETURNING id",
            session_id))

    async def revoke_family(self, family: str) -> None:
        await self.pool.execute(
            "UPDATE app_sessions SET revoked_at = now() WHERE family = $1::uuid AND revoked_at IS NULL", family)

    async def family_active(self, family: str) -> bool:
        return bool(await self.pool.fetchval(
            "SELECT 1 FROM app_sessions WHERE family = $1::uuid AND revoked_at IS NULL AND expires_at > now()",
            family))

"""Потоки входа в Redis. Этот модуль нужен и API, и боту (бот только подтверждает вход через Telegram)."""
import json
import secrets
import time
from dataclasses import asdict, dataclass, field

FLOW_TTL = 5 * 60
PROVIDERS = ("telegram", "yandex", "vk")

# Статусы: pending — ждём пользователя; confirmed — личность подтверждена, токены ещё не выданы;
# done — токены выданы (поток удаляется); denied — пользователь отказался; error — сбой провайдера.
PENDING, CONFIRMED, DENIED, ERROR = "pending", "confirmed", "denied", "error"


@dataclass
class Identity:
    provider: str
    subject: str            # id пользователя у провайдера
    name: str | None = None
    avatar_url: str | None = None


@dataclass
class Flow:
    id: str
    provider: str
    key: str                          # nonce для Telegram или state для OAuth: он уходит в ссылку
    created: float
    status: str = PENDING
    confirm_code: str | None = None   # код сверки (Telegram): показывается в приложении и в боте
    link_account_id: int | None = None
    pkce_verifier: str | None = None
    identity: Identity | None = None
    error: str | None = None
    extra: dict = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str) -> "Flow":
        data = json.loads(raw)
        ident = data.pop("identity", None)
        return cls(**data, identity=Identity(**ident) if ident else None)


def _flow_key(flow_id: str) -> str:
    return f"auth:flow:{flow_id}"


def _index_key(provider: str, key: str) -> str:
    return f"auth:idx:{provider}:{key}"


class FlowStore:
    """Хранилище потоков. redis — redis.asyncio.Redis(decode_responses=True) или совместимый объект."""

    def __init__(self, redis):
        self.redis = redis

    async def create(self, provider: str, link_account_id: int | None = None,
                     pkce_verifier: str | None = None, extra: dict | None = None) -> Flow:
        if provider not in PROVIDERS:
            raise ValueError(f"неизвестный провайдер {provider}")
        flow = Flow(
            id=secrets.token_urlsafe(24),
            provider=provider,
            key=secrets.token_urlsafe(24),
            created=time.time(),
            confirm_code=f"{secrets.randbelow(10000):04d}" if provider == "telegram" else None,
            link_account_id=link_account_id,
            pkce_verifier=pkce_verifier,
            extra=extra or {},
        )
        await self.save(flow)
        await self.redis.set(_index_key(provider, flow.key), flow.id, ex=FLOW_TTL)
        return flow

    async def save(self, flow: Flow) -> None:
        ttl = max(1, int(FLOW_TTL - (time.time() - flow.created)))
        await self.redis.set(_flow_key(flow.id), flow.to_json(), ex=ttl)

    async def get(self, flow_id: str) -> Flow | None:
        raw = await self.redis.get(_flow_key(flow_id))
        return Flow.from_json(raw) if raw else None

    async def by_key(self, provider: str, key: str) -> Flow | None:
        flow_id = await self.redis.get(_index_key(provider, key))
        return await self.get(flow_id) if flow_id else None

    async def delete(self, flow: Flow) -> None:
        await self.redis.delete(_flow_key(flow.id), _index_key(flow.provider, flow.key))

    async def confirm(self, flow: Flow, identity: Identity) -> bool:
        """Личность подтверждена провайдером. False — поток уже не ждёт подтверждения."""
        if flow.status != PENDING:
            return False
        flow.status, flow.identity = CONFIRMED, identity
        await self.save(flow)
        # Ссылка одноразовая: повторный переход по ней поток уже не найдёт.
        await self.redis.delete(_index_key(flow.provider, flow.key))
        return True

    async def fail(self, flow: Flow, status: str, error: str | None = None) -> None:
        if flow.status != PENDING:
            return
        flow.status, flow.error = status, error
        await self.save(flow)
        await self.redis.delete(_index_key(flow.provider, flow.key))


async def hit_rate_limit(redis, bucket: str, limit: int, window: int) -> bool:
    """True, если лимит превышен. Счётчик в Redis на окно window секунд."""
    key = f"auth:rl:{bucket}"
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, window)
    return count > limit

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    bot_token: str
    tmdb_token: str
    database_url: str
    redis_url: str
    proxy_url: str | None
    log_level: str
    ollama_url: str | None
    ollama_model: str
    ollama_timeout: float
    vision_url: str | None
    admin_ids: frozenset[int]


def _required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Не задана переменная окружения {name}")
    return value


def load_config() -> Config:
    return Config(
        bot_token=_required("BOT_TOKEN"),
        tmdb_token=_required("TMDB_TOKEN"),
        database_url=_required("DATABASE_URL"),
        redis_url=os.getenv("REDIS_URL", "redis://redis:6379/0"),
        proxy_url=os.getenv("PROXY_URL") or None,
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        ollama_url=os.getenv("OLLAMA_URL") or None,
        ollama_model=os.getenv("OLLAMA_MODEL", "qwen3:8b"),
        ollama_timeout=float(os.getenv("OLLAMA_TIMEOUT", "45")),
        vision_url=os.getenv("VISION_URL") or None,
        admin_ids=frozenset(int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()),
    )

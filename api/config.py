import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ApiConfig:
    database_url: str
    redis_url: str
    jwt_secret: str
    public_url: str                 # как API видно снаружи: из него строятся redirect_uri для Яндекса и VK
    bot_username: str | None        # без @; нет — вход через Telegram выключен
    yandex_client_id: str | None
    yandex_client_secret: str | None
    vk_client_id: str | None
    cors_origins: list[str]
    log_level: str


def _required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Не задана переменная окружения {name}")
    return value


def load_api_config() -> ApiConfig:
    return ApiConfig(
        database_url=_required("DATABASE_URL"),
        redis_url=os.getenv("REDIS_URL", "redis://redis:6379/0"),
        jwt_secret=_required("API_JWT_SECRET"),
        public_url=_required("API_PUBLIC_URL").rstrip("/"),
        bot_username=(os.getenv("BOT_USERNAME") or "").lstrip("@") or None,
        yandex_client_id=os.getenv("YANDEX_CLIENT_ID") or None,
        yandex_client_secret=os.getenv("YANDEX_CLIENT_SECRET") or None,
        vk_client_id=os.getenv("VK_CLIENT_ID") or None,
        # https://localhost — WebView Capacitor на Android, capacitor://localhost — на iOS,
        # http://localhost:5173 — dev-сервер Vite.
        cors_origins=[o.strip() for o in os.getenv(
            "API_CORS_ORIGINS", "https://localhost,capacitor://localhost,http://localhost:5173").split(",")
            if o.strip()],
        log_level=os.getenv("LOG_LEVEL", "INFO"),
    )

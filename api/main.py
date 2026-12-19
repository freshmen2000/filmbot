"""FastAPI-приложение. Документация OpenAPI: /docs (только если API_DOCS=1)."""
import logging
import os
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from bot.auth.flows import FlowStore, hit_rate_limit
from bot.auth.service import AuthError, AuthService
from bot.auth.tokens import TokenSigner

from .pages import result_page

log = logging.getLogger("kinokot.api")

# Схема Bearer в OpenAPI: в Swagger появляется кнопка Authorize, и заголовок реально отправляется.
bearer_scheme = HTTPBearer(auto_error=False)
Creds = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)]


# --- модели запросов ------------------------------------------------------------

class GuestIn(BaseModel):
    device: str | None = Field(default=None, max_length=60)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)


class FlowIn(BaseModel):
    provider: Literal["telegram", "yandex", "vk"]
    link: bool = False          # True — привязать к текущему аккаунту (нужен Authorization)
    device: str | None = Field(default=None, max_length=60)


# --- сборка зависимостей ------------------------------------------------------------

async def _build_service():
    """Реальные зависимости: PostgreSQL, Redis, httpx. В тестах create_app получает готовый сервис."""
    import httpx
    from redis.asyncio import Redis

    from bot.auth.providers import VKProvider, YandexProvider
    from bot.auth.repo import AccountRepo
    from bot.db import DB

    from .config import load_api_config

    cfg = load_api_config()
    logging.basicConfig(level=cfg.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    db = await DB.connect(cfg.database_url)
    redis = Redis.from_url(cfg.redis_url, decode_responses=True)
    http = httpx.AsyncClient(timeout=10, trust_env=False)  # Яндекс и VK — напрямую, без прокси
    providers = {}
    if cfg.yandex_client_id and cfg.yandex_client_secret:
        providers["yandex"] = YandexProvider(cfg.yandex_client_id, cfg.yandex_client_secret, http)
    if cfg.vk_client_id:
        providers["vk"] = VKProvider(cfg.vk_client_id, http)
    service = AuthService(AccountRepo(db.pool), FlowStore(redis), TokenSigner(cfg.jwt_secret), providers,
                          cfg.public_url, cfg.bot_username)
    log.info("API запущен: %s, вход: %s", cfg.public_url, ", ".join(["guest", *service.available_providers()]))

    async def close():
        await http.aclose()
        await redis.aclose()
        await db.close()

    return service, redis, cfg.cors_origins, close


def create_app(service: AuthService | None = None, redis=None, cors_origins: list[str] | None = None) -> FastAPI:
    state: dict = {"service": service, "redis": redis}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        close = None
        if state["service"] is None:
            state["service"], state["redis"], _origins, close = await _build_service()
        yield
        if close:
            await close()

    docs = os.getenv("API_DOCS") == "1"
    app = FastAPI(title="KinoKot API", version="3.0.0", lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url=None, openapi_url="/openapi.json" if docs else None)
    origins = cors_origins if cors_origins is not None else [
        o.strip() for o in os.getenv("API_CORS_ORIGINS", "https://localhost,capacitor://localhost,"
                                                         "http://localhost:5173").split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Authorization", "Content-Type"])

    def svc() -> AuthService:
        return state["service"]

    Svc = Annotated[AuthService, Depends(svc)]

    async def limit(request: Request, bucket: str, count: int, window: int = 3600) -> None:
        ip = request.client.host if request.client else "unknown"
        if state["redis"] is not None and await hit_rate_limit(state["redis"], f"{bucket}:{ip}", count, window):
            raise AuthError("rate_limited", 429)

    async def current_account(service: Svc, creds: Creds) -> int:
        if not creds:
            raise AuthError("unauthorized", 401)
        return service.check_access(creds.credentials).account_id

    Account = Annotated[int, Depends(current_account)]

    @app.exception_handler(AuthError)
    async def on_auth_error(_request: Request, exc: AuthError):
        return JSONResponse({"error": exc.code}, status_code=exc.status)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/v1/auth/providers")
    async def providers(service: Svc):
        return {"providers": ["guest", *service.available_providers()]}

    @app.post("/v1/auth/guest")
    async def guest(body: GuestIn, request: Request, service: Svc):
        await limit(request, "guest", 10)
        return await service.guest(body.device)

    @app.post("/v1/auth/refresh")
    async def refresh(body: RefreshIn, request: Request, service: Svc):
        await limit(request, "refresh", 120)
        return await service.refresh(body.refresh_token)

    @app.post("/v1/auth/logout", status_code=204)
    async def logout(body: RefreshIn, service: Svc):
        await service.logout(body.refresh_token)
        return Response(status_code=204)

    @app.post("/v1/auth/flows")
    async def start_flow(body: FlowIn, request: Request, service: Svc, creds: Creds):
        await limit(request, "flow", 30)
        link_to = None
        if body.link:
            if not creds:
                raise AuthError("unauthorized", 401)
            link_to = service.check_access(creds.credentials).account_id
        return await service.start_flow(body.provider, link_to, body.device)

    @app.get("/v1/auth/flows/{flow_id}")
    async def poll_flow(flow_id: str, service: Svc):
        return await service.poll(flow_id)

    @app.get("/v1/auth/callback/{provider}", response_class=HTMLResponse)
    async def oauth_callback(provider: str, request: Request, service: Svc):
        ok = await service.oauth_callback(provider, dict(request.query_params))
        return HTMLResponse(result_page(ok), status_code=200 if ok else 400)

    @app.get("/v1/me")
    async def me(account_id: Account, service: Svc):
        return await service.me(account_id)

    @app.delete("/v1/me", status_code=204)
    async def delete_me(account_id: Account, service: Svc):
        await service.delete_account(account_id)
        return Response(status_code=204)

    return app


app = create_app()

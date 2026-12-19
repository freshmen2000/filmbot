"""FastAPI-приложение. Документация OpenAPI: /docs (только если API_DOCS=1)."""
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from bot.auth.flows import FlowStore, hit_rate_limit
from bot.auth.service import AuthError, AuthService
from bot.auth.tokens import TokenSigner
from bot.lang import LANG, SUPPORTED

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
    from bot.config import load_config
    from bot.db import DB
    from bot.llm import LLM
    from bot.nlq import QueryParser
    from bot.tmdb import TMDB
    from bot.vision import Vision

    from .config import load_api_config
    from .content import ContentDeps

    cfg = load_api_config()
    bot_cfg = load_config()  # TMDB, прокси, Ollama, vision — те же настройки, что у бота
    logging.basicConfig(level=cfg.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    db = await DB.connect(cfg.database_url)
    redis = Redis.from_url(cfg.redis_url, decode_responses=True)
    http = httpx.AsyncClient(timeout=10, trust_env=False)  # Яндекс и VK — напрямую, без прокси
    proxied_http = httpx.AsyncClient(proxy=bot_cfg.proxy_url, timeout=20)  # картинки TMDB, Википедия
    tmdb = TMDB(bot_cfg.tmdb_token, bot_cfg.proxy_url, redis)
    llm = LLM(bot_cfg.ollama_url, bot_cfg.ollama_model, bot_cfg.ollama_timeout) if bot_cfg.ollama_url else None
    vision = Vision(bot_cfg.vision_url) if bot_cfg.vision_url else None
    providers = {}
    if cfg.yandex_client_id and cfg.yandex_client_secret:
        providers["yandex"] = YandexProvider(cfg.yandex_client_id, cfg.yandex_client_secret, http)
    if cfg.vk_client_id:
        providers["vk"] = VKProvider(cfg.vk_client_id, http)
    repo = AccountRepo(db.pool)
    service = AuthService(repo, FlowStore(redis), TokenSigner(cfg.jwt_secret), providers,
                          cfg.public_url, cfg.bot_username)
    content = ContentDeps(db=db, tmdb=tmdb, redis=redis, nlq=QueryParser(llm, redis), vision=vision,
                          http=proxied_http, repo=repo, llm=llm,
                          cache_dir=Path(os.getenv("API_IMG_CACHE", "/tmp/kinokot-img")))
    log.info("API запущен: %s, вход: %s, кадры: %s, LLM: %s", cfg.public_url,
             ", ".join(["guest", *service.available_providers()]), "да" if vision else "нет", "да" if llm else "нет")

    async def close():
        await http.aclose()
        await proxied_http.aclose()
        await tmdb.close()
        if vision:
            await vision.close()
        if llm:
            await llm.close()
        await redis.aclose()
        await db.close()

    return service, redis, content, close


def create_app(service: AuthService | None = None, redis=None, cors_origins: list[str] | None = None,
               content=None) -> FastAPI:
    """Без аргументов — боевой режим (зависимости собираются при старте). В тестах — готовые объекты."""
    state: dict = {"service": service, "redis": redis, "content": content}
    build = service is None

    @asynccontextmanager
    async def lifespan(app_: FastAPI):
        close = None
        if build:
            state["service"], state["redis"], state["content"], close = await _build_service()
        if state["content"] is not None:
            from .content import build_router
            app_.include_router(build_router(state["content"], current_account, optional_account))
        yield
        if close:
            await close()

    docs = os.getenv("API_DOCS") == "1"
    app = FastAPI(title="KinoKot API", version="3.6.0", lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url=None, openapi_url="/openapi.json" if docs else None)
    origins = cors_origins if cors_origins is not None else [
        o.strip() for o in os.getenv("API_CORS_ORIGINS", "https://localhost,capacitor://localhost,"
                                                         "http://localhost:5173").split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "PUT", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-Lang"])

    @app.middleware("http")
    async def language(request: Request, call_next):
        """X-Lang: en — ответы и данные TMDB на английском (по умолчанию русский)."""
        value = (request.headers.get("x-lang") or "ru").lower()[:2]
        LANG.set(value if value in SUPPORTED else "ru")
        return await call_next(request)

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

    async def optional_account(service: Svc, creds: Creds) -> int | None:
        if not creds:
            return None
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

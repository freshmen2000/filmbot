"""Логика входа: гость, потоки Telegram / Яндекс ID / VK ID, привязка аккаунтов, refresh с ротацией."""
import logging
import time
import uuid
from typing import Protocol

from .flows import CONFIRMED, DENIED, ERROR, FLOW_TTL, PENDING, Flow, FlowStore, Identity
from .repo import IdentityTaken
from .tokens import ACCESS_TTL, REFRESH_TTL, TokenError, TokenSigner, hash_token, new_refresh_token, pkce_pair

log = logging.getLogger(__name__)


class AuthError(Exception):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


class ProviderError(Exception):
    """Провайдер (Яндекс, VK) вернул ошибку или неожиданный ответ."""


class OAuthProvider(Protocol):
    name: str

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str: ...

    async def exchange(self, code: str, code_verifier: str, redirect_uri: str, params: dict) -> Identity: ...


class AuthService:
    def __init__(self, repo, flows: FlowStore, signer: TokenSigner, providers: dict[str, OAuthProvider],
                 public_url: str, bot_username: str | None):
        self.repo, self.flows, self.signer = repo, flows, signer
        self.providers = providers
        self.public_url = public_url.rstrip("/")
        self.bot_username = bot_username

    def available_providers(self) -> list[str]:
        return (["telegram"] if self.bot_username else []) + sorted(self.providers)

    def redirect_uri(self, provider: str) -> str:
        return f"{self.public_url}/v1/auth/callback/{provider}"

    # --- токены ------------------------------------------------------------

    async def _issue(self, account_id: int, device: str | None = None, family: str | None = None) -> dict:
        family = family or str(uuid.uuid4())
        refresh = new_refresh_token()
        await self.repo.create_session(account_id, family, hash_token(refresh), device, REFRESH_TTL)
        return {
            "access_token": self.signer.issue_access(account_id, family),
            "refresh_token": refresh,
            "token_type": "Bearer",
            "expires_in": ACCESS_TTL,
            "account_id": account_id,
        }

    def check_access(self, token: str):
        try:
            return self.signer.verify_access(token)
        except TokenError as exc:
            raise AuthError("invalid_token", 401) from exc

    async def guest(self, device: str | None) -> dict:
        account_id = await self.repo.create_account()
        return await self._issue(account_id, device)

    async def refresh(self, refresh_token: str) -> dict:
        session = await self.repo.session_by_hash(hash_token(refresh_token))
        if not session:
            raise AuthError("invalid_refresh", 401)
        if session["revoked_at"] is not None or not await self.repo.revoke_session(session["id"]):
            # Старый refresh пришёл повторно: его могли украсть. Закрываем всю цепочку сессий.
            await self.repo.revoke_family(session["family"])
            log.warning("Повторное использование refresh-токена, аккаунт %s", session["account_id"])
            raise AuthError("refresh_reused", 401)
        if session["expires_at"].timestamp() < time.time():
            raise AuthError("refresh_expired", 401)
        await self.repo.touch(session["account_id"])
        return await self._issue(session["account_id"], session["device"], session["family"])

    async def logout(self, refresh_token: str) -> None:
        session = await self.repo.session_by_hash(hash_token(refresh_token))
        if session:
            await self.repo.revoke_family(session["family"])

    # --- аккаунт -----------------------------------------------------------

    async def me(self, account_id: int) -> dict:
        account = await self.repo.get_account(account_id)
        if not account:
            raise AuthError("account_gone", 401)
        account["guest"] = not account["providers"]
        return account

    async def delete_account(self, account_id: int) -> None:
        await self.repo.delete_account(account_id)

    # --- потоки входа ----------------------------------------------------------

    async def start_flow(self, provider: str, link_account_id: int | None = None, device: str | None = None) -> dict:
        if provider not in self.available_providers():
            raise AuthError("provider_unavailable")
        if link_account_id is not None and not await self.repo.get_account(link_account_id):
            raise AuthError("account_gone", 401)
        if provider == "telegram":
            flow = await self.flows.create(provider, link_account_id, extra={"device": device})
            url = f"https://t.me/{self.bot_username}?start=login_{flow.key}"
        else:
            verifier, challenge = pkce_pair()
            flow = await self.flows.create(provider, link_account_id, pkce_verifier=verifier,
                                           extra={"device": device})
            url = self.providers[provider].authorize_url(flow.key, challenge, self.redirect_uri(provider))
        return {"flow_id": flow.id, "open_url": url, "confirm_code": flow.confirm_code, "expires_in": FLOW_TTL}

    async def oauth_callback(self, provider: str, params: dict) -> bool:
        """Обработка возврата с Яндекса / VK. True — вход подтверждён."""
        if provider not in self.providers:
            return False
        flow = await self.flows.by_key(provider, params.get("state") or "")
        if not flow or flow.status != PENDING:
            return False
        if params.get("error"):
            await self.flows.fail(flow, DENIED, params.get("error"))
            return False
        if not params.get("code"):
            await self.flows.fail(flow, ERROR, "no_code")
            return False
        try:
            identity = await self.providers[provider].exchange(
                params["code"], flow.pkce_verifier or "", self.redirect_uri(provider), params)
        except ProviderError as exc:
            log.warning("%s: ошибка обмена кода: %s", provider, exc)
            await self.flows.fail(flow, ERROR, "provider_error")
            return False
        return await self.flows.confirm(flow, identity)

    async def poll(self, flow_id: str) -> dict:
        flow = await self.flows.get(flow_id)
        if not flow:
            return {"status": "expired"}
        if flow.status == PENDING:
            return {"status": "pending"}
        await self.flows.delete(flow)  # результат выдаём один раз
        if flow.status != CONFIRMED:
            return {"status": flow.status, "error": flow.error}
        try:
            tokens, switched = await self._complete(flow)
        except AuthError as exc:
            return {"status": "error", "error": exc.code}
        return {"status": "done", "tokens": tokens, "switched_account": switched}

    async def _complete(self, flow: Flow) -> tuple[dict, bool]:
        """Вход или привязка по подтверждённой личности. Возвращает (токены, перешли ли на другой аккаунт)."""
        ident: Identity = flow.identity  # type: ignore[assignment]
        device = flow.extra.get("device")
        owner = await self.repo.find_identity(ident.provider, ident.subject)
        target = flow.link_account_id

        if target is None:  # обычный вход
            if owner is None:
                owner = await self.repo.create_account(ident.name, ident.avatar_url)
                await self.repo.add_identity(owner, ident.provider, ident.subject)
            else:
                await self.repo.update_profile(owner, ident.name, ident.avatar_url)
            return await self._issue(owner, device), False

        # Привязка к аккаунту, в котором пользователь уже вошёл
        account = await self.repo.get_account(target)
        if not account:
            raise AuthError("account_gone", 401)
        if owner == target:
            return await self._issue(target, device), False
        if owner is not None:
            if not account["providers"]:
                # Гость входит в существующий аккаунт: переключаемся на него и переносим библиотеку гостя.
                owner_acc = await self.repo.get_account(owner)
                await self.repo.move_library(-target, (owner_acc or {}).get("telegram_id") or -owner)
                return await self._issue(owner, device), True
            raise AuthError("identity_taken", 409)
        if ident.provider in account["providers"]:
            raise AuthError("provider_already_linked", 409)
        try:
            await self.repo.add_identity(target, ident.provider, ident.subject)
        except IdentityTaken as exc:
            raise AuthError("identity_taken", 409) from exc
        await self.repo.update_profile(target, ident.name, ident.avatar_url)
        if ident.provider == "telegram" and account["telegram_id"] is None:
            # Привязали Telegram: библиотека приложения переезжает в общую с ботом.
            await self.repo.move_library(-target, int(ident.subject))
        return await self._issue(target, device), False

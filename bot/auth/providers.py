"""OAuth 2.0 + PKCE для Яндекс ID и VK ID. Обмен кода на токен идёт на сервере: секреты не попадают в приложение.

Документация:
  Яндекс ID — https://yandex.ru/dev/id/doc/ru/ (authorize, token, login.yandex.ru/info)
  VK ID     — https://id.vk.com/about/business/go/docs (OAuth 2.1: authorize, oauth2/auth, oauth2/user_info)
Оба провайдера — российские, ходим к ним напрямую, без прокси.
"""
from urllib.parse import urlencode

import httpx

from .flows import Identity
from .service import ProviderError


async def _json(resp: httpx.Response) -> dict:
    try:
        data = resp.json()
    except ValueError as exc:
        raise ProviderError(f"HTTP {resp.status_code}: не JSON") from exc
    if resp.status_code >= 400 or "error" in data:
        raise ProviderError(f"HTTP {resp.status_code}: {data.get('error')} {data.get('error_description', '')}")
    return data


class YandexProvider:
    name = "yandex"
    AUTHORIZE = "https://oauth.yandex.ru/authorize"
    TOKEN = "https://oauth.yandex.ru/token"
    INFO = "https://login.yandex.ru/info"

    def __init__(self, client_id: str, client_secret: str, http: httpx.AsyncClient):
        self.client_id, self.client_secret, self.http = client_id, client_secret, http

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        return self.AUTHORIZE + "?" + urlencode({
            "response_type": "code", "client_id": self.client_id, "redirect_uri": redirect_uri,
            "state": state, "code_challenge": code_challenge, "code_challenge_method": "S256",
        })

    async def exchange(self, code: str, code_verifier: str, redirect_uri: str, params: dict) -> Identity:
        token = await _json(await self.http.post(self.TOKEN, data={
            "grant_type": "authorization_code", "code": code, "code_verifier": code_verifier,
            "client_id": self.client_id, "client_secret": self.client_secret,
        }))
        info = await _json(await self.http.get(
            self.INFO, params={"format": "json"}, headers={"Authorization": f"OAuth {token['access_token']}"}))
        # Токен должен быть выдан именно нашему приложению.
        if str(info.get("client_id")) != self.client_id or not info.get("id"):
            raise ProviderError("токен выдан другому приложению")
        avatar = None
        if info.get("default_avatar_id") and not info.get("is_avatar_empty"):
            avatar = f"https://avatars.yandex.net/get-yapic/{info['default_avatar_id']}/islands-200"
        return Identity("yandex", str(info["id"]), info.get("display_name") or info.get("login"), avatar)


class VKProvider:
    name = "vk"
    AUTHORIZE = "https://id.vk.com/authorize"
    TOKEN = "https://id.vk.com/oauth2/auth"
    INFO = "https://id.vk.com/oauth2/user_info"

    def __init__(self, client_id: str, http: httpx.AsyncClient):
        self.client_id, self.http = client_id, http

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        return self.AUTHORIZE + "?" + urlencode({
            "response_type": "code", "client_id": self.client_id, "redirect_uri": redirect_uri,
            "state": state, "code_challenge": code_challenge, "code_challenge_method": "S256",
            "scope": "vkid.personal_info",
        })

    async def exchange(self, code: str, code_verifier: str, redirect_uri: str, params: dict) -> Identity:
        device_id = params.get("device_id")
        if not device_id:
            raise ProviderError("VK не прислал device_id")
        token = await _json(await self.http.post(self.TOKEN, data={
            "grant_type": "authorization_code", "code": code, "code_verifier": code_verifier,
            "client_id": self.client_id, "device_id": device_id, "redirect_uri": redirect_uri,
            "state": params.get("state", ""),
        }))
        info = await _json(await self.http.post(self.INFO, data={
            "client_id": self.client_id, "access_token": token["access_token"],
        }))
        user = info.get("user") or {}
        user_id = user.get("user_id") or token.get("user_id")
        if not user_id:
            raise ProviderError("VK не вернул user_id")
        name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or None
        return Identity("vk", str(user_id), name, user.get("avatar"))

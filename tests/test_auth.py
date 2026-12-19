"""Тесты авторизации на фейках (без PostgreSQL, Redis и сети): python -m pytest tests -q"""
import asyncio
import base64
import hashlib
import time
from datetime import datetime, timedelta, timezone

import pytest

from bot.auth.flows import FlowStore, Identity, hit_rate_limit
from bot.auth.repo import IdentityTaken
from bot.auth.service import AuthError, AuthService, ProviderError
from bot.auth.tokens import TokenError, TokenSigner, pkce_pair

SECRET = "x" * 40


def run(coro):
    return asyncio.run(coro)


class FakeRedis:
    def __init__(self):
        self.data: dict[str, str] = {}
        self.exp: dict[str, float] = {}

    def _alive(self, key):
        if key in self.exp and self.exp[key] < time.time():
            self.data.pop(key, None)
            self.exp.pop(key, None)
        return key in self.data

    async def set(self, key, value, ex=None):
        self.data[key] = value
        if ex:
            self.exp[key] = time.time() + ex

    async def get(self, key):
        return self.data.get(key) if self._alive(key) else None

    async def delete(self, *keys):
        for k in keys:
            self.data.pop(k, None)
            self.exp.pop(k, None)

    async def incr(self, key):
        value = int(self.data.get(key, 0)) + 1
        self.data[key] = str(value)
        return value

    async def expire(self, key, seconds):
        self.exp[key] = time.time() + seconds


class FakeRepo:
    def __init__(self):
        self.accounts: dict[int, dict] = {}
        self.identities: dict[tuple[str, str], int] = {}
        self.sessions: list[dict] = []
        self.moves: list[tuple[int, int]] = []

    async def create_account(self, name=None, avatar_url=None):
        aid = len(self.accounts) + 1
        self.accounts[aid] = {"id": aid, "display_name": name, "avatar_url": avatar_url, "created_at": None}
        return aid

    async def get_account(self, aid):
        if aid not in self.accounts:
            return None
        provs = sorted(p for (p, _s), a in self.identities.items() if a == aid)
        tg = next((int(s) for (p, s), a in self.identities.items() if a == aid and p == "telegram"), None)
        return {**self.accounts[aid], "providers": provs, "telegram_id": tg}

    async def update_profile(self, aid, name, avatar):
        acc = self.accounts[aid]
        acc["display_name"] = name or acc["display_name"]
        acc["avatar_url"] = avatar or acc["avatar_url"]

    async def touch(self, aid):
        pass

    async def delete_account(self, aid):
        self.accounts.pop(aid, None)
        self.identities = {k: v for k, v in self.identities.items() if v != aid}
        self.sessions = [s for s in self.sessions if s["account_id"] != aid]

    async def find_identity(self, provider, subject):
        return self.identities.get((provider, subject))

    async def add_identity(self, aid, provider, subject):
        owner = self.identities.setdefault((provider, subject), aid)
        if owner != aid:
            raise IdentityTaken(provider)

    async def move_library(self, from_uid, to_uid):
        self.moves.append((from_uid, to_uid))

    async def ensure_library_user(self, uid, name):
        pass

    async def has_provider(self, aid, provider):
        return any(a == aid and p == provider for (p, _s), a in self.identities.items())

    async def create_session(self, aid, family, refresh_hash, device, ttl):
        self.sessions.append({"id": len(self.sessions) + 1, "account_id": aid, "family": family,
                              "hash": refresh_hash, "device": device, "revoked_at": None,
                              "expires_at": datetime.now(timezone.utc) + timedelta(seconds=ttl)})

    async def session_by_hash(self, refresh_hash):
        return next((dict(s) for s in self.sessions if s["hash"] == refresh_hash), None)

    async def revoke_session(self, sid):
        for s in self.sessions:
            if s["id"] == sid and s["revoked_at"] is None:
                s["revoked_at"] = datetime.now(timezone.utc)
                return True
        return False

    async def revoke_family(self, family):
        for s in self.sessions:
            if s["family"] == family and s["revoked_at"] is None:
                s["revoked_at"] = datetime.now(timezone.utc)


class FakeProvider:
    name = "yandex"

    def __init__(self):
        self.fail = False
        self.seen = None

    def authorize_url(self, state, code_challenge, redirect_uri):
        return f"https://oauth.example/authorize?state={state}&cc={code_challenge}&r={redirect_uri}"

    async def exchange(self, code, code_verifier, redirect_uri, params):
        self.seen = (code, code_verifier, redirect_uri)
        if self.fail:
            raise ProviderError("boom")
        return Identity("yandex", f"ya-{code}", "Ваган", "https://avatar")


@pytest.fixture
def env():
    redis, repo, prov = FakeRedis(), FakeRepo(), FakeProvider()
    svc = AuthService(repo, FlowStore(redis), TokenSigner(SECRET), {"yandex": prov},
                      "http://api.local/", "KinoKot4u_bot")
    return svc, repo, redis, prov


async def tg_confirm(redis, open_url, tg_id="543028613"):
    nonce = open_url.split("start=login_")[1]
    store = FlowStore(redis)
    flow = await store.by_key("telegram", nonce)
    assert flow is not None
    return await store.confirm(flow, Identity("telegram", tg_id, "Ваган"))


# --- токены ------------------------------------------------------------------------

def test_access_token_roundtrip_and_tamper():
    s = TokenSigner(SECRET)
    tok = s.issue_access(7, "fam")
    claims = s.verify_access(tok)
    assert (claims.account_id, claims.session_family) == (7, "fam")
    with pytest.raises(TokenError):
        TokenSigner("y" * 40).verify_access(tok)
    with pytest.raises(TokenError):
        s.verify_access(s.issue_access(7, "fam", now=time.time() - 3600))


def test_short_secret_rejected():
    with pytest.raises(ValueError):
        TokenSigner("short")


def test_pkce_s256():
    verifier, challenge = pkce_pair()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert challenge == expected and 43 <= len(verifier) <= 128


# --- гость и refresh -----------------------------------------------------------------

def test_guest_and_refresh_rotation(env):
    svc, *_ = env

    async def scenario():
        t1 = await svc.guest("Pixel 7")
        me = await svc.me(svc.check_access(t1["access_token"]).account_id)
        assert me["guest"] is True
        t2 = await svc.refresh(t1["refresh_token"])
        assert t2["refresh_token"] != t1["refresh_token"] and t2["account_id"] == t1["account_id"]
        # Повтор старого refresh — признак кражи: отзывается вся цепочка, включая новый токен.
        with pytest.raises(AuthError) as e:
            await svc.refresh(t1["refresh_token"])
        assert e.value.code == "refresh_reused"
        with pytest.raises(AuthError):
            await svc.refresh(t2["refresh_token"])
    run(scenario())


def test_logout_revokes(env):
    svc, *_ = env

    async def scenario():
        t = await svc.guest(None)
        await svc.logout(t["refresh_token"])
        with pytest.raises(AuthError):
            await svc.refresh(t["refresh_token"])
    run(scenario())


def test_bad_access_token(env):
    svc, *_ = env
    with pytest.raises(AuthError) as e:
        svc.check_access("garbage")
    assert e.value.status == 401


# --- Telegram -----------------------------------------------------------------------

def test_telegram_login_flow(env):
    svc, repo, redis, _ = env

    async def scenario():
        f = await svc.start_flow("telegram", device="Pixel 7")
        assert f["open_url"].startswith("https://t.me/KinoKot4u_bot?start=login_")
        assert len(f["confirm_code"]) == 4 and f["flow_id"] not in f["open_url"]
        assert (await svc.poll(f["flow_id"]))["status"] == "pending"
        assert await tg_confirm(redis, f["open_url"])
        res = await svc.poll(f["flow_id"])
        assert res["status"] == "done"
        aid = res["tokens"]["account_id"]
        me = await svc.me(aid)
        assert me["telegram_id"] == 543028613 and me["guest"] is False
        # Результат выдаётся один раз
        assert (await svc.poll(f["flow_id"]))["status"] == "expired"
        # Повторный вход тем же Telegram — тот же аккаунт
        f2 = await svc.start_flow("telegram")
        await tg_confirm(redis, f2["open_url"])
        assert (await svc.poll(f2["flow_id"]))["tokens"]["account_id"] == aid
    run(scenario())


def test_telegram_link_is_single_use(env):
    svc, _, redis, _ = env

    async def scenario():
        f = await svc.start_flow("telegram")
        assert await tg_confirm(redis, f["open_url"])
        nonce = f["open_url"].split("login_")[1]
        assert await FlowStore(redis).by_key("telegram", nonce) is None
    run(scenario())


def test_telegram_denied(env):
    svc, _, redis, _ = env

    async def scenario():
        f = await svc.start_flow("telegram")
        store = FlowStore(redis)
        flow = await store.by_key("telegram", f["open_url"].split("login_")[1])
        await store.fail(flow, "denied", "user_denied")
        res = await svc.poll(f["flow_id"])
        assert res["status"] == "denied" and "tokens" not in res
    run(scenario())


# --- привязка ------------------------------------------------------------------------

def test_guest_links_telegram_then_other_guest_switches(env):
    svc, repo, redis, _ = env

    async def scenario():
        a = await svc.guest(None)
        aid = a["account_id"]
        f = await svc.start_flow("telegram", link_account_id=aid)
        await tg_confirm(redis, f["open_url"])
        res = await svc.poll(f["flow_id"])
        assert res["tokens"]["account_id"] == aid and res["switched_account"] is False
        assert (await svc.me(aid))["providers"] == ["telegram"]
        # Другой гость (новый телефон) входит тем же Telegram — переключаемся на аккаунт A
        b = await svc.guest(None)
        f = await svc.start_flow("telegram", link_account_id=b["account_id"])
        await tg_confirm(redis, f["open_url"])
        res = await svc.poll(f["flow_id"])
        assert res["tokens"]["account_id"] == aid and res["switched_account"] is True
        # Библиотека: гость A → Telegram (общая с ботом), гость B → в аккаунт A, то есть тоже в Telegram id
        assert repo.moves == [(-aid, 543028613), (-b["account_id"], 543028613)]
    run(scenario())


def test_link_conflict(env):
    svc, _, redis, prov = env

    async def scenario():
        # A вошёл через Telegram, B — через Яндекс. B пытается привязать Telegram аккаунта A.
        fa = await svc.start_flow("telegram")
        await tg_confirm(redis, fa["open_url"])
        await svc.poll(fa["flow_id"])
        fb = await svc.start_flow("yandex")
        state = fb["open_url"].split("state=")[1].split("&")[0]
        assert await svc.oauth_callback("yandex", {"state": state, "code": "1"})
        b = (await svc.poll(fb["flow_id"]))["tokens"]["account_id"]
        f = await svc.start_flow("telegram", link_account_id=b)
        await tg_confirm(redis, f["open_url"])
        res = await svc.poll(f["flow_id"])
        assert res == {"status": "error", "error": "identity_taken"}
    run(scenario())


# --- Яндекс / VK (OAuth) ------------------------------------------------------------------

def test_oauth_success_uses_pkce_and_redirect(env):
    svc, _, _, prov = env

    async def scenario():
        f = await svc.start_flow("yandex", device="web")
        state = f["open_url"].split("state=")[1].split("&")[0]
        cc = f["open_url"].split("cc=")[1].split("&")[0]
        assert f["confirm_code"] is None
        assert await svc.oauth_callback("yandex", {"state": state, "code": "abc"})
        code, verifier, redirect = prov.seen
        assert code == "abc" and redirect == "http://api.local/v1/auth/callback/yandex"
        expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        assert cc == expected
        res = await svc.poll(f["flow_id"])
        me = await svc.me(res["tokens"]["account_id"])
        assert me["providers"] == ["yandex"] and me["display_name"] == "Ваган"
        # state одноразовый
        assert not await svc.oauth_callback("yandex", {"state": state, "code": "abc"})
    run(scenario())


def test_oauth_wrong_state_error_and_cancel(env):
    svc, _, _, prov = env

    async def scenario():
        assert not await svc.oauth_callback("yandex", {"state": "nope", "code": "x"})
        assert not await svc.oauth_callback("vk", {"state": "nope", "code": "x"})  # не настроен
        f = await svc.start_flow("yandex")
        state = f["open_url"].split("state=")[1].split("&")[0]
        assert not await svc.oauth_callback("yandex", {"state": state, "error": "access_denied"})
        assert (await svc.poll(f["flow_id"]))["status"] == "denied"
        prov.fail = True
        f = await svc.start_flow("yandex")
        state = f["open_url"].split("state=")[1].split("&")[0]
        assert not await svc.oauth_callback("yandex", {"state": state, "code": "x"})
        assert (await svc.poll(f["flow_id"]))["status"] == "error"
    run(scenario())


def test_unconfigured_provider(env):
    svc, *_ = env
    assert svc.available_providers() == ["telegram", "yandex"]
    with pytest.raises(AuthError):
        run(svc.start_flow("vk"))


# --- удаление и лимиты ------------------------------------------------------------------

def test_delete_account(env):
    svc, *_ = env

    async def scenario():
        t = await svc.guest(None)
        await svc.delete_account(t["account_id"])
        with pytest.raises(AuthError) as e:
            await svc.me(t["account_id"])
        assert e.value.code == "account_gone"
        with pytest.raises(AuthError):
            await svc.refresh(t["refresh_token"])
    run(scenario())


def test_rate_limit():
    redis = FakeRedis()

    async def scenario():
        results = [await hit_rate_limit(redis, "guest:1.2.3.4", 3, 60) for _ in range(5)]
        assert results == [False, False, False, True, True]
    run(scenario())

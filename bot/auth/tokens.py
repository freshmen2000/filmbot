"""Токены: короткий access (JWT, 15 минут) и длинный refresh (случайная строка, в БД — только хэш)."""
import base64
import hashlib
import secrets
import time
from dataclasses import dataclass

import jwt

ACCESS_TTL = 15 * 60
REFRESH_TTL = 30 * 24 * 3600
ISSUER = "kinokot"
AUDIENCE = "kinokot-app"


class TokenError(Exception):
    """Токен недействителен, просрочен или подделан."""


@dataclass(frozen=True)
class AccessClaims:
    account_id: int
    session_family: str


class TokenSigner:
    def __init__(self, secret: str):
        if len(secret) < 32:
            raise ValueError("API_JWT_SECRET должен быть не короче 32 символов")
        self._secret = secret

    def issue_access(self, account_id: int, session_family: str, now: float | None = None) -> str:
        now = int(now if now is not None else time.time())
        payload = {
            "iss": ISSUER, "aud": AUDIENCE, "sub": str(account_id), "sid": session_family,
            "iat": now, "exp": now + ACCESS_TTL,
        }
        return jwt.encode(payload, self._secret, algorithm="HS256")

    def verify_access(self, token: str) -> AccessClaims:
        try:
            data = jwt.decode(token, self._secret, algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER,
                              options={"require": ["exp", "iat", "sub", "sid"]})
            return AccessClaims(int(data["sub"]), str(data["sid"]))
        except (jwt.PyJWTError, ValueError, KeyError) as exc:
            raise TokenError(str(exc)) from exc


def new_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def pkce_pair() -> tuple[str, str]:
    """(code_verifier, code_challenge S256) для OAuth 2.0 PKCE."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge

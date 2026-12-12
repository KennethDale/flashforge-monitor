"""OpenID Connect login (authorization code + PKCE) against Pocket ID or any compliant provider.

The user's identity and groups come from the provider's userinfo endpoint, fetched over TLS with the
access token we just obtained, so no ID token signature handling is needed.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, Request

from .config import Config

SESSION_SECONDS = 7 * 24 * 3600  # group membership is re-checked at least weekly
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "ffm"


class AuthError(Exception):
    pass


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def groups_of(claims: dict[str, Any]) -> list[str]:
    raw = claims.get("groups") or []
    if isinstance(raw, str):
        return [raw]
    return [g for g in raw if isinstance(g, str)]


class OIDC:
    def __init__(self, config: Config, client: httpx.AsyncClient | None = None) -> None:
        self.config = config
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0))
        self._meta: dict[str, Any] | None = None

    async def aclose(self) -> None:
        await self._client.aclose()

    @property
    def redirect_uri(self) -> str:
        return f"{self.config.public_url}/auth/callback"

    async def metadata(self) -> dict[str, Any]:
        if self._meta is None:
            try:
                response = await self._client.get(f"{self.config.oidc_issuer}/.well-known/openid-configuration")
                response.raise_for_status()
                meta = response.json()
            except (httpx.HTTPError, ValueError) as error:
                raise AuthError("Could not reach the login provider.") from error
            for key in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint"):
                if key not in meta:
                    raise AuthError("The login provider's configuration is incomplete.")
            self._meta = meta
        assert self._meta is not None
        return self._meta

    async def begin(self, session: dict[str, Any], next_path: str) -> str:
        meta = await self.metadata()
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(24)
        session["oidc"] = {
            "state": state,
            "verifier": verifier,
            "next": next_path if next_path.startswith("/") and not next_path.startswith("//") else "/",
        }
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.config.oidc_client_id,
                "redirect_uri": self.redirect_uri,
                "scope": self.config.oidc_scopes,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"{meta['authorization_endpoint']}?{query}"

    async def finish(self, session: dict[str, Any], code: str, state: str) -> str:
        """Complete the login. Returns the path to send the user to. Raises AuthError if not allowed."""
        pending = session.pop("oidc", None)
        if not pending or not secrets.compare_digest(pending["state"], state):
            raise AuthError("The login attempt expired. Try again.")
        meta = await self.metadata()
        try:
            token = await self._client.post(
                meta["token_endpoint"],
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self.redirect_uri,
                    "client_id": self.config.oidc_client_id,
                    "client_secret": self.config.oidc_client_secret,
                    "code_verifier": pending["verifier"],
                },
            )
            token.raise_for_status()
            access = token.json()["access_token"]
            info = await self._client.get(meta["userinfo_endpoint"], headers={"Authorization": f"Bearer {access}"})
            info.raise_for_status()
            claims = info.json()
        except (httpx.HTTPError, ValueError, KeyError) as error:
            raise AuthError("The login provider rejected the sign-in.") from error
        group = self.config.oidc_group
        if group and group not in groups_of(claims):
            raise AuthError("Your account is not allowed to use this printer.")
        session.clear()
        session["user"] = {
            "sub": str(claims.get("sub", "")),
            "name": str(claims.get("name") or claims.get("preferred_username") or claims.get("email") or ""),
            "at": int(time.time()),
        }
        return pending["next"]


def current_user(request: Request) -> dict[str, Any]:
    """FastAPI dependency: the signed-in user, or 401."""
    config: Config = request.app.state.config
    if config.auth == "none":
        return {"sub": "local", "name": "Local", "at": 0}
    user = request.session.get("user")
    if not isinstance(user, dict) or time.time() - user.get("at", 0) > SESSION_SECONDS:
        raise HTTPException(401, "Sign in required")
    return dict(user)


def require_csrf(request: Request) -> None:
    """State-changing requests must carry a custom header, which cross-site pages cannot send."""
    if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise HTTPException(403, "Missing request header")

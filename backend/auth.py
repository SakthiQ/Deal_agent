"""Who is calling: checks the short-lived token Neon Auth gives a signed-in browser."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated
from urllib.parse import urlsplit

import jwt
from fastapi import Depends, Header, HTTPException

from backend.config import get_settings


@dataclass(frozen=True)
class User:
    id: str


@lru_cache(maxsize=1)
def _keys(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, timeout=10)


def current_user(authorization: Annotated[str, Header()] = "") -> User | None:
    """The signed-in user. None only when this copy of the app has no Neon Auth, so nobody signs in."""
    s = get_settings()
    if not s.auth_on:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Sign in first.")
    base = urlsplit(s.neon_auth_base_url)
    origin = f"{base.scheme}://{base.netloc}"
    try:
        key = _keys(s.neon_auth_jwks_url).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token, key, algorithms=["EdDSA"], issuer=origin, audience=origin, leeway=10,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )  # fmt: skip
    except jwt.PyJWKClientConnectionError as exc:
        raise HTTPException(503, "The sign-in service can't be reached. Try again in a minute.") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Your sign-in has expired. Sign in again.") from exc
    # Neon signs tokens for visitors who never signed in with the same key.
    if claims.get("role") != "authenticated" or claims.get("banned"):
        raise HTTPException(401, "Sign in first.")
    return User(id=claims["sub"])


SignedIn = Annotated[User | None, Depends(current_user)]

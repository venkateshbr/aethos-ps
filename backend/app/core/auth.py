"""Supabase bearer authentication. Production pins issuer, audience and algorithm."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from time import monotonic
from typing import Any

import httpx
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWK, PyJWTError

from app.core.config import settings

logger = logging.getLogger(__name__)
_bearer_scheme = HTTPBearer(auto_error=False)
_ASYMMETRIC_ALGS = {"ES256": "EC", "RS256": "RSA"}
_MFA_ROLES = frozenset({"owner", "admin", "approver"})
_AUDIENCE = "authenticated"
_JWKS_TTL = 300.0
_JWKS_REFRESH_INTERVAL = 10.0
_JWKS_TIMEOUT = 5.0
_JWKS_MAX_BYTES = 64 * 1024
_JWKS_MAX_KEYS = 32


class _KeyUnavailable(Exception):
    """No eligible key in a current, trusted JWKS snapshot."""


async def _fetch_jwks(issuer: str) -> dict[str, dict[str, Any]]:
    """Fetch only from the configured project, with hard time and size limits."""
    url = f"{issuer}/.well-known/jwks.json"
    body = bytearray()
    async with asyncio.timeout(_JWKS_TIMEOUT), httpx.AsyncClient(
        timeout=_JWKS_TIMEOUT, follow_redirects=False, trust_env=False,
    ) as client, client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
        response.raise_for_status()
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise _KeyUnavailable
        async for chunk in response.aiter_bytes():
            if len(body) + len(chunk) > _JWKS_MAX_BYTES:
                raise _KeyUnavailable
            body.extend(chunk)

    document = json.loads(body)
    keys = document.get("keys") if isinstance(document, dict) else None
    if not isinstance(keys, list) or len(keys) > _JWKS_MAX_KEYS:
        raise _KeyUnavailable
    indexed: dict[str, dict[str, Any]] = {}
    for key in keys:
        if not isinstance(key, dict):
            raise _KeyUnavailable
        kid = key.get("kid")
        if not isinstance(kid, str) or not 0 < len(kid) <= 128 or kid in indexed:
            raise _KeyUnavailable
        indexed[kid] = key
    return indexed


class _JWKSCache:
    """One issuer snapshot per API process, single-flight refresh and no stale fallback."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._issuer = ""
        self._keys: dict[str, dict[str, Any]] = {}
        self._expires_at = 0.0
        self._next_attempt = 0.0

    def _cached(self, issuer: str, kid: str, now: float) -> dict[str, Any] | None:
        if issuer == self._issuer and now < self._expires_at:
            return self._keys.get(kid)
        return None

    async def resolve(self, issuer: str, kid: str) -> dict[str, Any]:
        key = self._cached(issuer, kid, monotonic())
        if key is not None:
            return key
        async with self._lock:
            now = monotonic()
            key = self._cached(issuer, kid, now)
            if key is not None:
                return key
            if issuer != self._issuer:
                self._issuer = issuer
                self._keys = {}
                self._expires_at = self._next_attempt = 0.0
            if now < self._next_attempt:
                raise _KeyUnavailable
            self._next_attempt = now + _JWKS_REFRESH_INTERVAL
            keys = await _fetch_jwks(issuer)
            self._keys = keys
            self._expires_at = monotonic() + _JWKS_TTL
            if kid not in keys:
                raise _KeyUnavailable
            return keys[kid]


_jwks_cache = _JWKSCache()


async def _decode_token(token: str) -> dict[str, Any]:
    header = jwt.get_unverified_header(token)
    alg = header.get("alg")
    production = settings.is_production
    if alg == "HS256" and not production:
        if not settings.supabase_jwt_secret.strip():
            raise _KeyUnavailable
        return jwt.decode(token, settings.supabase_jwt_secret, algorithms=["HS256"], options={"verify_aud": False})

    if not isinstance(alg, str) or alg not in _ASYMMETRIC_ALGS or (
        production and alg != settings.supabase_jwt_algorithm
    ):
        raise jwt.InvalidAlgorithmError
    kid = header.get("kid")
    if not isinstance(kid, str) or not 0 < len(kid) <= 128:
        raise _KeyUnavailable

    issuer = settings.supabase_jwt_issuer
    jwk = await _jwks_cache.resolve(issuer, kid)
    if (
        jwk.get("kty") != _ASYMMETRIC_ALGS[alg]
        or jwk.get("alg", alg) != alg
        or jwk.get("use", "sig") != "sig"
        or (alg == "ES256" and jwk.get("crv") != "P-256")
        or ("key_ops" in jwk and jwk["key_ops"] != ["verify"])
    ):
        raise _KeyUnavailable
    signing_key = PyJWK.from_dict(jwk, algorithm=alg)
    if not production:
        return jwt.decode(token, signing_key, algorithms=[alg], options={"verify_aud": False})
    return jwt.decode(
        token,
        signing_key,
        algorithms=[settings.supabase_jwt_algorithm],
        issuer=issuer,
        audience=_AUDIENCE,
        options={"require": ["iss", "aud", "exp", "sub"], "strict_aud": True, "enforce_minimum_key_length": True},
    )


@dataclass(frozen=True)
class CurrentUser:
    """Decoded, validated JWT claims for the authenticated caller."""

    user_id: str
    email: str
    role: str
    aal: str | None = None


def enforce_privileged_mfa(current_user: CurrentUser, role: str) -> None:
    """Use the verified session AAL with the effective role at each boundary."""
    if settings.is_production and role in _MFA_ROLES and current_user.aal != "aal2":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="MFA_REQUIRED")


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": "Bearer"})


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),  # noqa: B008
) -> CurrentUser:
    """Authenticate a Supabase bearer token, without logging tokens or claims."""
    if credentials is None:
        raise _unauthorized("Missing Authorization header")
    try:
        payload = await _decode_token(credentials.credentials)
    except (PyJWTError, _KeyUnavailable, httpx.HTTPError, TimeoutError, ValueError, TypeError, OverflowError, RecursionError) as exc:
        logger.debug("JWT rejected (%s)", type(exc).__name__)
        raise _unauthorized("Invalid or expired token") from None

    user_id = payload.get("sub")
    if not isinstance(user_id, str) or not user_id.strip():
        raise _unauthorized("Token missing subject claim")
    app_metadata = payload.get("app_metadata", {})
    email = payload.get("email", "")
    if not isinstance(app_metadata, dict) or not isinstance(email, str):
        raise _unauthorized("Invalid token claims")
    role = app_metadata.get("role", payload.get("role", "authenticated"))
    if not isinstance(role, str):
        raise _unauthorized("Invalid token claims")
    aal = payload.get("aal")
    current_user = CurrentUser(user_id=user_id, email=email, role=role, aal=aal if isinstance(aal, str) else None)
    enforce_privileged_mfa(current_user, role)
    return current_user

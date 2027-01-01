"""Production startup and HTTP auth regression tests using synthetic inputs only."""

from __future__ import annotations

import os
import time
from unittest.mock import patch

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import Depends, FastAPI
from pydantic import ValidationError

from app.api.v1.endpoints import auth as auth_endpoint
from app.core import auth
from app.core.config import Settings
from app.core.db import get_service_role_client
from app.core.stripe_deps import get_stripe_service
from app.services.atlas_context import AtlasContextError, _context_signing_secret

pytestmark = pytest.mark.unit
URL = "https://pilot.example.test"
ISSUER = URL + "/auth/v1"
PROD = {
    "ENVIRONMENT": "production",
    "SUPABASE_URL": URL,
    "SUPABASE_JWT_SECRET": "synthetic-jwt-value-for-startup-test",
    "STRIPE_WEBHOOK_SECRET": "whsec_synthetic_webhook_value",
    "ATLAS_CONTEXT_SIGNING_SECRET": "synthetic-context-value-for-startup-test",
    "ATLAS_HERMES_API_SERVER_KEY": "synthetic-hermes-value-for-startup-test",
}


@pytest.mark.parametrize("name", list(PROD)[2:])
@pytest.mark.parametrize("value", [None, "", " \t ", "change-me"])
def test_production_startup_rejects_missing_secret(name: str, value: str | None) -> None:
    env = PROD.copy()
    if value is None:
        del env[name]
    else:
        env[name] = value
    with patch.dict(os.environ, env, clear=True), pytest.raises(ValidationError, match=name) as exc:
        Settings(_env_file=None)
    assert all(secret not in str(exc.value) for secret in list(PROD.values())[2:])


def test_production_basic_does_not_require_hermes_key() -> None:
    with patch.dict(os.environ, {**PROD, "ATLAS_HERMES_API_SERVER_KEY": "", "ATLAS_AI_RUNTIME": "aethos_basic"}, clear=True):
        assert Settings(_env_file=None).atlas_ai_runtime == "aethos_basic"


@pytest.mark.parametrize("overrides,field", [
    ({"SUPABASE_JWT_SECRET": "short"}, "SUPABASE_JWT_SECRET"),
    ({"ATLAS_CONTEXT_SIGNING_SECRET": PROD["SUPABASE_JWT_SECRET"]}, "ATLAS_CONTEXT_SIGNING_SECRET"),
    ({"AETHOS_HERMES_TOOL_TOKEN": PROD["ATLAS_CONTEXT_SIGNING_SECRET"]}, "ATLAS_CONTEXT_SIGNING_SECRET"),
    ({"SUPABASE_URL": "http://pilot.example.test"}, "SUPABASE_URL"),
])
def test_production_startup_rejects_unsafe_config(overrides: dict[str, str], field: str) -> None:
    with patch.dict(os.environ, {**PROD, **overrides}, clear=True), pytest.raises(ValidationError, match=field):
        Settings(_env_file=None)


@pytest.fixture
def pilot(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    with patch.dict(os.environ, PROD, clear=True):
        settings = Settings(_env_file=None)
    monkeypatch.setattr(auth, "settings", settings)
    monkeypatch.setattr(auth_endpoint, "settings", settings)
    app = FastAPI()
    app.include_router(auth_endpoint.router, prefix="/api/v1/auth")

    @app.get("/whoami")
    async def whoami(user: auth.CurrentUser = Depends(auth.get_current_user)) -> dict[str, str]:  # noqa: B008
        return {"sub": user.user_id}

    return app


@pytest.mark.parametrize("mode", ["hs256", "wrong-issuer", "wrong-audience", "extra-audience", "dev-project", "expired", "no-exp", "privileged-aal1", "valid", "privileged-aal2"])
async def test_pilot_auth_contract(pilot: FastAPI, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    jwk = {**jwt.algorithms.ECAlgorithm.to_jwk(key.public_key(), as_dict=True), "kid": "pilot", "use": "sig"}
    jwks = {"keys": [jwk]}

    # Support observing RED on the old synchronous adapter and GREEN on async HTTP.
    def serve(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == ISSUER + "/.well-known/jwks.json"
        return httpx.Response(200, json=jwks, request=request)

    with httpx.Client(transport=httpx.MockTransport(serve)) as old_client:
        monkeypatch.setattr(auth.httpx, "get", old_client.get)
        if hasattr(auth, "_jwks"):
            auth._jwks.cache_clear()
        if hasattr(auth, "_jwks_cache"):
            monkeypatch.setattr(auth, "_jwks_cache", auth._JWKSCache())
        async_client = httpx.AsyncClient
        monkeypatch.setattr(auth.httpx, "AsyncClient", lambda **kw: async_client(transport=httpx.MockTransport(serve), **kw))
        claims = {"sub": "synthetic-user", "iss": ISSUER, "aud": "authenticated", "exp": int(time.time()) + 60}
        if mode == "wrong-issuer":
            claims["iss"] = ISSUER + "/"
        elif mode == "wrong-audience":
            claims["aud"] = "other"
        elif mode == "extra-audience":
            claims["aud"] = ["authenticated", "other"]
        elif mode == "dev-project":
            claims["iss"] = "https://dev.example.test/auth/v1"
        elif mode == "expired":
            claims["exp"] -= 120
        elif mode == "no-exp":
            del claims["exp"]
        elif mode.startswith("privileged-"):
            claims.update(app_metadata={"role": "approver"}, aal=mode.split("-")[1])
        if mode == "hs256":
            token = jwt.encode(claims, PROD["SUPABASE_JWT_SECRET"], algorithm="HS256")
        else:
            token = jwt.encode(claims, key, algorithm="ES256", headers={"kid": "pilot"})
        async with async_client(transport=httpx.ASGITransport(app=pilot), base_url="http://local.test") as client:
            resp = await client.get("/whoami", headers={"Authorization": f"Bearer {token}"})
    expected = 200 if mode in {"valid", "privileged-aal2"} else (403 if mode == "privileged-aal1" else 401)
    assert resp.status_code == expected


async def test_signup_disabled_before_dependencies(pilot: FastAPI) -> None:
    def unexpected() -> None:
        pytest.fail("Disabled signup initialized a provisioning dependency")

    pilot.dependency_overrides[get_service_role_client] = unexpected
    pilot.dependency_overrides[get_stripe_service] = unexpected
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=pilot), base_url="http://local.test") as client:
        response = await client.post("/api/v1/auth/signup", json={})
    assert response.status_code == 403


def test_context_signing_never_reuses_other_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import atlas_context

    monkeypatch.setattr(atlas_context, "settings", Settings(_env_file=None, supabase_jwt_secret="synthetic", aethos_hermes_tool_token="also-synthetic", atlas_context_signing_secret=""))
    with pytest.raises(AtlasContextError, match="not configured"):
        _context_signing_secret()

"""Production startup and HTTP auth regression tests using synthetic inputs only."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import Depends, FastAPI
from pydantic import ValidationError

from app.api.v1.endpoints import auth as auth_endpoint
from app.core import auth, rbac, tenant
from app.core.config import Settings
from app.core.db import get_service_role_client
from app.core.stripe_deps import get_stripe_service
from app.services.atlas_context import AtlasContextError, _context_signing_secret

pytestmark = pytest.mark.unit
URL = "https://pilot.example.test"
ISSUER = URL + "/auth/v1"
TENANT_ID = "11111111-1111-1111-1111-111111111111"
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


def test_actual_api_import_fails_without_context_secret(tmp_path: Path) -> None:
    backend = Path(auth.__file__).resolve().parents[2]
    env = {**PROD, "ATLAS_CONTEXT_SIGNING_SECRET": "", "PYTHONPATH": str(backend)}
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=10, check=False)
    assert result.returncode != 0
    assert "ATLAS_CONTEXT_SIGNING_SECRET" in result.stderr
    assert all(secret not in result.stderr for secret in list(PROD.values())[2:])


def test_production_basic_does_not_require_hermes_key() -> None:
    with patch.dict(os.environ, {**PROD, "ATLAS_HERMES_API_SERVER_KEY": "", "ATLAS_AI_RUNTIME": "aethos_basic"}, clear=True):
        assert Settings(_env_file=None).atlas_ai_runtime == "aethos_basic"


@pytest.mark.parametrize(("overrides", "field"), [
    ({"SUPABASE_JWT_SECRET": "short"}, "SUPABASE_JWT_SECRET"),
    ({"ATLAS_CONTEXT_SIGNING_SECRET": PROD["SUPABASE_JWT_SECRET"]}, "ATLAS_CONTEXT_SIGNING_SECRET"),
    ({"AETHOS_HERMES_TOOL_TOKEN": PROD["ATLAS_CONTEXT_SIGNING_SECRET"]}, "ATLAS_CONTEXT_SIGNING_SECRET"),
    ({"SUPABASE_URL": "http://pilot.example.test"}, "SUPABASE_URL"),
    ({"SUPABASE_JWT_ALGORITHM": "HS256"}, "supabase_jwt_algorithm"),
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
    monkeypatch.setattr(auth, "_jwks_cache", auth._JWKSCache())
    app = FastAPI()
    app.include_router(auth_endpoint.router, prefix="/api/v1/auth")

    @app.get("/whoami")
    async def whoami(user: auth.CurrentUser = Depends(auth.get_current_user)) -> dict[str, str]:  # noqa: B008
        return {"sub": user.user_id}

    @app.get("/tenant")
    def tenant_route(tenant_id: str = Depends(tenant.get_tenant_id)) -> dict[str, str]:
        return {"tenant_id": tenant_id}

    approver_gate = rbac.require_role(rbac.UserRole.approver)

    @app.get("/rbac")
    def rbac_route(user: auth.CurrentUser = approver_gate) -> dict[str, str]:
        return {"role": user.role}

    return app


def _serve_jwks(monkeypatch: pytest.MonkeyPatch, serve: Callable[[httpx.Request], httpx.Response]) -> type[httpx.AsyncClient]:
    client = httpx.AsyncClient

    def transport(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == ISSUER + "/.well-known/jwks.json"
        return serve(request)

    monkeypatch.setattr(auth.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(transport), **kw))
    return client


def _claims() -> dict:
    return {"sub": "synthetic-user", "iss": ISSUER, "aud": "authenticated", "exp": int(time.time()) + 60}


@pytest.mark.parametrize("mode", ["hs256", "wrong-issuer", "wrong-audience", "extra-audience", "dev-project", "expired", "no-exp", "privileged-aal1", "valid", "privileged-aal2", "rs256-pinned", "rs256-not-pinned"])
async def test_pilot_auth_contract(pilot: FastAPI, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    if mode.startswith("rs256-"):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
        algorithm = "RS256"
        if mode == "rs256-pinned":
            monkeypatch.setattr(auth.settings, "supabase_jwt_algorithm", "RS256")
    else:
        key = ec.generate_private_key(ec.SECP256R1())
        jwk = jwt.algorithms.ECAlgorithm.to_jwk(key.public_key(), as_dict=True)
        algorithm = "ES256"
    jwks = {"keys": [{**jwk, "kid": "pilot", "use": "sig"}]}
    client_type = _serve_jwks(monkeypatch, lambda req: httpx.Response(200, json=jwks))
    claims = _claims()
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
        token = jwt.encode(claims, key, algorithm=algorithm, headers={"kid": "pilot"})
    async with client_type(transport=httpx.ASGITransport(app=pilot), base_url="http://local.test") as client:
        resp = await client.get("/whoami", headers={"Authorization": f"Bearer {token}"})
    expected = 200 if mode in {"valid", "privileged-aal2", "rs256-pinned"} else (403 if mode == "privileged-aal1" else 401)
    assert resp.status_code == expected


@pytest.mark.parametrize("role", ["owner", "admin", "approver"])
@pytest.mark.parametrize("aal", ["aal1", "aal2"])
async def test_mfa_uses_authoritative_role(pilot: FastAPI, monkeypatch: pytest.MonkeyPatch, role: str, aal: str) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    jwk = {**jwt.algorithms.ECAlgorithm.to_jwk(key.public_key(), as_dict=True), "kid": "pilot"}
    client_type = _serve_jwks(monkeypatch, lambda req: httpx.Response(200, json={"keys": [jwk]}))
    pilot.dependency_overrides[get_service_role_client] = object
    monkeypatch.setattr(tenant, "_lookup_active_membership", lambda *a, **kw: {"role": role})
    monkeypatch.setattr(rbac, "_lookup_active_membership", lambda *a, **kw: {"role": role})
    monkeypatch.setattr(tenant, "_enforce_billing_access", lambda *a, **kw: None)
    token = jwt.encode({**_claims(), "role": "authenticated", "aal": aal}, key, algorithm="ES256", headers={"kid": "pilot"})
    async with client_type(transport=httpx.ASGITransport(app=pilot), base_url="http://local.test") as client:
        for path in ("/tenant", "/rbac"):
            response = await client.get(path, headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": TENANT_ID})
            assert response.status_code == (200 if aal == "aal2" else 403)
            if aal == "aal1":
                assert response.json()["detail"] == "MFA_REQUIRED"


@pytest.mark.parametrize("failure", ["unavailable", "timeout", "invalid-json", "duplicate-kid", "too-many-keys", "too-large", "redirect"])
async def test_expired_jwks_fails_closed(pilot: FastAPI, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    now = 1000.0
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    key = ec.generate_private_key(ec.SECP256R1())
    jwk = {**jwt.algorithms.ECAlgorithm.to_jwk(key.public_key(), as_dict=True), "kid": "pilot"}
    calls = 0

    def serve(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(200, json={"keys": [jwk]})
        if failure == "timeout":
            raise httpx.ReadTimeout("synthetic JWKS timeout", request=req)
        return {
            "unavailable": httpx.Response(503),
            "invalid-json": httpx.Response(200, content=b"not a JSON document"),
            "duplicate-kid": httpx.Response(200, json={"keys": [jwk, jwk]}),
            "too-many-keys": httpx.Response(200, json={"keys": [{**jwk, "kid": str(i)} for i in range(auth._JWKS_MAX_KEYS + 1)]}),
            "too-large": httpx.Response(200, content=b" " * (auth._JWKS_MAX_BYTES + 1)),
            "redirect": httpx.Response(302, headers={"Location": "https://other.example.test/jwks"}),
        }[failure]

    client_type = _serve_jwks(monkeypatch, serve)
    token = jwt.encode(_claims(), key, algorithm="ES256", headers={"kid": "pilot"})
    async with client_type(transport=httpx.ASGITransport(app=pilot), base_url="http://local.test") as client:
        headers = {"Authorization": f"Bearer {token}"}
        assert (await client.get("/whoami", headers=headers)).status_code == 200
        now += auth._JWKS_TTL
        responses = await asyncio.gather(*(client.get("/whoami", headers=headers) for _ in range(10)))
        assert all(response.status_code == 401 for response in responses)
    assert calls == 2


@pytest.mark.parametrize("flag", [None, False])
async def test_signup_disabled_before_dependencies(pilot: FastAPI, monkeypatch: pytest.MonkeyPatch, flag: bool | None) -> None:
    monkeypatch.setattr(auth_endpoint.settings, "public_signup_enabled", flag)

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


@pytest.mark.parametrize("value", ["prod", "Production ", " production", "Production", "", "  ", "prd", "live"])
def test_unrecognised_environment_fails_startup(value: str) -> None:
    with patch.dict(os.environ, {**PROD, "ENVIRONMENT": value}, clear=True), pytest.raises(ValidationError, match="ENVIRONMENT"):
        Settings(_env_file=None)


@pytest.mark.parametrize("value", ["development", "test", "staging", "production"])
def test_allow_listed_environment_is_accepted(value: str) -> None:
    with patch.dict(os.environ, {**PROD, "ENVIRONMENT": value}, clear=True):
        settings = Settings(_env_file=None)
    assert settings.is_production is (value == "production")


def _env_example_values() -> dict[str, str]:
    path = Path(auth.__file__).resolve().parents[2] / ".env.example"
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            values[key.strip()] = val.strip()
    return values


@pytest.mark.parametrize("name", ["SUPABASE_JWT_SECRET", "STRIPE_WEBHOOK_SECRET", "ATLAS_CONTEXT_SIGNING_SECRET"])
def test_production_rejects_repo_env_example_values(name: str) -> None:
    sample = _env_example_values()[name]
    with patch.dict(os.environ, {**PROD, name: sample}, clear=True), pytest.raises(ValidationError, match=name):
        Settings(_env_file=None)


@pytest.mark.parametrize("value", [
    "whsec_...", "whsec_\u2026", "whsec_.", "...", "whsec_<your-secret>", "whsec_<redacted>",
    "whsec_your-webhook-secret", "whsec_your_secret", "your-webhook-secret", "whsec_xxx", "whsec_change-me",
])
def test_production_rejects_webhook_secret_placeholder_shapes(value: str) -> None:
    with patch.dict(os.environ, {**PROD, "STRIPE_WEBHOOK_SECRET": value}, clear=True), pytest.raises(ValidationError, match="STRIPE_WEBHOOK_SECRET"):
        Settings(_env_file=None)


@pytest.mark.parametrize("value", ["x", "a" * 31])
def test_production_requires_long_context_signing_secret(value: str) -> None:
    with patch.dict(os.environ, {**PROD, "ATLAS_CONTEXT_SIGNING_SECRET": value}, clear=True), pytest.raises(ValidationError, match="ATLAS_CONTEXT_SIGNING_SECRET"):
        Settings(_env_file=None)


def test_production_accepts_32_char_context_signing_secret() -> None:
    with patch.dict(os.environ, {**PROD, "ATLAS_CONTEXT_SIGNING_SECRET": "a" * 32}, clear=True):
        Settings(_env_file=None)

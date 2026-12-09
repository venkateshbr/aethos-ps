"""Aethos PS — FastAPI application entry point.

Start locally:
    uv run uvicorn app.main:app --reload --port 8011
"""

from __future__ import annotations

import asyncio
import time as _time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.api.v1.endpoints import atlas_tools
from app.api.v1.router import api_router
from app.core.config import settings
from app.core.logging import configure_logging
from app.core.paired_stop import paired_stop, stop_failed, stop_phase
from app.core.rate_limit import RateLimitMiddleware, RateLimitRule, build_rate_limiter
from app.core.tenant import TenantMiddleware
from app.services.operational_telemetry import telemetry

_SIGNUP_READINESS_TTL_SECONDS = 300.0
_signup_readiness_cache: tuple[float, dict[str, object]] | None = None
_signup_readiness_lock = asyncio.Lock()


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if not settings.debug:
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return response


class RequestTelemetryMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        try:
            response: Response = await call_next(request)
        except Exception:
            telemetry.record_request_failure(
                method=request.method,
                path=request.url.path,
                status_code=500,
            )
            raise
        telemetry.record_request_failure(
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
        )
        return response


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan: setup → yield → teardown."""
    configure_logging()
    paired = getattr(app.state, "green530_paired", False) is True

    # Open the Procrastinate connector if a DATABASE_URL is configured.
    # Degrades gracefully when unset (dev / test envs without the queue).
    queue_app = None
    if settings.database_url:
        try:
            from app.workers.procrastinate_app import app as queue_worker_app

            queue_app = queue_worker_app
            await queue_app.open_async()
        except (asyncio.CancelledError, Exception) as exc:
            if paired and queue_app is not None:
                # Publish ownership before the first rollback await. Paired
                # stop may cancel entry, but never an already-started close.
                if state := paired_stop.get():
                    state.rollback_started = True
                    if not isinstance(exc, asyncio.CancelledError):
                        state.fail(exc)
                        state.note_trigger("queue open failure")
                stop_phase("queue rollback")
                try:
                    await queue_app.close_async()
                except asyncio.CancelledError as rollback:
                    # An internally cancelled close is not a settled rollback.
                    failure = RuntimeError("queue rollback cancelled")
                    stop_failed(failure)
                    raise failure from rollback
                except Exception as rollback:
                    stop_failed(rollback)
                    if isinstance(exc, asyncio.CancelledError):
                        raise rollback from exc
                    raise exc from ExceptionGroup("queue rollback failed", [rollback])
                raise
            if isinstance(exc, asyncio.CancelledError) or paired:
                raise
            import logging as _logging
            queue_logger = _logging.getLogger(__name__)
            if _queue_required(settings):
                queue_logger.error(
                    "Required Procrastinate connector failed to open — "
                    "aborting startup (error_type=%s)",
                    type(exc).__name__,
                )
                raise
            queue_logger.warning(
                "Procrastinate connector failed to open — defers will degrade "
                "(error_type=%s)",
                type(exc).__name__,
            )
            queue_app = None

    try:
        yield
    finally:
        if paired:
            from app.agents.base import shutdown_langfuse

            failures = []
            stop_phase("queue teardown")
            try:
                if queue_app is not None:
                    await queue_app.close_async()
            except Exception as exc:
                stop_failed(exc)
                exc.add_note("green530 phase: queue teardown")
                failures.append(exc)
            except asyncio.CancelledError as exc:
                failure = RuntimeError("queue teardown cancelled")
                stop_failed(failure)
                failure.__cause__ = exc
                failures.append(failure)
            stop_phase("telemetry teardown")
            try:
                shutdown_langfuse()
            except Exception as exc:
                stop_failed(exc)
                failures.append(exc)
            if failures:
                raise ExceptionGroup("green530 shared teardown failed", failures)
        else:
            if queue_app is not None:
                try:
                    await queue_app.close_async()
                except Exception:
                    pass
            try:
                from app.agents.base import flush_langfuse

                flush_langfuse()
            except Exception:
                pass


BROKER_PREFIX = "/api/v1/atlas-tools"
health_router = APIRouter()


def create_web_app(*, legacy_broker: bool = False) -> FastAPI:
    """Ordinary API; only the explicit legacy entrypoint includes the broker."""
    web = FastAPI(
        title="Aethos PS API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.debug else None,
        redoc_url=None,
    )
    # Middleware order is unchanged (outermost added last).
    web.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    web.add_middleware(TenantMiddleware)
    web.add_middleware(
        RateLimitMiddleware,
        enabled=settings.rate_limit_enabled,
        limiter=build_rate_limiter(),
        rules=[
            RateLimitRule(
                name="signup", method="POST", path_prefix="/api/v1/auth/signup",
                max_requests=settings.rate_limit_signup_max_requests,
                window_seconds=settings.rate_limit_window_seconds,
            ),
            RateLimitRule(
                name="public_invoice", method="GET", path_prefix="/api/v1/public/invoices/",
                max_requests=settings.rate_limit_public_invoice_max_requests,
                window_seconds=settings.rate_limit_window_seconds,
            ),
        ],
    )
    web.add_middleware(SecurityHeadersMiddleware)
    web.add_middleware(RequestTelemetryMiddleware)
    web.include_router(api_router, prefix="/api/v1")
    if legacy_broker:
        web.include_router(atlas_tools.router, prefix=BROKER_PREFIX, tags=["atlas-tools"])
    web.include_router(health_router)
    return web

# ---------------------------------------------------------------------------
# Top-level health endpoints (no auth, no tenant context required)
# ---------------------------------------------------------------------------


@health_router.get("/health", tags=["ops"])
async def health() -> dict[str, str]:
    """Liveness probe — Cloud Run / Kubernetes."""
    return {
        "status": "ok",
        "version": "0.1.0",
        "build_sha": settings.build_sha,
    }


@health_router.get("/health/ready", tags=["ops"])
async def health_ready() -> dict[str, object]:
    """Readiness probe — checked before routing traffic.

    Pings Supabase and the Procrastinate queue (if configured). Returns
    ``status: ready`` only when the DB is reachable; degrades gracefully if
    the queue connector is not configured.
    """
    checks: dict = {}
    from app.core.config import settings as runtime_settings

    stripe_key = runtime_settings.stripe_secret_key
    if stripe_key.startswith("sk_test_"):
        billing_mode = "test"
    elif stripe_key.startswith("sk_live_"):
        billing_mode = "live"
    elif stripe_key:
        billing_mode = "unknown"
    else:
        billing_mode = "not_configured"
    checks["billing"] = {
        "status": "ok" if billing_mode in {"test", "live"} else "degraded",
        "configured": bool(stripe_key),
        "mode": billing_mode,
    }

    try:
        from supabase import create_client

        t0 = _time.monotonic()
        db = create_client(runtime_settings.supabase_url, runtime_settings.supabase_anon_key)
        db.table("tenants").select("id").limit(1).execute()
        checks["db"] = {"status": "ok", "latency_ms": round((_time.monotonic() - t0) * 1000)}
    except Exception as e:
        checks["db"] = {"status": "error", "error": str(e)[:80]}

    # Queue: Procrastinate-on-Postgres. Same DB but a separate connector.
    queue_required = _queue_required(runtime_settings)
    try:
        if runtime_settings.database_url:
            from app.workers.procrastinate_app import app as queue_app

            t0 = _time.monotonic()
            await queue_app.check_connection_async()
            checks["queue"] = {
                "status": "ok",
                "configured": True,
                "required": queue_required,
                "latency_ms": round((_time.monotonic() - t0) * 1000),
            }
        else:
            checks["queue"] = {
                "status": "not_configured",
                "configured": False,
                "required": queue_required,
            }
    except Exception as e:
        checks["queue"] = {
            "status": "error",
            "configured": bool(runtime_settings.database_url),
            "required": queue_required,
            "error": "connection_failed",
            "error_type": type(e).__name__,
        }

    db_ready = checks.get("db", {}).get("status") == "ok"
    queue_ready = checks.get("queue", {}).get("status") == "ok"
    overall = "ready" if db_ready and (queue_ready or not queue_required) else "degraded"
    return {
        "status": overall,
        "build_sha": runtime_settings.build_sha,
        "checks": checks,
    }


@health_router.get("/health/signup-ready", tags=["ops"])
async def signup_ready() -> dict[str, object]:
    """Read-only Stripe capability gate for public tenant signup.

    Unlike infrastructure readiness, this verifies the external billing
    account and every configured launch Price. Results are cached briefly so
    the public probe cannot amplify Stripe traffic.
    """
    global _signup_readiness_cache

    now = _time.monotonic()
    cached = _signup_readiness_cache
    if cached is not None and now - cached[0] < _SIGNUP_READINESS_TTL_SECONDS:
        billing = cached[1]
    else:
        # Single-flight the expensive provider check. Without this guard, a
        # burst at cache expiry could fan out into 31 Stripe reads per request.
        async with _signup_readiness_lock:
            now = _time.monotonic()
            cached = _signup_readiness_cache
            if cached is not None and now - cached[0] < _SIGNUP_READINESS_TTL_SECONDS:
                billing = cached[1]
            else:
                try:
                    from app.services.billing.stripe_service import StripeService

                    billing = await StripeService(settings).check_signup_readiness()
                except Exception as exc:
                    billing = {
                        "status": "error",
                        "configured": bool(settings.stripe_secret_key),
                        "mode": "unknown",
                        "account_reachable": False,
                        "prices_checked": 0,
                        "error_code": type(exc).__name__,
                    }
                _signup_readiness_cache = (now, billing)

    return {
        "status": "ready" if billing.get("status") == "ok" else "degraded",
        "build_sha": settings.build_sha,
        "checks": {"billing": billing},
    }


def clear_signup_readiness_cache() -> None:
    """Reset the short-lived provider check cache (tests/operator reloads)."""
    global _signup_readiness_cache, _signup_readiness_lock
    _signup_readiness_cache = None
    # Tests can call the reset helper across independent event loops. Runtime
    # workers never call it while a request is in flight.
    _signup_readiness_lock = asyncio.Lock()


def _queue_required(runtime_settings: object) -> bool:
    if getattr(runtime_settings, "queue_required", False) is True:
        return True
    extraction_mode = str(getattr(runtime_settings, "extraction_mode", "sync") or "sync").lower()
    return extraction_mode == "async"


def __getattr__(name: str) -> FastAPI:
    # Retain the legacy `uvicorn app.main:app` contract without constructing
    # or registering a combined app in the split-listener process.
    if name != "app":
        raise AttributeError(name)
    legacy = create_web_app(legacy_broker=True)
    globals()[name] = legacy
    return legacy

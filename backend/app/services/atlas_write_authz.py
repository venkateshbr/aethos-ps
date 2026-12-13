"""Fail-closed role gate for Copilot / Hermes write intents (#606, #529).

Every Atlas path that can create a draft, an Inbox review task or an
``agent_suggestions`` row on behalf of a user (the semantic router and the
Hermes tool broker) must call :func:`require_atlas_write_role` *before* any
artifact is created.

Rules (RBAC matrix, ``app.core.rbac``):

* ``owner`` / ``admin`` / ``manager`` / ``approver`` / ``member`` may prepare
  drafts (they still land in Inbox for human approval).
* ``viewer`` / ``auditor`` / ``employee`` are read-only: refused.
* A missing membership, a revoked membership, an unknown role value or any
  lookup error is refused. The role is always read from the authoritative
  ``tenant_users`` row for the tenant in the verified context, never from a
  JWT claim or model-supplied argument.
"""

from __future__ import annotations

import asyncio
import logging

from app.core.rbac import MEMBER_FLOOR_ROLE, UserRole, role_meets_minimum
from supabase import Client

logger = logging.getLogger(__name__)

ATLAS_WRITE_MIN_ROLE = MEMBER_FLOOR_ROLE

REFUSAL_TEXT = (
    "I can't prepare that for you: your role in this workspace is read-only "
    "({role}), so drafts, Inbox review tasks and other changes can only be "
    "requested by a member, approver, manager, admin or owner. "
    "I did not create any draft or Inbox item. I can still answer read-only "
    "questions about this data."
)


class AtlasWriteDenied(Exception):
    """The caller's tenant role may not request a write intent."""

    def __init__(self, role: str | None) -> None:
        self.role = role
        super().__init__(f"role {role or 'unknown'} may not prepare drafts")

    @property
    def refusal_text(self) -> str:
        return REFUSAL_TEXT.format(role=self.role or "no active membership")


def _lookup_role_sync(db: Client, tenant_id: str, user_id: str) -> str | None:
    result = (
        db.table("tenant_users")
        .select("role")
        .eq("tenant_id", tenant_id)
        .eq("user_id", user_id)
        .is_("deleted_at", "null")
        .is_("deactivated_at", "null")
        .limit(1)
        .execute()
    )
    rows = getattr(result, "data", None) or []
    if not rows:
        return None
    return str(rows[0].get("role") or "").strip() or None


async def resolve_tenant_role(db: Client, tenant_id: str, user_id: str) -> UserRole | None:
    """Return the caller's active tenant role, or ``None`` if unknown (fail closed)."""
    try:
        raw = await asyncio.to_thread(_lookup_role_sync, db, tenant_id, user_id)
    except Exception:
        logger.warning(
            "atlas_write_role_lookup_failed",
            exc_info=True,
            extra={"tenant_id": tenant_id},
        )
        return None
    if raw is None:
        return None
    try:
        return UserRole(raw)
    except ValueError:
        return None


async def require_atlas_write_role(
    db: Client,
    tenant_id: str,
    user_id: str,
    *,
    minimum: UserRole = MEMBER_FLOOR_ROLE,
) -> UserRole:
    """Raise :class:`AtlasWriteDenied` unless the caller may prepare drafts."""
    role = await resolve_tenant_role(db, tenant_id, user_id)
    if role is None or not role_meets_minimum(role, minimum):
        logger.info(
            "atlas_write_denied",
            extra={"tenant_id": tenant_id, "role": role.value if role else None},
        )
        raise AtlasWriteDenied(role.value if role else None)
    return role

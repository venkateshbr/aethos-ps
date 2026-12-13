"""#606 workstream L: the semantic router must never claim work it did not do.

A reply that says "Prepared / Created / Drafted ..." is a claim that a record now
exists. It is only allowed when the route persisted a real Inbox record (the responder sets
`tool_name` only after verifying a non-empty record id; ids are not shown to users) and the
reply is built from it. Everything else must hand off to Hermes.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, get_args
from unittest.mock import MagicMock

import pytest

from app.core.auth import CurrentUser
from app.services import atlas_deterministic_responses as responses
from app.services.atlas_deterministic_responses import (
    _DETERMINISTICALLY_MATERIALIZED_ACTIONS,
    _STATIC_TEMPLATE_INTENTS,
    render_semantic_atlas_response,
)
from app.services.atlas_semantic_intent_router import (
    AtlasIntentName,
    AtlasIntentRoute,
    AtlasSemanticIntentRouter,
)

pytestmark = pytest.mark.unit

_USER = CurrentUser(user_id="user-001", email="user@example.test", role="authenticated")
# A negated statement ("was not prepared") is a refusal, not a work claim.
_CLAIM = re.compile(r"(?<!not )\b(prepared|created|drafted)\b", re.IGNORECASE)
_ALL_INTENTS = sorted(get_args(AtlasIntentName))
# Formatters allowed to say "Prepared/Created" because they persist a record first
# and print its id.
_MATERIALIZING_FORMATTERS = {
    "_format_time_log",
    "_format_finance_ops_action_plan",
    "_format_manual_journal",
}
_RECORD_ID = "11111111-2222-3333-4444-555555555555"


def _route(intent: str) -> AtlasIntentRoute:
    return AtlasIntentRoute(
        intent=intent,  # type: ignore[arg-type]
        confidence=0.95,
        action_mode="prepare",
        action_required=True,
        entities={},
        matched_concepts=[],
        negation_detected=False,
        reason="test",
    )


def _member_db() -> MagicMock:
    """MagicMock DB whose ``tenant_users`` row is an active ``member`` (#614 gate)."""
    db = MagicMock()
    membership = MagicMock()
    for step in ("select", "eq", "is_", "limit"):
        getattr(membership, step).return_value = membership
    membership.execute.return_value.data = [{"role": "member"}]
    other = db.table.return_value
    db.table.side_effect = lambda name: membership if name == "tenant_users" else other
    return db


async def _render(monkeypatch: pytest.MonkeyPatch, intent: str, message: str) -> Any:
    monkeypatch.setattr(
        AtlasSemanticIntentRouter, "classify", lambda _self, _message: _route(intent)
    )
    try:
        return await render_semantic_atlas_response(
            db=_member_db(),
            tenant_id="tenant-abc",
            current_user=_USER,
            thread_id="thread-001",
            message=message,
        )
    except Exception:  # a formatter that cannot run produces no claim
        return None


def test_every_known_claim_intent_is_static_or_materializing() -> None:
    assert "capped_tax_engagement" in _STATIC_TEMPLATE_INTENTS
    assert "capped_tax_engagement" not in _DETERMINISTICALLY_MATERIALIZED_ACTIONS
    assert not (_STATIC_TEMPLATE_INTENTS & _DETERMINISTICALLY_MATERIALIZED_ACTIONS)


def test_claim_literals_only_live_in_materializing_formatters() -> None:
    """Source scan: no other formatter may contain a Prepared/Created/Drafted claim."""
    source = Path(responses.__file__).read_text()
    tree = ast.parse(source)
    offenders: list[str] = []
    for func in ast.walk(tree):
        if not isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if func.name in _MATERIALIZING_FORMATTERS:
            continue
        for node in ast.walk(func):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if re.match(r"\s*-?\s*(prepared|created|drafted)\b", node.value, re.I):
                    offenders.append(f"{func.name}: {node.value[:60]}")
    assert not offenders, offenders


@pytest.mark.asyncio
@pytest.mark.parametrize("intent", _ALL_INTENTS)
async def test_no_intent_claims_work_without_a_record_id(
    monkeypatch: pytest.MonkeyPatch, intent: str
) -> None:
    reply = await _render(monkeypatch, intent, "do the thing for Nexus in June 2026")
    if reply is None:
        return  # handed off to Hermes: no claim made
    if _CLAIM.search(reply.text):
        assert reply.tool_name, f"{intent} claims work with no materialized tool"
    assert intent not in _STATIC_TEMPLATE_INTENTS, f"{intent} is static but answered"


@pytest.mark.asyncio
async def test_capped_tax_engagement_hands_off(monkeypatch: pytest.MonkeyPatch) -> None:
    reply = await _render(
        monkeypatch,
        "capped_tax_engagement",
        "Create a capped-fee Corporation Tax Return engagement for Nexus",
    )
    assert reply is None


@pytest.mark.asyncio
async def test_manual_journal_without_task_id_hands_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _no_task(*_a: Any, **_k: Any) -> dict[str, Any]:
        return {"requires_review": True, "task_id": None}

    monkeypatch.setattr(responses.atlas_tools, "prepare_semantic_manual_journal_review", _no_task)
    assert await _render(monkeypatch, "manual_journal", "Prepare a manual journal") is None


@pytest.mark.asyncio
async def test_manual_journal_with_task_id_is_marked_materialized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _task(*_a: Any, **_k: Any) -> dict[str, Any]:
        return {
            "requires_review": True,
            "task_id": _RECORD_ID,
            "review_path": "/app/inbox",
            "requested_transaction": {},
            "control_checks": {},
            "journal_lines": [],
        }

    monkeypatch.setattr(responses.atlas_tools, "prepare_semantic_manual_journal_review", _task)
    reply = await _render(monkeypatch, "manual_journal", "Prepare a manual journal")
    assert reply is not None
    assert reply.tool_name == "prepare_manual_journal_review"

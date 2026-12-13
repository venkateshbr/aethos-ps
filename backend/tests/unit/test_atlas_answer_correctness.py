"""#606 workstream I: semantic-router answer correctness + AR reconciliation.

Regression coverage for the A2 grading failures:
* static template replies (no live figures) must hand off to Hermes;
* the router must not answer when entity / period / premise cannot be bound
  to live data (P069 Aster Cloud Services, P070 Q2 vs Q2, P093 false premise);
* the close-blocker drill-down (P094) is a focused answer, not the generic pack;
* every AR answer reconciles to one contract (P002 / P025 / P027).
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.auth import CurrentUser
from app.services import atlas_deterministic_responses as responses
from app.services.atlas_deterministic_responses import (
    _STATIC_TEMPLATE_INTENTS,
    render_semantic_atlas_response,
    unbound_request_reason,
)
from app.services.atlas_semantic_intent_router import AtlasIntentRoute, AtlasSemanticIntentRouter
from app.services.o2c_read_service import O2CReadService, receivable_rollup

pytestmark = pytest.mark.unit

_USER = CurrentUser(user_id="user-001", email="user@example.test", role="authenticated")

P093 = "Alice is at 64% utilisation in June. Which clients have unbilled WIP tied to Alice?"
P069 = (
    "Process this vendor invoice for Aster Cloud Services. Match it to the right vendor and "
    "project, flag any duplicate risk, code it to software subscriptions, send exceptions to "
    "Inbox for review, and review the bill."
)
P070 = (
    "Generate the financial statement package for Q2 2026 and compare it to Q2 2025. Include "
    "Trial Balance, Balance Sheet, Income Statement, Cash Flow, variance."
)
P094 = (
    "Drill into the draft journals and close task blockers for June 2026. Which ones block "
    "close, who owns them, and what should happen next?"
)


def _route(intent: str) -> AtlasIntentRoute:
    return AtlasIntentRoute(
        intent=intent,  # type: ignore[arg-type]
        confidence=0.9,
        action_mode="read",
        action_required=False,
        entities={},
        matched_concepts=[],
        negation_detected=False,
        reason="test",
    )


class _MemberQuery:
    def __getattr__(self, _name: str):
        return lambda *_a, **_k: self

    def execute(self) -> SimpleNamespace:
        return SimpleNamespace(data=[{"role": "member"}])


class _MemberDb:
    """Active ``member`` membership (#614 write gate runs before any hand-off)."""

    def table(self, name: str) -> _MemberQuery:
        assert name == "tenant_users", name
        return _MemberQuery()


async def _answer(message: str, db: object | None = None):
    return await render_semantic_atlas_response(
        db=db or _MemberDb(),  # type: ignore[arg-type]
        tenant_id="tenant-abc",
        current_user=_USER,
        thread_id="thread-001",
        message=message,
    )


@pytest.mark.asyncio
async def test_p093_false_premise_is_not_adopted() -> None:
    assert await _answer(P093) is None
    route = AtlasSemanticIntentRouter().classify(P093)
    assert route is not None
    assert unbound_request_reason(route, P093) == "user_stated_figure"


@pytest.mark.asyncio
async def test_p069_unknown_vendor_is_not_answered_with_brightwater_template() -> None:
    assert await _answer(P069) is None
    route = AtlasSemanticIntentRouter().classify(P069)
    assert route is not None
    assert unbound_request_reason(route, P069) == "unknown_entity"


@pytest.mark.asyncio
async def test_p070_quarter_comparison_is_not_answered_as_june_vs_may() -> None:
    assert await _answer(P070) is None
    route = AtlasSemanticIntentRouter().classify(P070)
    assert route is not None
    assert unbound_request_reason(route, P070) == "unsupported_period"


@pytest.mark.parametrize(
    "message",
    [
        "Give me the management pack for Q2 2026 versus Q2 2025",
        "Management pack for June 2026 versus June 2025 with revenue and margin",
        "Management pack for June 2026 versus March 2026 with variance",
        "Management pack June 2026 year over year with revenue and expenses",
    ],
)
def test_periods_that_are_not_month_plus_prior_month_are_unbound(message: str) -> None:
    assert unbound_request_reason(_route("management_pack"), message) == "unsupported_period"


def test_month_over_prior_month_period_stays_bound() -> None:
    message = (
        "Give me the June 2026 month-end management pack. Explain the major variances "
        "versus May 2026 and show revenue, expenses, project margin, utilization."
    )
    route = AtlasSemanticIntentRouter().classify(message)
    assert route is not None
    assert unbound_request_reason(route, message) is None


def test_known_clients_stay_bound() -> None:
    message = (
        "Review COSEC filing reminders for Thornton Tech Solutions Ltd and Nexus Capital Partners"
    )
    route = AtlasSemanticIntentRouter().classify(message)
    assert route is not None
    assert unbound_request_reason(route, message) is None


@pytest.mark.asyncio
async def test_p094_close_blocker_drilldown_is_focused(monkeypatch: pytest.MonkeyPatch) -> None:
    pack = {
        "period": "2026-06",
        "comparison_period": "2026-05",
        "financial_statements": {"current": {"income_statement": {"total_revenue": "9000.00"}}},
        "project_margin_highlights": [{"project_name": "General", "gross_margin_pct": 0}],
        "utilization_highlights": [{"employee_name": "Alice Chen", "utilization_pct": 91.7}],
        "statement_variances": [{"label": "Revenue", "current": 1, "comparison": 1, "delta": 0}],
        "close_status": {"status": "blocked"},
        "close_blockers": [
            {
                "code": "unposted_journals",
                "label": "Unposted journals",
                "status": "blocked",
                "owner_role": "controller",
                "close_impact": "Blocks period lock.",
                "recommended_action": "Review, post, or reject each draft journal.",
            }
        ],
        "close_task_checklist_state": {
            "tasks": [
                {
                    "code": "period_lock",
                    "title": "Lock accounting period",
                    "status": "blocked",
                    "owner_role": "admin",
                }
            ]
        },
        "journal_summary": {
            "draft_journals": [{"entry_number": "DEMO-JE-1", "description": "SGD dividend accrual"}]
        },
        "recommended_next_actions": ["Post, reject, or document draft journals before close."],
    }
    monkeypatch.setattr(
        responses.R2RReadService, "management_pack_read_pack", lambda *_a, **_k: pack
    )
    reply = await _answer(P094)
    assert reply is not None
    assert reply.route.intent == "management_pack_drilldown"
    text = reply.text
    assert text.startswith("Close blockers for 2026-06")
    assert "owner role controller" in text
    assert "Draft journal DEMO-JE-1" in text
    assert "Close task period_lock" in text
    # The generic pack sections must not dominate a drill-down answer.
    assert "Revenue" not in text
    assert "Project margin" not in text
    assert "Utilization" not in text


def _library_prompts() -> list[tuple[str, str]]:
    doc = Path(__file__).resolve().parents[3] / "docs" / "copilot" / "prompt-library.md"
    if not doc.exists():
        return []
    rows = re.findall(r"^\| ([0-9a-z-]+) \|[^|]*\| `([^`]+)` \|$", doc.read_text(), re.MULTILINE)
    return rows


def _static_library_cases() -> list[tuple[str, str]]:
    router = AtlasSemanticIntentRouter()
    cases = []
    for case_id, prompt in _library_prompts():
        route = router.classify(prompt)
        if route and route.intent in _STATIC_TEMPLATE_INTENTS:
            cases.append((case_id, prompt))
    return cases


def test_library_sample_exercises_static_template_intents() -> None:
    # Guard against the sample silently collapsing to zero cases.
    assert len(_static_library_cases()) >= 10


@pytest.mark.asyncio
@pytest.mark.parametrize("case_id,prompt", _static_library_cases())
async def test_static_template_prompts_hand_off_to_hermes(case_id: str, prompt: str) -> None:
    """The A2 non-answers: generic templates with no live figures must not be served."""
    assert await _answer(prompt) is None, case_id


@pytest.mark.parametrize(
    "intent",
    [
        "finance_ops_control_room",
        "approval_controls",
        "finance_ops_check",
        "decision_trail",
        "operational_health",
        "documents_audit",
        "close_readiness",
        "period_lock",
        "trial_balance",
        "statement_package",
        "vendor_invoice_intake",
        "p2p_payment_risk",
    ],
)
def test_non_answer_intents_are_marked_static(intent: str) -> None:
    assert intent in _STATIC_TEMPLATE_INTENTS


def test_live_data_intents_are_not_marked_static() -> None:
    for intent in (
        "collections",
        "single_bill_drilldown",
        "management_pack",
        "management_pack_drilldown",
        "delivery_context",
        "cosec_reminders",
        "manual_journal",
        "time_log",
        "finance_ops_action_plan",
    ):
        assert intent not in _STATIC_TEMPLATE_INTENTS


# ---------------------------------------------------------------------------
# AR reconciliation (P002 / P025 / P027)
# ---------------------------------------------------------------------------


def _invoice(
    number: str, currency: str, balance: str, state: str, days_overdue: int | None
) -> dict:
    due = (
        (date.today() - timedelta(days=days_overdue)).isoformat()
        if days_overdue is not None
        else None
    )
    return {
        "invoice_number": number,
        "currency": currency,
        "balance_due": balance,
        "invoice_state": state,
        "payment_status": "paid" if state == "paid" else "unpaid",
        "due_date": due,
    }


def _a2_invoices() -> list[dict]:
    """Mirror of the A2 owner tenant: 4 customers overdue + draft + paid."""
    return [
        _invoice("INV-0017", "USD", "1250.0", "overdue", 697),
        _invoice("INV-0016", "USD", "1250.0", "overdue", 697),
        _invoice("INV-0018", "USD", "990.0", "overdue", 696),
        _invoice("INV-1001", "GBP", "9000.0", "overdue", 177),
        _invoice("INV-1002", "GBP", "4500.0", "overdue", 141),
        _invoice("INV-0015", "USD", "12345.67", "draft", None),
        _invoice("INV-1003", "USD", "0.0", "paid", 0),
    ]


def test_receivable_rollup_excludes_drafts_and_matches_overdue_view() -> None:
    rollup = receivable_rollup(_a2_invoices())
    # P027 reported USD 15,835.67 because the draft INV-0015 was summed in.
    assert dict(rollup["balances"]) == {"USD": 3490, "GBP": 13500}
    # P025's "USD 3,490 + GBP 13,500" is the same population as total AR.
    assert dict(rollup["overdue"]) == dict(rollup["balances"])
    assert rollup["receivable_invoice_count"] == 5
    assert rollup["draft_invoice_count"] == 1
    assert dict(rollup["draft_balances"]) == {"USD": Decimal("12345.67")}
    # P002's "13,500 over 90" is the GBP slice of the same over_90 bucket.
    assert dict(rollup["aging"]["over_90"]) == {"USD": 3490, "GBP": 13500}
    for bucket in ("0_30", "31_60", "61_90"):
        assert not rollup["aging"][bucket]


def test_not_yet_due_invoice_ages_into_first_bucket() -> None:
    invoices = [_invoice("INV-9", "GBP", "100.0", "current", -10)]
    assert dict(receivable_rollup(invoices)["aging"]["0_30"]) == {"GBP": 100}


def test_collections_totals_use_single_contract() -> None:
    service = O2CReadService(db=object(), tenant_id="t")  # type: ignore[arg-type]
    invoices = _a2_invoices()
    for invoice in invoices:
        invoice.setdefault("status", invoice["invoice_state"])
    totals: dict = service._totals(invoices, customers=[])  # type: ignore[assignment]
    balances = {c: Decimal(v) for c, v in totals["balances_by_currency"].items()}
    assert balances == {"GBP": Decimal("13500"), "USD": Decimal("3490")}
    assert totals["open_invoice_count"] == 5
    assert totals["draft_invoice_count"] == 1
    assert totals["overdue_balance_by_currency"] == totals["balances_by_currency"]
    assert "ar_contract" in totals


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["approver", "viewer"])
async def test_finance_ops_check_router_hands_off_to_broker_tool_for_every_role(
    role: str,
) -> None:
    """#606 V: the router never answers "finance ops check" itself or refuses it.

    It hands off to the Hermes runtime, which can only reach the data through
    the ``aethos.finance_ops.run_check`` BrokerTool. That tool's own floor
    (approver+) is the single authorization point, so approvers get the answer
    there and viewer/auditor/employee are refused there (ledger row: skipped).
    """

    class _RoleQuery(_MemberQuery):
        def execute(self) -> SimpleNamespace:
            return SimpleNamespace(data=[{"role": role}])

    class _RoleDb:
        def table(self, _name: str) -> _RoleQuery:
            return _RoleQuery()

    prompt = (
        "Run the finance ops check across billing, payments, collections and close for June 2026"
    )
    route = AtlasSemanticIntentRouter().classify(prompt)
    assert route is not None and route.intent == "finance_ops_check"
    assert "finance_ops_check" in responses._STATIC_TEMPLATE_INTENTS
    reply = await _answer(prompt, db=_RoleDb())
    if role == "approver":
        assert reply is None  # >= member write floor: handed off, never refused here
    else:
        # Never the static "Finance Ops check for ..." template: either a hand-off
        # (None) or the #614 write-gate refusal; the broker tool floor still applies.
        assert reply is None or "Finance Ops check for" not in reply.text

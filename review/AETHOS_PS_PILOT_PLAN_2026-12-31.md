# Aethos PS — Pilot Implementation Plan (aethos.ishirock.tech)

| | |
|---|---|
| Date | 2026-12-31 |
| Owner | Vishwa (orchestration) · Venk (approval) |
| Built on | `AETHOS_PS_PLATFORM_REVIEW_2026-12-18.md`, `AETHOS_PS_FUNCTIONAL_REVIEW_2026-12-18.md`, both implementation plans, `AETHOS_PS_DECISIONS_AND_DESIGN_REGISTER_2026-12-24.md`, `ISSUE_RECONCILIATION_2026-12-25.md` |
| Epic | #669 |
| Status | **Draft v1.** Team reviews (Vastu, Prahari, Aksha) and the Sthira/Dhruva live reviews feed v2 |

## 0. What this plan does

The two December plans cover the whole programme (FA–FL, WS-A–WS-H) and assumed **one builder, one issue at a time** (DEC-03, DEC-04). This plan does two things:

1. **Cuts a pilot gate** out of them: the smallest set of issues that must close before one real firm runs its books on `aethos.ishirock.tech`.
2. **Assigns that gate to the team**, in parallel lanes with clear owners, reviewers and exit evidence. This replaces DEC-03 ("I build") for the pilot scope; DEC-04's order still applies after the pilot.

Everything outside the gate stays in the existing plans and runs after go-live.

## 1. Current state (verified 2026-12-31)

| Item | Fact | Source |
|---|---|---|
| Live site | `https://aethos.ishirock.tech` → 200, served from this VPS (`srv1695814`, 76.13.208.106) via Traefik | curl, dig |
| Running build | `ead87c4` on api, worker, frontend, timesheet. **main is `44a50ae`**: the #631 fix (#656) and the review docs (#657) are not deployed | `docker ps`, `git log` |
| Compose | `/root/dev/aethos-ps/docker-compose.hostinger.yml`, project `aethos-ps`, network `aethos-ps-internal` | docker labels |
| Database used by the live API | **Cloud Supabase `glcljucaayeesvrsjths`** (Tokyo pooler). Not the VPS `supabase-aethos` stack. Answers FACT-1 | container env |
| Environment label | `ENVIRONMENT=production`, but DEC-07 calls this project dev/test. It currently holds seed and automated-test data (LIVE-05) | container env, review §11 |
| Rate limiting | `RATE_LIMIT_BACKEND=memory` (SEC-06, #503) | container env |
| Hermes | Dedicated host runtime `aethos-hermes-runtime.service` **active**, api_server 172.16.0.1:8643; the API reaches it via `hermes-proxy` | systemctl, env |
| Exposed ports (#655) | `supabase-pooler` 0.0.0.0:5432/6543, `supabase-kong` 0.0.0.0:8000/8443, n8n 0.0.0.0:32768. Still open | `docker ps` |
| Leftover disposable stack | `supabase_*_issue530_aksha_disposable` (5 containers) up 29 h. Should be torn down | `docker ps` |
| Migrations | Deploy does not apply them (LIVE-02). Fix in PR #658 (#625), CI green, not merged | gh |
| Hostinger API access for agents | None. Sthira has no MCP server configured | `hermes -p sthira mcp list` |
| Open issues | 128. 56 with no `agent:` label, 46 with no `priority:`, 22 with no `status:` | GitHub API |
| Stale open PRs | 9 for #530 green530 (#593, #597–#599, #601–#605) and 15 Dependabot PRs, including Angular 22 majors (#554–#561) that overlap the P0 Angular advisory #477 | gh |
| Stale Kanban | `t_0da709d2` (#530 demo fix, blocked, runtime now active) and `t_6996d368` (#606 reset requirements, blocked 433 h) | kanban |

## 2. Pilot definition (recommended defaults; owner to confirm, see §7)

- **One pilot firm, one tenant**, real data, on a **separate production Supabase project** (#668). The current project stays dev/test (DEC-07).
- **In scope:** clients and engagements (time-and-materials and capped T&M only); time entry and approval; invoice draft → approve → send (PDF and email) → payment (manual and Stripe card); vendor bill intake → approve → Pay Bills → settled; GL, manual journals, period lock, month-end close, standard reports; Nous chat for reads and Inbox-reviewed drafts.
- **Out of scope for the pilot:** fixed-fee, milestone and retainer billing (FB2); expense GL and reimbursement (FF); statutory tax returns (FG3); bank feeds (FL); platform-admin plane (WS-E); long-term agent memory (WS-D D4/D5); autonomy above L2.
- **Single currency preferred.** If the pilot firm bills or pays in foreign currency, FB6 (#638) and FB7 (#639) join the gate.

## 3. The pilot gate

Every row is a GitHub issue. **Lane** = who builds; **Review** = independent verdict required before merge or deploy.

### G0 — Environment and operations (Lane: Sthira, with Dhruva)

| Issue | Item | Build | Review | Exit evidence |
|---|---|---|---|---|
| #625 / PR #658 | Deploy applies migrations or fails | Sthira | Vastu | Deploy with a pending migration applies it; log attached |
| — | Deploy main HEAD (#631 fix) to the current env | Sthira | Aksha smoke | `BUILD_SHA` = main HEAD |
| #655 | Close 0.0.0.0 pooler/Kong/n8n ports (confirm owner of `supabase-aethos` first) | Sthira | Prahari | External port scan shows only 80/443/22 |
| #668 | Pilot production environment (decision, then provision) | Sthira + Dhruva | Vastu, Prahari | Prod `/health/ready` green, empty schema diff |
| #630 | Schema drift reconcile + diff gate | Dhruva | Vastu | Migrations-built schema = live schema |
| #666 | Backups, PITR, restore drill | Sthira + Dhruva | Aksha | Drill timings and row counts posted |
| #667 | Uptime, error tracking, alert delivery (free/OSS stack) | Sthira | Prahari | Three forced failures alert in < 5 min |
| #629 | API worker exit reason + restart alert | Sthira | — | Killed worker logs its reason |
| #634 | Tag and purge test tenants; no test runs against prod | Sthira | Aksha | No test tenant left after CI |
| (Kanban) | Hostinger API MCP for Sthira; tear down the disposable #530 stack | Sthira | — | MCP tools listed; containers gone |

### G1 — Security containment, WS-A (Lane: Karya + Sutra + Dhruva; Prahari reviews every item)

| Issue | Item | Build |
|---|---|---|
| #659 | A2 Hermes runtime lockdown (built-in toolsets off, aethos MCP only, scoped paths, pinned) | Sutra |
| #531 | A3 `store: false`; pass the last N turns from `chat_messages`; purge the host store | Karya |
| #660 | A4 PII masking at the Hermes adapter and broker | Karya |
| #661 | A5 nginx 404 on `/api/v1/atlas-tools/` | Sthira |
| #662 | A6 remove committed credentials; rotate accounts | Prahari |
| #663 | A7 migration 0124 privilege revokes | Dhruva |
| #664 | A8 privilege checks on documents, billing portal, escalate | Karya |
| #564 | A9 guides behind auth (DEC-31: all roles, filtered; recommended) | Rupa + Karya |
| #665 | A10 fail startup on empty secrets | Karya |
| #503 | Rate limit on chat and broker; `RATE_LIMIT_BACKEND=supabase` | Karya |
| #477 | Angular security advisories (decide 20.x patch vs 22 major; triage #554–#561) | Rupa |

**G1 exit:** the two-direction isolation probe passes on the host and through the API (tenant A cannot retrieve tenant B's chat, tool results or session tokens), and Prahari posts a PASS verdict.

### G2 — Tests that guard the product, FA (Lane: Aksha + Sthira)

| Issue | Item | Build |
|---|---|---|
| #619 | FA1 Playwright in CI against a real stack (dev project, queued runs, own tagged tenant) | Aksha + Sthira |
| #620 | FA2 `tests/api` in CI + missing domains | Aksha + Karya |
| #621 | FA3 real billing-arrangement tests (T&M and capped T&M must pass; others xfail with issue link) | Karya |
| #623 | FA5 golden-ledger property tests | Dhruva + Karya |
| #624 | FA6 skip count published and guarded | Aksha |
| #626, #627, #628 | FA7b/c/d (already `agent:karya`) | Karya |
| #632, #633 | FA7i action-less escalations, FA7k seed FX | Karya |

**G2 exit:** a PR that reintroduces the Pay Bills or public-invoice defect fails CI.

### G3 — Pilot-scope correctness (Lane: Karya backend, Rupa frontend, Dhruva migrations)

| Issue | Item | Build | Why it gates the pilot |
|---|---|---|---|
| #644 | FC1 engagement/project activation and edit | Karya + Rupa | Without it, new work cannot be billed (functional blocker 1) |
| #635 | FB1 invoice-line sources, billed-once | Karya + Dhruva | Prevents double billing (blocker 2) |
| #636 | FB3 draft endpoints must not write | Karya | Same path as FB1 |
| #631 | FA7h send requires approved (code merged) + reset | Karya | Reset applies to the dev tenant only; prod starts clean |
| #645 | FC2 Pay Bills confirm, cancel, resume | Rupa + Karya | No bill can reach paid today (blocker 6) |
| #649 | FC6 public invoice fields + thanks route | Rupa | Client sees blank totals today |
| #516 | FD2 invoice PDF and email (Resend) | Karya + Rupa | A firm must be able to send an invoice |
| #640, #641 | FB9a tax on net base; FB9b revenue account per line | Karya | Wrong tax and revenue posting |
| #643 | FB9d remove `update_rate_card` tool | Karya | Tool writes to a non-existent structure |
| #504, #500 | Posted-journal delete guard; period lock at API for invoices, bills, payments | Dhruva + Karya | Real books must be immutable once posted |
| #567 | FC4 Inbox: no silent no-ops; alerts acknowledge | Karya + Rupa | The Inbox is the control point for every Nous draft |
| #507 | Chat card "Edit" silently approves | Rupa | HITL control defect |
| #569 | Password recovery and emailed invites | Karya + Rupa | Pilot users must be able to join and recover access |
| #637 | FB4 refunds persist (if Stripe card payments in pilot) | Karya | Refund leaves an invoice paid with the ledger reversed |
| #95 | Stripe Connect client id placeholder (if card payments in pilot) | Sthira | Connect onboarding fails today |
| #638, #639 | FB6, FB7 FX (only if multi-currency) | Karya | AP and FX misstatement |

**Decisions these items wait on (register P1):** DEC-17 control accounts (FA7j), DEC-19 missing tax, DEC-22 Stripe clearing, DEC-28 ERP time approval, DEC-34 and DEC-37 roles and maker-checker, DEC-41 model provider (see §7).

### G4 — Pilot acceptance (Lane: Aksha; Nethra owns criteria)

1. Nethra writes the pilot PRD on the epic: persona list, in-scope flows, success metrics, support model, exit criteria.
2. Aksha builds the pilot acceptance suite: every in-scope flow as a Playwright spec with no mocked calls, plus the Nous prompts for those flows. Repurpose #606 (QA gate) for this; retire its all-tenant reset scope.
3. Run on the production environment against a fresh pilot tenant, then delete that tenant and provision the real one.
4. Detection queries D1–D10 (functional plan §15) return nothing after the acceptance run.
5. Go/no-go: Vishwa compiles the evidence; Venk approves.

## 4. Waves and dependencies

```
Wave 0 (now)        read-only reviews: Sthira (deploy, Hostinger MCP, DB ops), Dhruva (live DB §9 + drift),
                    Nethra (pilot PRD), Vastu/Prahari/Aksha (this plan)
                    quick wins: merge #658 → deploy main; #661 A5; #662 A6; #655 ports; teardown disposable stack
Wave 1              G1 WS-A (rest) ─┐
                    G0 #668 env, #666, #667, #630 ─┼─► isolation probe + Prahari PASS
                    G2 FA1/FA2/FA6 ─┘
Wave 2              G3 pilot correctness (needs G2 CI live so fixes stay fixed)
                    #644 → #635/#636 → #516; #645, #649 in parallel (Rupa); #504/#500 (Dhruva)
Wave 3              G4 acceptance on prod env → go/no-go → onboard pilot firm
Wave 4 (post-pilot) remaining FB/FC, WS-B, WS-C, WS-D, WS-E, WS-F per DEC-04 order
```

Hard rules:
- **No real firm data before G0 #668, G1 exit, #666 drill and Prahari PASS.** (Restates the review's own rule: WS-A must be complete before real tenant data.)
- Issues that share files or an API contract run in sequence: #644 → #635 → #636 → #516 (invoices service); #504 → #500 (journal guards).
- Every deploy goes through Sthira; every deploy card checks `BUILD_SHA` = main HEAD. Do not merge test-only PRs mid-deploy.
- Every reviewer posts a verdict (approve / request changes). A completed FAIL review is not approval.

## 5. Team routing

| Member | Pilot responsibility |
|---|---|
| **Sthira** | G0 owner: deploys, Hostinger MCP, env #668, ports, backups, monitoring, CI stack for FA1 |
| **Dhruva** | Live DB checks, A7, drift #630, journal guards #504, migrations for FB1, backup drill with Sthira |
| **Karya** | Backend for G1 and G3 |
| **Rupa** | Frontend for G3 (FC2, FC6, FC1 UI, #507, #564 UI, invites UI), Angular #477 |
| **Sutra** | Hermes runtime lockdown #659; Langfuse tracing for Hermes turns (#610/#532) after the gate |
| **Prahari** | Reviewer of record for all G1 items and #655/#668; implements #662 |
| **Aksha** | G2 CI test gates; G4 acceptance suite; triages the issues stuck in `status:in-qa` (#353–#357, #365, #530, #550, #595) |
| **Nethra** | Pilot PRD and owner questions on the epic |
| **Vastu** | Architecture review of this plan, #658, #668 and the FB1 data model |
| **Vakya** | Prompt-library updates for in-scope flows; eval cases for G4 |
| **Chitra** | Only if the pilot needs UX changes beyond the listed fixes |

## 6. Issue hygiene applied 2026-12-31

- Filed the missing WS-A items: #659 (A2), #660 (A4), #661 (A5), #662 (A6), #663 (A7), #664 (A8), #665 (A10).
- Filed pilot ops items: #666 (backups), #667 (monitoring), #668 (pilot environment).
- Added `agent:sutra` label (Sutra had none).
- Gate issues get `priority:P0` (G0, G1) or `priority:P1` (G2, G3) and an `agent:` label. Non-gate review issues get `priority:P2`. Every open issue gets a `status:` label (default `status:triage`).
- Still owner-only or later: old umbrella epics #278, #368, #572, #573, #574 (recommend closing as superseded by this epic and the December plans); 9 stale green530 PRs (recommend closing; #530's runtime is live via the host service); #95 needs the deployed env checked.

## 7. Decisions needed from Venk

| # | Decision | Recommendation | Blocks |
|---|---|---|---|
| P-1 | Pilot data: one real firm, or demo data only | One real firm, single tenant | Whole gate. Demo-only would drop #668 and #666 from the gate |
| P-2 | Pilot environment (#668) | New Supabase project for production; current project stays dev/test (keeps DEC-07) | G0, G4 |
| P-3 | Pilot scope | §2 defaults (T&M + capped T&M, AP, GL/close, Nous reads and drafts) | G3 list |
| P-4 | Model provider for real data (DEC-41) | Paid models with no-training, no-retention terms before any real data; free chain stays on dev | G1 exit |
| P-5 | Team builds in parallel lanes (replaces DEC-03 for the pilot) | Yes | Wave 1 start |
| P-6 | Card payments (Stripe Connect) in the pilot | Yes if the firm wants card collection; otherwise bank-transfer PDF only (DEC-29) | #95, #637 |
| P-7 | Target pilot date | Set after the Wave 0 reviews give sizing | Calendar |

---

⚠ DRAFT ONLY — Requires review and approval before use.

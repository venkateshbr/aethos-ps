# Aethos PS — Pilot Implementation Plan (aethos.ishirock.tech)

| | |
|---|---|
| Version | **v2.1, 2027-01-02.** Owner override: the pilot is a controlled test-data pilot; DEC-41 decided for the pilot (see §1, §2). v2 (2027-01-01) folded in owner decisions and the Vastu, Prahari and Aksha reviews |
| Owner | Vishwa (orchestration) · Venk (approval) |
| Epic | #669 |
| Built on | `AETHOS_PS_PLATFORM_REVIEW_2026-12-18.md`, `AETHOS_PS_FUNCTIONAL_REVIEW_2026-12-18.md`, both implementation plans, `AETHOS_PS_DECISIONS_AND_DESIGN_REGISTER_2026-12-24.md`, `ISSUE_RECONCILIATION_2026-12-25.md`, W0 findings on #669 (Sthira, Dhruva, Nethra, Prahari, Aksha) |

## 0. Purpose

The December plans cover the whole programme (FA–FL, WS-A–WS-H). This plan cuts the **pilot gate**: everything that must be proved before **one real firm** runs its books on `aethos.ishirock.tech`. It assigns that gate to the team in dependency order with named owners, reviewers and exit evidence. Everything outside the gate stays in the December plans and runs after go-live.

## 1. Owner decisions (2027-01-01)

| # | Decision | Chosen | Consequence for the gate |
|---|---|---|---|
| P-1 | Pilot data | **Revised 2027-01-02: controlled pilot with test data only, no real firm data.** Production with real data follows only after the pilot is functionally signed off | Two phases, §2 |
| P-2 | Environment (#668) | **Promote the current Supabase project (`glcljucaayeesvrsjths`) to production** | Adds the promotion and purge attestation (G0.3). Reviewers recommended a new project; this plan makes promotion demonstrably safe instead |
| P-3 | Payments | **Stripe card payments on** | Adds #371, #502, #506, #514, #95, #637, #679 |
| P-4 | Nous AI | **On, including AI PDF/image extraction** | Adds #498, #681, #683, #684, #507, #659, #531, #660 |
| P-5 | Billing scope | **T&M plus capped T&M; two named approvers** | Adds #675 (cap headroom) and #672 (maker-checker; DEC-37 resolved as (a) for the pilot) |
| P-6 | Team builds in parallel lanes | **Approved** (Venk asked for a team implementation plan). Pilot-scope exception to DEC-03 and DEC-04 only; both stand for the wider programme | §5 ordering |
| P-7 | Model provider (DEC-41) | **Decided for the pilot, 2027-01-02: option (a).** Nous stays on the ChatGPT subscription (openai-codex); the API's free-first chain stays. Venk overrides Prahari's provider requirement because the pilot uses test data only and is not production. **Must be re-decided before the production phase** | #683 moves from the pilot gate to the production gate |

Out of scope for the pilot: fixed-fee, milestone and retainer billing; expense GL and reimbursement (FF); statutory tax returns (FG3); bank feeds (FL); platform-admin plane (WS-E); long-term agent memory (WS-D D4/D5); autonomy above L2; multi-currency (unless the firm needs it, which adds #638 and #639).

## 2. Phases and hold rule

**Phase 1: Controlled pilot (test data).** Runs on `aethos.ishirock.tech` with synthetic test tenants only. Gates G0–G4 apply, **except #683** (provider allowlist), which moves to phase 2 under the DEC-41 override. The pilot ends with a **functional sign-off** by Venk (G4 acceptance by Aksha, PRD criteria by Nethra).

Phase 1 rule: **no real firm or personal data** goes into the pilot, whether imports, uploads, invites of real firm staff, prompts or extraction. Test documents must be synthetic. Anyone loading pilot data is told this in writing, because the pilot's model chain (ChatGPT subscription; OpenRouter free models first) is not approved for real data.

**Phase 2: Production (real data).** Nothing deploys to production with real data until all of:

1. Phase 1 functional sign-off by Venk.
2. DEC-41 re-decided and #683 implemented for every model path (Hermes, basic runtime, extraction, workers).
3. G0–G4 evidence re-run on the production release and environment; Aksha acceptance.
4. Prahari signs the **exact** release SHA and image digests, environment, config and scope.
5. Venk gives the admission go (G5).

Any change to build, schema, auth, routing or model provider after sign-off reruns the affected evidence.

## 3. Verified state (2026-12-31 to 2027-01-01)

| Item | Fact | Source |
|---|---|---|
| Live build | `ead87c4` on api, worker, frontend and timesheet; main `44a50ae` | docker, git |
| Database | Cloud Supabase `glcljucaayeesvrsjths`, 1 tenant (seed and test data only, LIVE-05) | container env, Sthira |
| Migrations | The DB records 99 versions through 0103 but contains DDL from later migrations; 118 files in the repo; confirmed drift (`billing_run_id`, `approved_at`) | Dhruva #630, Sthira #669 |
| RLS | All 82 public tables have RLS enabled; none uses FORCE RLS | Dhruva |
| Privileges | Migration 0124 (A7, #663) needs an acceptance-test correction. **#658 also claims version 0124** | Dhruva #663, Vastu |
| Exposed ports | Pooler 5432/6543, Kong 8000/8443, n8n 32768 on 0.0.0.0 (#655) | docker |
| Backups and PITR | Not verifiable from the server; needs a Supabase dashboard check | Sthira #666 |
| Hermes | `aethos-hermes-runtime.service` active (172.16.0.1:8643); demo design with memory and self-written skills | systemctl, #530 |
| Hostinger API | Token added; Sthira's read-only connector review in progress | t_15026e3d |
| Disposable #530 test stack | Containers removed 2027-01-01; 2 volumes and the `issue530_aksha_loopback` network kept | Vishwa |

## 4. The pilot gate

**Build** = implementer. **Review** = independent verdict before merge or deploy. Prahari reviews every row marked 🔒.

### G0 — Environment, migrations and operations (Lane: Sthira; migration owner: Dhruva)

| Step | Issue | Item | Build | Review |
|---|---|---|---|---|
| G0.1 | #630 | **First:** read-only schema inventory; reconciliation migration; verified, target-specific baseline that covers the known drift | Dhruva | Vastu |
| G0.2 | #625 / PR #658 | Corrected applier: atomic baseline and checkpoints, verified target, release receipt tied to the exact deployment (Vastu's requested changes). Dhruva assigns distinct, ordered migration versions for #658, #663, #674 and every G3 migration **before** any merge | Sthira | Vastu, Prahari 🔒 (migrator privileges) |
| G0.3 | #668 | **Promotion of the current project to production** (checklist below) | Sthira + Dhruva | Prahari 🔒, Vastu |
| G0.4 | #655 | Close public pooler, Kong and n8n ports | Sthira | Prahari 🔒 |
| G0.5 | #666 | Agreed RPO/RTO; PITR on; isolated DB + Storage restore drill with app tie-out | Sthira + Dhruva | Aksha |
| G0.6 | #667, #629 | Uptime, error tracking and alerts (free/OSS); worker exit reason | Sthira | Prahari |
| G0.7 | #634 | Test tenants tagged; no CI or test runs against production | Sthira | Aksha |
| G0.8 | — | Release pinning: every deploy names a release SHA and image digests (not "main HEAD"); rollback rehearsed | Sthira | Vastu |
| G0.9 | (card) | Hostinger API connector for Sthira: an operator convenience, not a pilot dependency | Sthira | — |

**G0.3 promotion checklist** (this replaces "new project"; every line needs evidence on #668):
1. Backup and PITR confirmed **before** any purge (G0.5 first).
2. Schema reconciled (G0.1) and the applier proven (G0.2).
3. Purge every test artefact: Auth users and sessions, tenant rows, queue jobs, storage objects, webhooks, logs. Dhruva posts a row-count attestation per table showing zero non-system rows.
4. Rotate every key: JWT signing keys (asymmetric), anon and service-role keys, DB password, storage keys, webhook secrets. Revoke every old CI, test and agent credential.
5. Create a **new dev/test Supabase project** for CI (FA1/FA2), Playwright and demos. Dev credentials and runners must not be able to reach production.
6. Separate Compose project and routing for any dev hostname, including timesheet; separate workers and queues, integration credentials, and Hermes home and provider credentials.
7. Verify target identity for the API, worker and migrator against production.
8. Once real writes begin, traffic never fails back onto a dev database. Rehearse route failback separately from DB recovery.
9. ADR for DS-26 (environments and CI), approved by Vastu.

### G1 — Security containment (Lane: Karya, Sutra, Dhruva, Rupa; all 🔒)

| Issue | Item | Build |
|---|---|---|
| #659, #531, #660, #661 | **One tested Hermes boundary:** A2 runtime lockdown (pinned; no host memory, search, skill authoring or generic tools; approved MCP tool names only; read-only versioned skills; purge old profile state), A3 `store:false` with Aethos-owned turn context, A4 masking, A5 nginx block. Hermes stays dark for real data until all four pass together | Sutra (#659), Karya (#531, #660), Sthira (#661) |
| #683 | **Phase 2 only (DEC-41 override 2027-01-02).** Approved provider allowlist for all real-data model calls; no free fallback | Sutra + Karya |
| #498, #681 | Scanned-document masking; upload hardening (caps, validation, malware scan, private storage) | Karya + Sthira |
| #684, #536, #615 | Bounded Nous: one authorization model, turn-bound tool sessions, injection defences, drafts only | Sutra + Karya |
| #662 | Remove committed credentials; rotate | Prahari |
| #663 | A7 privilege revokes (with the corrected acceptance test) | Dhruva |
| #664, #673 | A8 privilege checks; B1 journal, period and close privileges | Karya |
| #671, #665, #569 | B5 auth hardening, fail on empty secrets, invites and recovery (no plaintext password or link), signup off, MFA | Karya (+ Rupa for UI) |
| #378, #505 | Tenant membership and employee firewall (pilot slice: API + RLS + storage + tools); tenant filters in service-role queries | Karya + Dhruva |
| #564, #680, #477 | Guides behind auth; CSP, headers and token storage; Angular advisories | Rupa (+ Sthira, Karya) |
| #503, #682 | Distributed rate limits (chat, broker, auth, uploads, public links); CSV formula neutralisation | Karya |

**G1 exit:** Prahari's two-direction isolation contract on #669 passes on host and API (tenant A↔B, same-tenant different user and role, stale and revoked grants), plus a signed-in approved-provider Hermes read and a reviewed draft in the same traced turn.

### G2 — Test gates in CI (Lane: Aksha + Sthira; against the **dev** project from G0.3 step 5)

| Issue | Item | Build |
|---|---|---|
| #619 | FA1 Playwright against a real dev stack, queued runs, tagged tenants; only after dev-project migration and fixture safety are proved | Aksha + Sthira |
| #620 | FA2 API tests in CI | Aksha + Karya |
| #621 | FA3 real billing-arrangement tests (T&M and capped T&M must pass) | Karya |
| #623 | FA5 golden-ledger property tests | Dhruva + Karya |
| #624 | FA6 skip count guarded | Aksha |
| #626, #627, #628, #632, #633 | FA7b/c/d/i/k | Karya |

**G2 exit:** every applicable required check (API, browser, billing, golden-ledger invariants, authorization matrix) is mandatory on main. Proof: a PR that reintroduces a known defect fails.

### G3 — Pilot-scope correctness (Lanes: Karya backend, Rupa frontend, Dhruva SQL)

| Issue | Item | Build |
|---|---|---|
| #644 | FC1 engagement/project activation and edit | Karya + Rupa |
| #635 | FB1 invoice-line sources; billed-once; atomic claim; previews do not reserve | Karya + Dhruva |
| #636 | FB3 draft endpoints do not write | Karya |
| #675 | FB2 capped-T&M headroom | Karya + Dhruva |
| #516, #649 | Invoice PDF + Resend email; public invoice DTO; thanks route; revocable, expiring public links. **One owner** across both: Karya (API/PDF), Rupa (UI) | Karya + Rupa |
| #631 | Send requires approved (merged; dev-tenant reset only) | Karya |
| #640, #641, #643 | Tax on net base; revenue account per line; remove `update_rate_card` tool | Karya |
| #504, #674, #500 | Posted-record immutability in the DB (C1) → period lock in DB and API (409 before side effects, race-safe) | Dhruva → Karya |
| #676 | FB5 one journal per business event (idempotent, atomic) | Karya + Dhruva |
| #678 | FE1 ledger aggregation in SQL (no page truncation) | Dhruva + Karya |
| #677 | FB8 accruals/revaluation: **recommend OFF for the pilot** | Karya |
| #517 | Void and credit notes (the approved correction path) | Karya + Rupa |
| #645, #377, #672 | Pay Bills confirm/cancel/resume; atomic batches, no double settlement; two-approver maker-checker | Rupa + Karya |
| #371, #502, #506, #637, #679, #95, #514 | Stripe: amount-aware settlement, idempotency keys, Connect state nonce, refunds, clearing account and payout reconciliation, Connect client id, live publishable key | Karya (+ Sthira for #95, #514 config) |
| #567, #507 | Inbox: no silent no-ops; chat Edit does not approve | Karya + Rupa |
| #648 | Collections email bound to the verified billing recipient and open balance (SEC-04); otherwise collections off | Karya |
| #508 | Money arithmetic without floating point in the UI | Rupa |

Still-open accounting policy decisions that G3 waits on (accountant review): DEC-17 control accounts (FA7j), DEC-19 missing tax, DEC-22 is resolved as (a) for #679, DEC-28 ERP time approval, DEC-34 roles. Nethra raises these with Venk on #669.

### G4 — Acceptance (Lane: Aksha; criteria: Nethra)

1. The pilot PRD (Nethra, #669) is frozen before G3 starts, with AC-01 to AC-06.
2. Full no-mock acceptance runs on a **disposable, production-equivalent stack** (same release digests and config, test provider accounts, Stripe test mode, approved model provider), with explicit teardown. Aksha's outline on #606 has 13 spec and prompt pairs.
3. Detection queries D1–D10 have **expected results per query** (D7 inventory/FX, D8 counts and D9 status counts deliberately return rows), proved with known outcomes and fault injection, not an empty tenant.
4. On production: only an authorised, bounded, read-only smoke of the exact release and target. No routine CI and no external financial effects.

### G5 — Admission (Venk)

Evidence pack compiled by Vishwa: G0–G4 PASS with an assessor and receipt per row; Prahari release sign-off; firm authorisation; onboarding and opening-balance tie-out procedure (greenfield firm or accountant-approved migration); data retention, export and exit (#522 minimum); incident and on-call owner within Singapore weekday hours. Venk approves, then the real tenant is provisioned.

## 5. Order and dependencies

Single ordered list. Items on the same line can run in parallel. Arrows are hard dependencies.

```
W1  #630 inventory ─► migration versions assigned (Dhruva) ─► #658 fixed ─► first migration-enabled deploy (pinned SHA)
    #655 · #662 · #661 · #666 PITR/backup check · #667
    #659 + #531 + #660 (one Hermes boundary) · #671/#665 · #664/#673 · #663 · #680 · #477
W2  G0.3 promotion (needs #666 backup, #630, #658) ─► new dev project ─► #619/#620 CI on dev
    #378/#505 · #681/#498 · #684/#536/#615 · #503/#682 · #569 · #564
    G1 isolation probe + Prahari containment PASS
W3  #644 ─► #635 ─► #636 ─► #675 ─► #516/#649
    #504 ─► #674 ─► #500 ─► #676 ─► (#640, #641) and #645/#377/#672 final integration
    #678 · #677 · #517 · #567/#507 · #648 · #643 · #508
    Stripe chain: #502 ─► #371 ─► #679 ─► #637 ; #95/#514 config
W4  G4 disposable acceptance ─► prod read-only smoke ─► Prahari release sign-off ─► G5 Venk admission
W5  phase 2 production: DEC-41 re-decided ─► #683 ─► production re-run of G0–G4 ─► Prahari sign-off ─► G5
W6  post-launch: remaining FB/FC, WS-B/C/D/E/F per DEC-04
```

**Shared files and contracts: one owner, serial merges**
- Invoices service and OpenAPI: #644 → #635 → #636 → #675 → #516 (owner Karya). Freeze the generated API contract (FA4 #622) before Rupa builds against it.
- Journal and posting layer: #504 → #674 → #500 → #676 (SQL owner Dhruva, service owner Karya). #640, #641, #645 and #679 integrate only after #500 and #676 are stable.
- Broker and Hermes adapter: #659, #531, #660, #684 and #615 land as one reviewed stack (owner Sutra; Karya for adapter code).
- Migrations: Dhruva owns version numbers and ordering for every migration in the gate.
- Public invoice surface (`/p/:token`, DTO, PDF authorisation): #516 and #649 share one owner.

**Capacity.** Karya is on about 35 of the gate items. The plan moves SQL to Dhruva, agent-runtime work to Sutra and config to Sthira, but Karya remains the critical path. Expect W3 to be the longest wave. Nethra and Vishwa re-size after W1 to set a pilot date.

## 6. Team routing

| Member | Pilot responsibility |
|---|---|
| **Sthira** | G0 lane: applier fix, promotion execution, ports, backups, monitoring, release pinning, CI infra, #661, #95/#514 config |
| **Dhruva** | Migration owner; #630, #663, #674, #504, FE1, FB5 SQL, promotion purge attestation |
| **Karya** | Backend for G1 and G3 (critical path) |
| **Rupa** | Frontend for G1 and G3; #680, #564, #477, #645, #649, #508 |
| **Sutra** | Hermes boundary #659, provider policy #683, bounded Nous #684 |
| **Prahari** | Reviewer of record for every 🔒 row; #662; release sign-off |
| **Aksha** | G2 CI gates; G4 acceptance; `status:in-qa` triage (done in W0) |
| **Nethra** | PRD freeze, accounting policy questions, firm onboarding requirements |
| **Vastu** | Architecture reviews: #658, #668/DS-26 ADR, FB1/C1 data model, Hermes boundary |
| **Vakya** | Prompt library and eval cases for in-scope Nous flows |

Every reviewer posts a verdict. A completed FAIL review is not approval. Every deploy is done by Sthira against a pinned release.

## 7. Issues added for v2 (2027-01-01)

#671 B5 auth · #672 B2 maker-checker · #673 B1 privileges · #674 C1 DB immutability · #675 FB2 capped T&M · #676 FB5 journals · #677 FB8 accruals · #678 FE1 SQL aggregation · #679 Stripe clearing · #680 web hardening · #681 upload hardening · #682 CSV formulas · #683 provider allowlist · #684 bounded Nous.
Brought into the gate from the backlog: #371, #377, #378, #498, #502, #505, #506, #508, #514, #517, #536, #615, #648.

---

⚠ DRAFT ONLY — Requires review and approval before use.

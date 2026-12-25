# Aethos PS — Decisions and Design Register

**Date:** 2026-12-24 · **Covers both plans:** `AETHOS_PS_IMPLEMENTATION_PLAN_2026-12-18.md` (security plan: WS-A to WS-H) and `AETHOS_PS_FUNCTIONAL_IMPLEMENTATION_PLAN_2026-12-18.md` (functional plan: FA to FL)

This register lists everything that must be settled before the two plans can be implemented item by item:

- **Part 1 — Decisions** (46). Each has options, my recommendation and the work it blocks. These are yours (or the Founder's) to make.
- **Part 2 — Facts to confirm** (6). Things I could not read. Someone with access needs to look them up.
- **Part 3 — Design work** (27 specifications). I can draft all of them; each lists the decisions it waits on.
- **Part 4 — Where the two plans overlap or conflict** (17), with the resolution I propose.
- **Part 5 — What happens after you answer.**

**How to answer.** Reply in chat with the IDs, for example "accept all recommendations except DEC-12 (a) and DEC-31 (b)". Anything you do not mention I will treat as undecided, not as accepted.

The accounting and tax items (DEC-11 to DEC-22) are policy choices. My recommendations are information for review by a qualified accountant, not advice.

---

## Decision log

Answers given in chat. Everything not listed here is still open.

| ID | Decided | Answer | What it changes |
|---|---|---|---|
| — | 2026-12-18 | Hermes stays the default runtime | Security plan A1 |
| DEC-01 | 2026-12-24 | You approve ADRs and plans | Every ADR comes to you |
| DEC-02 | 2026-12-24 | Create the issues in GitHub directly | No draft-file review step. **Blocked today:** this session is not permitted to run `gh`; see the issue file in this folder |
| DEC-03 | 2026-12-24 | I build | One track, one issue and one PR at a time, you review each PR |
| DEC-04 | 2026-12-24 | Functional plan first, security plan after | Order is FA → FB → FC → FD/FE → then WS-A onward. Security containment (WS-A) must still be finished before any real tenant data is loaded |
| DEC-07 | 2026-12-24 | The current environment (the Supabase project in `.env` and the Hostinger deployment) is dev and test. Production is decided later | The "production" findings (LIVE-01 to LIVE-12) are dev findings. FACT-1 no longer blocks. A production environment becomes a launch prerequisite, not a week-1 item |
| DEC-08 | 2026-12-24 | CI tests run against the same Supabase project as `.env` | CI needs that project's keys as GitHub secrets. Every test run creates its own tagged tenant and deletes it afterwards; a purge script clears leftovers. Two CI runs at once can collide, so runs are queued |
| DEC-09 | 2026-12-24 | Reset the pilot tenant | Done as part of FA7h. I will show the exact reset script and ask before running it |
| DEC-41 | 2026-12-24 | Deferred. Use free models as much as possible | FA7c keeps the free-first chain: an empty or unparseable reply moves to the next model; extraction is not pinned to the paid model. To be decided before real tenant data is sent to any model |

### GitHub issues created 2026-12-24

36 issues in `venkateshbr/aethos-ps`, created in plan order by `review/create_issues_phase_0-2.sh` (do not run it again). Numbers are mapped from creation order.

| Plan item | Issue | Plan item | Issue | Plan item | Issue |
|---|---|---|---|---|---|
| FA1 | #619 | FA7h | #631 | FB9b | #641 |
| FA2 | #620 | FA7i | #632 | FB9c | #642 |
| FA3 | #621 | FA7k | #633 | FB9d | #643 |
| FA4 | #622 | FA7l | #634 | FC1 | #644 |
| FA5 | #623 | FB1 | #635 | FC2 | #645 |
| FA6 | #624 | FB3 | #636 | FC3 | #566 (was #646) |
| FA7a | #625 | FB4 | #637 | FC4 | #567 (was #647) |
| FA7b | #626 | FB6 | #638 | FC5 | #648 |
| FA7c | #627 | FB7 | #639 | FC6 | #649 |
| FA7d | #628 | FB9a | #640 | FC8 | #650 |
| FA7e | #629 | | | FC9 | #651 |
| FA7g | #630 | | | FC10 | #652 |
| | | | | FC11 | #653 |
| | | | | FC12 | #654 |

Not yet created (waiting on decisions): FA7j, FB2, FB5, FB8, FB9 over-payment and Stripe clearing, FC7, FC13.

**Check against the open issue list (2026-12-24).** #644 (FC1), #651 (FC9) and #653 (FC11), the three filed as `type:feature`, are not in the open list; state to be confirmed.
**Resolved 2026-12-25.** `.github/workflows/feature-role-guard.yml` auto-closes any `type:feature` issue without an `agent:vishwa`/`agent:vastu`/`agent:netra` label, and the creation script added none. All three were relabelled `agent:vishwa` and reopened. Any future `type:feature` issue must carry one of those labels at creation.

Duplicates among the new issues:

| New | Existing | Action |
|---|---|---|
| #646 FC3 | #566 expense draft approves but creates nothing | Same defect. **Done 2026-12-24:** #646 closed, scope added to #566 |
| #647 FC4 | #567 13 Inbox kinds have no materialiser | Same defect. **Done 2026-12-24:** #647 closed, scope added to #567 |

Partial overlaps (keep both, cross-reference): #619 and #624 with #511 and #373; #631 with #606; #637 with #371; #638 and #645 with #377; #639 with #506; #649 with #516 (thanks page); #632 with #567; #634 with #514.

Existing issues that already cover later plan items (use these, do not create new ones):

| Plan item | Existing issue | Plan item | Existing issue |
|---|---|---|---|
| FC7 billing runs screen | #515 | FK4 intelligence agent, dead code | #499, #571 |
| FD1 company profile, settings tabs | #513 | FK5 autonomy and learning loop | #496, #497, #533, #534 |
| FD2 invoice PDF and email | #516 | FK6 chat tools | #359, #363, #353–#357 |
| FD3 void and credit notes | #517 | FK7 entity resolver | #613, #565 |
| FD4 client statements | #526 | FL1, FL3 bank reconciliation and feeds | #410 |
| FF expenses | #518 | FL2 cash forecast | #413 |
| FH1 payment allocations | #371 | FH4 payment files | #404, #412 |
| FI2 onboarding | #519, #375 | A1 Hermes default | #530 |
| FI3 imports | #521 | A3 Hermes memory | #531 |
| FI4 password reset, invites, switcher | #569, #520, #509 | A9 guides without sign-in | #564 |
| FI6 notifications | #524 | C1 period lock and delete guard | #500, #504 |
| FI8 lists and responsive | #510 | C3 roles and employee firewall | #378, #615 |
| FI9 money input | #508 | C5 tenant filters | #505 |
| FI10 export and erasure | #522 | D7 rate limits | #503, #536 |
| WS-E platform admin | #523 | D8 Hermes traces | #532, #610 |

---

## Part 1 — Decisions

**Gate** shows the latest point at which the decision is needed: **Now** = before any work starts; **P1** = before functional phase 1 (wrong money) or security WS-B/WS-C; **P3** = before phase 3; **Later** = phase 4 onward.

### 1A. Process, people and order

| ID | Decision | Options | Recommendation | Blocks | Gate |
|---|---|---|---|---|---|
| DEC-01 | Who approves architecture decisions (ADRs) and plans. The project rules name a Founder. | (a) You approve; (b) someone else does | Tell me who; I will route every ADR to that person | All items marked ADR | Now |
| DEC-02 | How GitHub issues get created. The rules require one per change and restrict who may create feature issues. | (a) I draft an issue list as a file, you review, then I create them with `gh`; (b) I draft, your team creates | (a) | Everything | Now |
| DEC-03 | Team size and who builds | (a) I implement item by item with you reviewing each PR; (b) your engineers build from the specs; (c) mixed | State the number of parallel tracks; the merged sequence depends on it | Merged sequence (DS-27) | Now |
| DEC-04 | Order between the two plans | (a) Security containment (WS-A) first, then functional phases 0–2, then the rest interleaved; (b) functional first | (a). WS-A is one week and closes live exposures | Merged sequence | Now |
| DEC-05 | First launch market and target date | Any of US, UK, SG, IN, AU | Pick one market for a first paying tenant; it sets the order of tax, fiscal calendar and payment-file work | DS-07, DS-08, DS-10 | P3 |
| DEC-06 | Evidence needed to close an item | (a) As in the plans: real-stack API test plus a Playwright spec for anything with a screen; (b) lighter | (a) | Definition of done | Now |

### 1B. Environments and data

| ID | Decision | Options | Recommendation | Blocks | Gate |
|---|---|---|---|---|---|
| DEC-07 | Separate production from development and tests (security #8, FA7f, FA7l) | (a) New Supabase project for production, keep the current one for dev; (b) new project for dev and tests, keep the current one as production | (b). The current project is already what the server appears to use; moving dev and tests is lower risk | All testing | Now |
| DEC-08 | Where CI tests run (FA1, FA2) | (a) Supabase local inside the CI job; (b) a dedicated hosted test project | (a) for CI; the hosted project from DEC-07 for manual testing | FA1–FA6 | Now |
| DEC-09 | Existing pilot tenant data (functional #8) | (a) Reset the tenant; (b) repair with journals | (a). The trace showed only seed and test records | FA7h, FA7j | Now |
| DEC-10 | Remove the committed test-account files from git history (A6) | (a) Rotate the accounts and delete the files going forward; (b) also rewrite history, which needs a force push and fresh clones for everyone | (a) now; (b) only if the accounts cannot be rotated | A6 | Now |

### 1C. Accounting policy (for qualified review)

| ID | Decision | Options | Recommendation | Blocks | Gate |
|---|---|---|---|---|---|
| DEC-11 | Revenue recognition for fixed-fee and milestone work (functional #1) | (a) Recognise at invoice for everything; (b) by schedule with deferred revenue | (a) by default; (b) for engagements flagged at setup | FB8, DS-02 | P1 |
| DEC-12 | Retainers (functional #2) | (a) Prepaid deposit held as a liability and drawn down; (b) monthly fixed fee only | (a) | FB2, DS-01 | P1 |
| DEC-13 | Fixed fee with no instalment schedule | (a) Refuse to draft and ask for a schedule; (b) bill the full fee once | (a) | FB2 | P1 |
| DEC-14 | Capped T&M overflow | (a) Propose a write-down line at invoice approval; (b) carry the hours forward unbilled | (a), with a reason recorded | FB2, FB3 | P1 |
| DEC-15 | Cap scope | (a) Per engagement; (b) per period; (c) either, set on the engagement | (c) | FB2 | P1 |
| DEC-16 | Journal numbers (FB5) | (a) Gapless sequence per tenant; (b) per tenant per fiscal year | (b). India needs a series per financial year | FB5, DS-03 | P1 |
| DEC-17 | Direct postings to control accounts (FA7j) | (a) Block unless the line carries a client or vendor and a document; (b) block always | (a) | FA7j | P1 |
| DEC-18 | Period lock meaning (FG1) | (a) Locking a period locks all earlier ones; (b) each period independent | (a), plus a soft-close state and one adjustment period per year | FG1, C1, DS-07 | P3 |
| DEC-19 | Tax missing on a taxable line (G1.5) | (a) Block approval, with an explicit zero-rated choice; (b) allow and change the guide | (a) | G1.5, FG2 | P1 |
| DEC-20 | Void versus credit note (FD3) | (a) Void only when unpaid and in an open period, otherwise credit note; (b) credit note always | (a) | FD3, DS-04 | P3 |
| DEC-21 | Over-payments and unapplied receipts (FB9, FH1) | (a) Hold as customer credit (account 2260) and apply later; (b) reject | (a) | FH1, DS-05 | P3 |
| DEC-22 | Stripe receipts posting (FB9) | (a) Through a Stripe clearing account, fees posted at payout; (b) straight to bank as now | (a) | FB9, FL1 | P1 |

### 1D. Product scope

| ID | Decision | Options | Recommendation | Blocks | Gate |
|---|---|---|---|---|---|
| DEC-23 | Markets to make filing-ready first (functional #3) | Any order | UK and Australia, then Singapore, then India; US 1099 alongside. Reorder if DEC-05 says otherwise | FG3 | Later |
| DEC-24 | Expense reimbursement route (functional #4) | (a) Through the bill-payment batch; (b) payroll export | (a) | FF, DS-06 | Later |
| DEC-25 | Signup tier claims: seats, invoice caps, multi-entity (functional #5) | (a) Build entitlements; (b) remove the claims | (b) now, (a) under FI7 | FI1, FI7 | P3 |
| DEC-26 | Pipeline, proposals and CRM (functional #6) | Build, integrate, leave out | Leave out for launch | FJ10 | Later |
| DEC-27 | Bank data (functional #7) | (a) File import only; (b) aggregator feeds | (a) first | FL | Later |
| DEC-28 | Time entered in the ERP (functional #9) | Auto-approve, never auto-approve, tenant setting | Tenant setting, off by default | FC13 | P1 |
| DEC-29 | Invoice without Stripe Connect (FD2) | (a) Send PDF with bank details, no card link; (b) platform payment link | (a) | FD2 | P3 |
| DEC-30 | `automation_schedules` and `reporting_agent`, both unused (G1.7, FK4) | Wire up or delete each | Wire the schedules; delete `reporting_agent` | FK4 | Later |
| DEC-31 | Who can read the in-app guides | (a) Owner and admin only (security A9); (b) all roles, filtered by role (functional FI10) | (b), served through the authenticated endpoint from A9 | A9, FI10 | P1 |
| DEC-32 | Payment-file formats and order (FH4) | NACHA, BACS, ABA, GIRO, generic CSV | Generic CSV first, then the format for the DEC-05 market | FH4 | Later |
| DEC-33 | Sample data at onboarding (FI2) | Offer removable sample data, or not | Offer it | FI2 | Later |

### 1E. Security and roles

| ID | Decision | Options | Recommendation | Blocks | Gate |
|---|---|---|---|---|---|
| DEC-34 | Three roles where the catalogue and the API disagree (B1): Buyer approving procurement, Close Manager unlocking periods, Auditor reading and exporting the event log | For each: follow the catalogue or follow the API | Buyer cannot approve their own purchase orders; Close Manager can unlock; Auditor can read and export | B1, DS-18 | P1 |
| DEC-35 | Multi-factor sign-in (B5, FI4) | (a) Required for owner, admin and platform admin; (b) optional; (c) all users | (a) | B5, WS-E | P1 |
| DEC-36 | Move user writes off the service role (security #5) | Yes staged, or no | Yes, staged, starting with clients and projects | C4 | P1 |
| DEC-37 | Maker-checker on payment batches (B2) | (a) Creator can never approve; (b) allowed for a sole-owner firm with a logged override | (b). A one-person firm must still be able to pay bills | B2 | P1 |
| DEC-38 | Error tracking and alert channel (F1), a new dependency | Sentry, or an OTLP collector; alerts to email, Slack or pager | Sentry, alerts to one channel you name | WS-F | P1 |

### 1F. AI and Hermes

| ID | Decision | Options | Recommendation | Blocks | Gate |
|---|---|---|---|---|---|
| — | Hermes as default runtime | — | **Decided 2026-12-18: keep Hermes on** | — | — |
| DEC-39 | Where memory lives (security #2) | (a) Hermes stateless, memory in Aethos; (b) a Hermes profile per tenant | (a) | WS-D | P1 |
| DEC-40 | Saving firm-wide memory (security #3) | (a) Admin approves; (b) automatic | (a); a user's own preferences save automatically | D4 | P3 |
| DEC-41 | Model and embedding providers (security #4, FA7c) | (a) Keep free-tier models first in the chain; (b) paid models with no-training, no-retention terms for anything touching financial data | (b), and pin document extraction to the paid model | FA7c, D5 | Now |
| DEC-42 | Tenant documents as searchable knowledge (D5) | Opt-in per tenant, on by default, or not at all | Opt-in | D5 | Later |
| DEC-43 | AI budgets and limits (D7) | Limits per plan tier | I propose defaults in the spec; you set the numbers per tier | D7 | P3 |
| DEC-44 | Automatic actions without review (H14) | (a) Never; (b) allow-list of low-risk actions after eval evidence | (b): reminders and time entries only; nothing that moves money | H14 | Later |

### 1G. Platform administration

| ID | Decision | Options | Recommendation | Blocks | Gate |
|---|---|---|---|---|---|
| DEC-45 | Platform admin access to tenant data (security #6) | (a) No standing access; read-only support sessions with a reason; read-write only with tenant-owner approval; (b) standing read access | (a), 30-minute sessions | WS-E | P3 |
| DEC-46 | First platform admins | Names and count | Two named people, both with multi-factor sign-in; created by a server script only | WS-E | P3 |

### 1H. Trade-offs behind the recommendations

What you gain and what you give up with the recommended option. Decisions that are simply inputs (DEC-01, DEC-03, DEC-05, DEC-46) are left out.

| ID | Recommended option gains | It costs | Choose the other option if |
|---|---|---|---|
| DEC-02 | You see every issue before it exists | One review pass by you | Your team wants to own the tracker |
| DEC-04 | Live exposures closed in week 1 | Functional fixes start a week later | A demo date is fixed and no real tenant data exists yet |
| DEC-06 | Defects like Pay Bills cannot return | Slower per item | Never for money flows; acceptable for copy-only changes |
| DEC-07 | No production cut-over | Dev and test must be re-pointed and re-seeded | You want production on a clean, never-tested database |
| DEC-08 | Free, isolated, repeatable | Longer CI runs; local stack differs slightly from hosted | CI minutes are tight |
| DEC-09 | Hours instead of days; clean books | Loses the demo history in that tenant | Anyone relies on that tenant's records |
| DEC-10 | No disruption to clones and open PRs | Old passwords stay readable in history (harmless once rotated) | The accounts cannot be rotated |
| DEC-11 | Simple default; correct deferral where it matters | Two paths to test | All your target firms need schedule-based recognition |
| DEC-12 | Matches what "retainer draw" means; correct liability | Deposit ledger, extra postings, more build | Target firms only bill flat monthly retainers |
| DEC-13 | Cannot over-bill | One more setup step for the user | — |
| DEC-14 | Overflow is visible and approved | Reviewer must confirm a write-down | Firms routinely carry overflow to the next period |
| DEC-15 | Covers both contract styles | One more field at setup | — |
| DEC-16 | Meets India's rule; neat year-based numbers | Sequence table and lock on each post | You will never serve India |
| DEC-17 | Allows legitimate tagged adjustments | Guardian rule is more complex | You want the strictest control |
| DEC-18 | Standard practice; simple to reason about | Cannot reopen one old month alone | Firms need to reopen single periods |
| DEC-19 | No untaxed invoice by accident | One more click for zero-rated work | — |
| DEC-20 | Fast correction of simple mistakes | Two paths to build and test | A market requires a credit note for every correction (India, some EU practice) |
| DEC-21 | Clients over-pay in practice; nothing is lost | New liability account and apply screen | — |
| DEC-22 | Bank balance matches the bank; fees are visible | Needs payout reconciliation working | You do not use Stripe payouts |
| DEC-23 | Two markets ready quickly | India, the largest build, comes last | Your first tenant is in India or Singapore |
| DEC-24 | Reuses built machinery | Staff paid outside payroll | A payroll integration is close |
| DEC-25 | Signup copy is true today | Tiers differ less until FI7 | Tiers are a selling point now |
| DEC-26 | Keeps scope on finance | No pipeline-to-project flow | A design partner needs it |
| DEC-27 | Works in every market, no vendor contract | Manual upload | A tenant will pay for feeds |
| DEC-28 | Each firm chooses; safe default | One more setting | — |
| DEC-29 | No money collected on the platform account | No card payment without Connect | — |
| DEC-30 | Tenants control their schedules | Build effort for the settings panel | You prefer fixed schedules |
| DEC-31 | Every user can get help | Guides must be filtered by role | Guides contain admin-only detail |
| DEC-32 | Usable in all five markets at once | Bank upload may need manual mapping | The first tenant's bank requires a specific format |
| DEC-33 | Faster first impression | Risk of sample data left in real books; needs clean removal | — |
| DEC-34 | Separation of duties matches the guide | Three role changes for existing users | A role was deliberately limited in the API |
| DEC-35 | Protects the accounts that can do most damage | Setup friction for owners | A client contract requires it for everyone |
| DEC-36 | The database becomes a real second barrier | Several releases of careful migration | Never; only the pace is open |
| DEC-37 | One-person firms can still pay bills | A logged exception to the rule | You sell only to firms with two or more finance users |
| DEC-38 | Hours to set up; good Angular and Python support | Paid service; error data leaves your servers (scrubbed) | Data residency rules forbid it |
| DEC-39 | Memory obeys tenant rules, export and erasure | Hermes's own memory features go unused | Never for multi-tenant use |
| DEC-40 | One user or one document cannot change answers for everyone | Admin must approve items | A firm wants hands-off learning |
| DEC-41 | Contractual data protection; better extraction | Model cost per tenant | Only for demo tenants with fake data |
| DEC-42 | Tenant consent is explicit | Less useful until switched on | — |
| DEC-43 | No runaway cost | Users can hit a limit | — |
| DEC-44 | Saves clicks on harmless actions | Needs the evaluation loop working first | You want every action reviewed |
| DEC-45 | Tenant trust; clean audit story | Slower support | Never standing access to financial data |

---

## Part 2 — Facts to confirm

I could not read these. Each changes a design.

| ID | Fact | How to find it | Affects |
|---|---|---|---|
| FACT-1 | Which database production uses: the cloud project in the local `.env`, or the self-hosted stack on the server | The server's deployed environment file for the `aethos-ps` project | DEC-07, every test |
| FACT-2 | The PostgREST row cap | Supabase dashboard → API settings → "Max rows" | FE1 urgency |
| FACT-3 | Open and closed GitHub issues that already cover plan items | `gh issue list` (I was not permitted to run it) | Issue list |
| FACT-4 | Data terms of the models in the OpenRouter chain | OpenRouter provider pages and your account's data policy setting | DEC-41 |
| FACT-5 | Setting names for disabling built-in tools in the pinned Hermes version, and whether it supports per-request MCP headers | Hermes documentation for that version | A2, D2 |
| FACT-6 | Whether the open ports on the server (database pooler, Kong, n8n) belong to this product or the sister product, and whether a firewall is intended | Server owner | WS-A |

---

## Part 3 — Design work

Each specification will contain: acceptance criteria, state transitions, tested migration SQL with backfill, API contract, screen layout where there is one, posting rules with worked examples, and the test list. "Waits on" shows the decisions needed before I can finish it. Effort is my drafting time.

### Tier 1 — needed for phases 0 to 2 (write first)

| ID | Specification | Plan items | Must settle | Waits on | Effort |
|---|---|---|---|---|---|
| DS-26 | Environments and CI | FA1, FA2, FA6, FA7a, FA7f, FA7g, FA7l, C5 | Project layout, secrets, seed, migration gate, schema-diff gate, test-tenant cleanup | DEC-07, DEC-08, FACT-1 | 1 day |
| DS-03 | Journal identity and numbering (ADR, amends 0001) | FB5, C2, FA7j | Key format per business event, legacy fallback, number sequence, control-account rule, hourly tie-out | DEC-16, DEC-17 | 1 day |
| DS-01 | Billing arrangements and schedule (ADR) | FB1, FB2, FB3, FC7, G1.3 | Rules for all seven arrangements with a two-period worked example each; schedule table; source linking; retainer deposit and draw postings; billing-run screen | DEC-11 to DEC-15 | 3 days |
| DS-02 | Accruals, reversals and recognition (ADR) | FB8 | Auto-reversal mechanics, deferred revenue flow, when a schedule is created, close-screen changes | DEC-11 | 2 days |
| DS-05a | Refunds and Stripe settlement | FB4, FB9, G1.8 | Refund table, partial refunds, clearing account, webhook failure behaviour | DEC-22 | 1 day |
| DS-18 | Authorization matrix | B1, B2, B3, A8 | The expectation file: every role against every mutating route; maker-checker rules | DEC-34, DEC-37 | 2 days |
| DS-19 | Database boundary (ADR) | C1, C3, C4 | Inventory of columns each service updates after posting (the trigger allow-list); read policies per table; order of moving routers off the service role | DEC-36 | 3 days |
| DS-20 | Hermes containment and tool catalogue (ADR) | A2–A5, D1, D2 | Profile settings, masking points, one catalogue with risk class and privilege per tool, turn-bound sessions | DEC-39, FACT-5 | 2 days |

### Tier 2 — needed for phases 3 and 4

| ID | Specification | Plan items | Must settle | Waits on | Effort |
|---|---|---|---|---|---|
| DS-04 | Void, credit note, write-off (ADR) | FD3 | Status model, numbering, postings, effect on linked time and expenses, approval route, what the immutability triggers must allow | DEC-20 | 2 days |
| DS-05b | Payment allocations and customer credit | FH1, FD4 | One receipt across many invoices, unapplied cash, statement layout | DEC-21 | 2 days |
| DS-09 | Company profile, invoice PDF and email | FD1, FD2, FI5 | Invoice layout per market, template fields, delivery tracking, PDF library (new dependency) | DEC-05, DEC-29 | 2 days plus layout review |
| DS-13 | Reporting in SQL | FE1, FE4, FE5, FE7 | Tested functions for trial balance, activity and open items; export; drill-down path; cash-flow classification | FACT-2 | 3 days |
| DS-11 | Rates and metrics | FE2, FE3, FJ1, FJ2 | One bill-rate resolver, rate capture at approval, backfill, one definition each for utilization, WIP and project P&L | — | 2 days |
| DS-06 | Expenses (ADR) | FF, FC3, FC9 | Lifecycle, postings per paid-by type, categories, reports, reimbursement batch, table rename | DEC-24 | 2 days |
| DS-07 | Fiscal calendar and period lock (ADR) | FG1, C1 period lock | Period table, lock rule in the database, adjustment period, year-end reversal | DEC-18 | 2 days |
| DS-08 | Tax model (ADR) | FG2, FG3 | Tax code fields, components, accounts per market, treatment rules, return mappings; one section per market | DEC-05, DEC-19, DEC-23 | 2 days plus 1 per market |
| DS-10 | Payables completeness | FH2–FH7, FC10 | Partial payments, vendor credits, vendor bank details with masking and change approval, payment files, terms | DEC-32 | 3 days |
| DS-22 | Context, memory and knowledge (ADR) | D3, D4, D5 | Context order and token budget, memory rules, embedding model, recall limits, screens | DEC-40, DEC-41, DEC-42 | 3 days |
| DS-23 | Injection defences and evaluation | D6, D10, FK5 | Envelope format, taint rule, injection suite, nightly evaluation, promotion flow | — | 2 days |
| DS-24 | Platform administration (ADR) | WS-E | Screens, support-session token, tenant-visible audit, bootstrap | DEC-35, DEC-45, DEC-46 | 3 days |
| DS-25 | Observability | WS-F, plan §16 health checks | Tool, trace propagation, alert routes, service levels, ledger-integrity checks | DEC-38 | 2 days |

### Tier 3 — phases 5 and 6

| ID | Specification | Plan items | Waits on | Effort |
|---|---|---|---|---|
| DS-14 | Signup, onboarding and entitlements | FI1, FI2, FI7, FI4 | DEC-25, DEC-33, DEC-35 | 3 days |
| DS-15 | Imports and opening balances | FI3 | — | 3 days |
| DS-16 | Notifications and proactive Nous | FI6, H9 | — | 2 days |
| DS-17 | Shared lists, search, money input | FI8, FI9 | — | 2 days |
| DS-12 | Timesheets, approval routing, project financials, resource planning | FJ3–FJ10 | DEC-26 | 5 days |
| DS-21 | Chat tools for every business action; document pipeline and Inbox redesign | FK1–FK4, FK6–FK9, WS-H | DEC-30, DEC-44 | 5 days |
| DS-28 | Bank and cash (ADR) | FL | DEC-27 | 4 days |

### Design options for each specification

The main design choice in each specification, with the option I recommend in bold. Answer with the ID and letter (for example "DS-04 b") only where you want something other than the bold option.

| ID | Design choice | Option (a) | Option (b) | Option (c) | Why the bold one |
|---|---|---|---|---|---|
| DS-26 | Test database | **Supabase local in CI** | Hosted test project | Plain Postgres with migrations only | (a) includes auth and storage and costs nothing; (c) is fastest but skips row-level security |
| DS-03 | Preventing duplicate journals | **Caller passes a key per business event** | Content hash plus a counter | Database unique on document and event type | (a) is explicit and survives retries; (b) keeps today's collision risk; (c) cannot handle two receipts on one invoice |
| DS-03 | Journal numbers | **Counter table locked inside the posting function** | Postgres sequence per tenant | Assign numbers at period close | (a) is gapless; (b) leaves gaps on rollback; (c) leaves entries unnumbered for weeks |
| DS-01 | Billing schedule storage | **One `billing_schedule_items` table for instalments, milestones and retainer periods** | A table per arrangement | JSON on the billing terms | (a) gives one billing-run query; (b) triples the code; (c) cannot link to invoices or be constrained |
| DS-01 | Linking invoice lines to time and expenses | **Link table `invoice_line_sources`** | One invoice line per time entry | Array of ids on the invoice line | (a) keeps grouped lines and a "billed once" constraint; (b) makes long invoices; (c) cannot be constrained |
| DS-02 | Reversing accruals | **Reversal date on the entry, posted by a worker** | Post the reversal immediately, dated next period | Manual list at close | (a) is visible and automatic; (b) posts into a period that may not be open; (c) relies on memory |
| DS-02 | Recognition method | **Straight-line for fixed fee, on completion for milestones** | Percent complete by hours | At invoice only | (a) is simple and defensible; (b) is more accurate but needs reliable estimates; add it later |
| DS-05a | Storing refunds | **Separate `payment_refunds` table** | Negative rows in payments | Status flag on the payment | (a) supports partial refunds and keeps the positive-amount rule; (c) cannot do partials |
| DS-18 | Source of truth for roles | **One checked-in file that drives tests, the guide and UI constants** | Read the database catalogue at run time | Annotations in code, exported | (a) makes drift a failing test; (b) cannot be reviewed in a PR |
| DS-19 | Immutability | **Triggers with a column allow-list** | Remove update rights; all changes through functions | Move status to a separate table | (a) is least disruptive; (b) is strongest but rewrites every service; (c) is a large schema change |
| DS-19 | Leaving the service role | **User-scoped client, router by router** | Keep the service role, add a CI test for tenant filters | Database role per request | (a) gives real second-layer protection; (b) is cheap but stays single-layer |
| DS-20 | Tool definitions | **One broker catalogue used by both runtimes** | Keep two, add a parity test | Retire the built-in loop | (a) removes the 15-versus-32 gap; (c) loses the fallback |
| DS-20 | Session token delivery | **Per-request header if Hermes supports it** | Token copied by the model, bound to the turn | Mutual TLS on loopback | (a) keeps the token out of the prompt; (b) is the fallback if FACT-5 says no |
| DS-04 | Credit note storage | **Row in `invoices` with a document type** | Separate `credit_notes` table | Negative invoice | (a) shares aging, PDF and numbering code; cost: every invoice query must filter by type; (b) is cleaner but duplicates code |
| DS-05b | Paid and balance amounts | **Columns maintained by trigger, checked hourly** | Computed view | Computed in the service | (a) is fast and filterable; (b) is always right but slow in lists |
| DS-09 | PDF rendering | **WeasyPrint inside the API image** | Headless Chromium | Hosted PDF service | (a) keeps data in-house with a small image; (b) is heavier; (c) sends invoices to a third party |
| DS-09 | Invoice layout | **One template with per-market blocks** | One template per market | Tenant-editable templates | (a) is one thing to maintain; (c) is a product in itself, later |
| DS-13 | Report aggregation | **SQL functions** | Running balance table updated on each post | Paging in Python | (a) is correct and fast enough to 1M lines; (b) is faster but another thing to keep in step; (c) stays slow |
| DS-11 | When rates are fixed | **At approval, with a re-price action for unbilled time** | At entry | At invoice | (a) gives stable WIP and margin; (c) is today's behaviour and makes history move |
| DS-06 | Expense table | **Rename to `expenses` with a compatibility view** | New table and migrate | Keep the name, make project optional | (a) matches what code and guides already call it; (c) is least work but keeps a misleading name |
| DS-07 | Period storage | **`fiscal_periods` table with status** | Keep month strings, add a fiscal-year table | One "locked through" date per tenant | (a) supports soft close and adjustment periods; (c) is simplest and enough if you never need those |
| DS-08 | Tax calculation | **Own tax tables for sales and purchases** | Stripe Tax for sales, own tables for purchases | Third-party tax engine | (a) covers invoices not paid through Stripe; service-firm tax is simple; (c) only pays off for US state sales tax |
| DS-10 | Vendor bank details | **Encrypted columns, key held outside the database** | Supabase Vault | Do not store; add at payment time | (a) is portable; (b) is less code if enabled on the project; (c) is safest but manual |
| DS-22 | Memory and knowledge store | **pgvector in the same database** | External vector database | Hermes native memory | (a) inherits tenant rules and backups; (c) breaks isolation |
| DS-23 | Evaluation runs | **Recorded model in CI, live model nightly** | Live model on every PR | Manual | (a) is deterministic and cheap; (b) is slow and flaky |
| DS-24 | Admin interface | **Separate route tree in the main app** | Separate app on its own domain | API and scripts only at first | (a) reuses the build; (b) is the strongest separation; (c) gets you operating in days: a sensible first step |
| DS-25 | Monitoring | **Sentry plus an alert webhook** | Self-hosted collector and dashboards | Log-based alerts only | (a) is quickest; (b) keeps data in-house but needs upkeep |
| DS-14 | Onboarding | **Checklist with deep links, plus Nous guidance** | Forced step-by-step wizard | Chat only | (a) lets users skip and return; (b) blocks exploration |
| DS-15 | Imports | **Fixed templates per entity first, column mapping later** | Full mapping engine now | Drop a file in chat and let the agent map | (a) cuts the build from extra-large to large; (c) is attractive but hard to validate |
| DS-16 | Notifications | **In-app list plus daily email digest** | Email only | Third-party notification service | (a) needs no new vendor |
| DS-17 | Tables | **Shared component on Angular Material** | Adopt a grid library | Fix each screen separately | (a) matches the current theme; (b) is richer but a licence and restyle |
| DS-12 | Resource allocation | **Date range with hours per week** | Week-by-week grid | Integrate an external tool | (a) is light to enter and enough for utilisation forecasts |
| DS-21 | Chat tool shape | **One tool per business action** | One generic tool with an entity argument | A few workflow tools | (a) lets each action carry its own risk class and privilege |
| DS-28 | Bank matching | **Rules and suggestions, human confirms** | Agent matches automatically | Manual only | (a) fits the review-first model; (b) after evaluation evidence |

### Not a specification, but needed first

| ID | Output | Waits on |
|---|---|---|
| DS-27 | One merged sequence for both plans with dependencies, and the GitHub issue list for the first phases | DEC-02, DEC-03, DEC-04, Part 4 |

Screen designs: where a specification includes a screen, I will describe layout and behaviour in text. If you want visual mock-ups before build, say so and I will add them to that specification.

---

## Part 4 — Overlaps and conflicts between the two plans

| # | Topic | Security plan | Functional plan | Proposed resolution |
|---|---|---|---|---|
| 1 | Pay Bills confirmation step | G1.1 | FC2 | Do FC2 (it also adds cancel and resume); drop G1.1 |
| 2 | Run Billing | G1.2 | FC7 | Do FC7; drop G1.2 |
| 3 | Milestones | G1.3 adds `engagement_milestones` | FB2 adds `billing_schedule_items` | **Conflict.** Use `billing_schedule_items`; drop the G1.3 table |
| 4 | Send requires approval | G1.4 | FA7h | One item |
| 5 | Inbox task handlers | G1.6 | FC4 | Do FC4 with the G1.6 guard test |
| 6 | Schedules | G1.7 | FK4 | One item, per DEC-30 |
| 7 | Stripe settlement | G1.8 | FB4, FB9 | One specification (DS-05a) |
| 8 | Invoice email, credit notes, expenses, onboarding | G1.10 (carried) | FD2, FD3, FF, FI2 | Functional plan owns them |
| 9 | Journal key and number uniqueness | C2 | FB5 | One migration, designed in DS-03 |
| 10 | Period lock in the database | C1 adds a check that the period equals the calendar month of the entry date | FG1 introduces fiscal periods and an adjustment period | **Conflict.** Do not add the calendar-month check; enforce the lock through the fiscal period table (DS-07). Until FG1 lands, C1 enforces the existing month lock by trigger only |
| 11 | Immutability triggers | C1 freezes money columns after draft | FD3 and FH1 change status, `amount_paid` and `balance_due` after posting | Build the C1 allow-list from DS-04 and DS-05b before C1 ships |
| 12 | Demo names and filename fixtures | D9 | FK1, FK7 | One item |
| 13 | Tool catalogue | D1 | FK6 | D1 first, then FK6 adds tools |
| 14 | Learning loop and evaluation | D10 | FK5 | D10 owns governance; FK5 owns extractor accuracy |
| 15 | Cash forecast, project P&L tool, export and erasure, imports, notifications | H3, H5, H15, H16, H9 | FL2, FE2, FI10, FI3, FI6 | Functional plan builds the feature; WS-H adds only the chat tool |
| 16 | Password reset, invites, multi-factor | B5 | FI4 | One item, moved to the earlier phase (B5) |
| 17 | Guide access | A9: owner and admin | FI10: all roles | DEC-31 |

---

## Part 5 — What happens after you answer

1. I record your answers in this register (decision, date).
2. I update both plans: replace each option list with the chosen path, remove the dropped duplicates from Part 4, and add the merged sequence.
3. I write the Tier 1 specifications, then the issue list for the first phases, as files for your review. Nothing is created in GitHub and no code changes until you say so.
4. Tier 2 and Tier 3 specifications follow while the first phases are being built, each at least one phase ahead of its build.

**Minimum to start.** The "Now" decisions (DEC-01 to DEC-04, DEC-06 to DEC-10, DEC-41) and FACT-1 are enough to begin the test gates, the production follow-ups and security containment. The "P1" decisions are enough to begin the wrong-money fixes, roles and database work.

---

⚠ DRAFT ONLY — Requires review and approval by a qualified Alvarez and Marsal professional before use.

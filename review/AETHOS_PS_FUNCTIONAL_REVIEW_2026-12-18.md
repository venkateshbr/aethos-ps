# Aethos PS — Functional Readiness Review

**Date:** 2026-12-18 · **Code reviewed:** `main` at `33c6f7e` · **Companion:** `AETHOS_PS_FUNCTIONAL_IMPLEMENTATION_PLAN_2026-12-18.md`

This review asks one question: can a professional-services firm run its business on Aethos PS today? It covers code, database schema, both web apps, the agents and the Nous prompts. Security, roles, tenant isolation and the Hermes runtime are in the earlier `AETHOS_PS_PLATFORM_REVIEW_2026-12-18.md` and are not repeated here.

---

## 1. Summary

**Not yet.** The accounting core is sound and one revenue path works end to end, but most business flows either cannot be completed from the product or produce wrong money.

What works end to end today:

- **Time-and-materials invoicing by hand.** Pick time in the engagement drawer, draft, approve (AR journal posts), mark sent, record a manual or Stripe payment (cash journal posts).
- **Vendor bill intake to AP.** Upload, extract, review in Inbox, approve; the AP journal posts with input tax and FX conversion.
- **General ledger.** Single posting chokepoint, balance and immutability enforced, manual journals with threshold approval, period lock, month-end checklist, year-end roll, trial balance, income statement, balance sheet, audit event chain.
- **Signup to trial.** Account, tenant, seeded chart of accounts, Stripe trial with card capture.

The twelve issues that block real use, in order of harm:

| # | Issue | Effect |
|---|---|---|
| 1 | Engagements are created `draft` and projects `planning`; the UI has no way to activate either, and projects have no update endpoint at all. | Bill Now, the retainer billing run, project health, chat time logging and several reports only act on `active` records, so they do nothing for normally created work. |
| 2 | Invoices drafted by the agent, by Nous or by a billing run never mark time as billed; no path ever marks expenses as billed. | The same hours and expenses are billed again on every later invoice. |
| 3 | Fixed-fee drafts bill the whole fee every time; milestone drafts are always empty; the cap on capped engagements is per invoice, not cumulative; retainer draw-down has no deposit path. | Only plain time-and-materials is correct. Four of the seven billing arrangements produce wrong invoices. |
| 4 | An invoice cannot be emailed, has no PDF, and the UI never shows the public link. The public page binds fields the API does not return. | The client cannot receive an invoice, and if given the link sees blank totals. |
| 5 | An invoice cannot be voided, credited, edited or deleted. A Stripe refund posts its journal and then fails to save. | No way to correct a mistake; refunded invoices stay `paid` with the ledger reversed. |
| 6 | Pay Bills stops at "Mark sent": the mandatory bank-details confirmation has no UI caller. | No bill can reach `paid` through the product. |
| 7 | Foreign-currency bill settlement posts unconverted amounts; there is no realised FX on payables. The daily FX refresh violates a table constraint and saves nothing. | AP and Bank are misstated in base currency; non-USD tenants depend on rates seeded once in May 2026. |
| 8 | Expenses have no status, approval, GL posting or reimbursement. Approving an extracted receipt creates nothing. "No project" expenses are rejected. | The expense module is a list with an insert. |
| 9 | Tax: one "Sales Tax Payable" account for every market, no returns, no India split, no US rates, and system tax codes exist only in a seed file that no deploy step applies. | None of the five launch markets can file from the product. |
| 10 | Financial reports read the whole ledger in one unpaged query. Project P&L leaves out labour cost and double-counts revenue. Utilization and WIP are each computed three different ways. | Statements will silently truncate as a tenant grows; management numbers disagree with each other. |
| 11 | No firm setup: no company profile, logo, tax registration number, fiscal year, payment terms, onboarding or data import. Fiscal year is hard-coded to January–December. | A new tenant lands in chat with an empty system; India, Australia and most UK firms cannot close their year. |
| 12 | Approving many Inbox items does nothing (project and intelligence alerts, autonomy promotions, escalations). The autonomy promotion gate can never open. Extraction is routed by filename and returns canned demo data for some names. | The "agentic" layer looks busier than it is. |

**Overall:** roughly a third of the functional surface works end to end, a third exists but is partial or wrong, and a third is absent. The fastest route to a usable product is to fix correctness on what exists (items 1–8) before adding breadth.

---

## 2. Scope, method and limits

- **Covered:** engagement-to-cash, procure-to-pay and expenses, record-to-report, tax and market readiness, people/resourcing/project delivery, agents/documents/Inbox, Nous tool and prompt coverage, SaaS onboarding and settings, UI wiring and tests, and the schema's functional fit.
- **Method:** eight parallel read-only audits, each tracing table → service → API → screen → chat tool. I then re-read the code behind the findings that drive the summary. In the tables, **✔** means I re-read it myself; **R** means reported by an audit and not re-read.
- **Not done:** no app, tests or model calls were run. On 2026-12-20 the production server and its logs were inspected read-only through the Hostinger connector, and the database was queried with aggregate `SELECT` statements only (section 11). The PostgREST row cap could not be read from the database, and whether migration `0123` is applied was not checked.
- **Status words:** *Works* = complete end to end. *Partial* = exists with a stated gap. *Broken* = exists but fails or gives wrong results. *Stub* = schema or code with no working path. *Missing* = absent.

---

## 3. Readiness by area

| Area | Verdict | Works | Main blockers |
|---|---|---|---|
| Clients and contacts | Partial | Create, edit, groups, vendor onboarding flags | No archive; contacts are JSON, not records; onboarding status gates nothing |
| Engagements and projects | Broken | Create (all seven arrangements), letter-to-engagement via Inbox | No activation, no edit of terms, projects not editable, no change orders |
| Rates | Partial | Rate cards create; per-person default rate | No edit; effective date ignored; three conflicting rate rules; rate not captured on the time entry |
| Time and timesheets | Partial | Portal weekly grid, submit, approve/reject; ERP quick-add | ERP time auto-approved; no edit UI; rejected weeks can strand; no period lock on portal |
| Invoicing | Broken (except manual T&M) | Draft from picked time, approve, journal, numbering, FX at approval | Double-billing, four arrangements wrong, no email/PDF/void/credit/edit |
| Payments received | Partial | Manual and Stripe full payment with journal | No partial status, no over-payment, no allocation, refunds fail, checkout ignores balance |
| Collections | Partial | Policy, daily drafts, Inbox send | Worker reads the wrong email field, quotes the total not the balance |
| Revenue recognition | Stub | Proposal builders | Schedules have no creator; proposals double-count against invoice revenue |
| Vendor bills | Works (with gaps) | Intake, duplicates guard, approval journal, void | No edit, no line coding in UI, no project on bills, no credits |
| Purchase orders | Partial | Request, order, approve, bill match | Line-mismatch status rejected by DB; no progress billing; no cancel |
| Bill payments | Broken | Select, batch, approve, export | Cannot mark sent; FX wrong; invalid NACHA; no partial or cancel |
| Expenses | Stub | List and insert | No lifecycle, GL, reimbursement, receipts path |
| General ledger and close | Works | Posting, manual journals, lock, checklist, year-end | Calendar year only; no COA maintenance; reversal for manual journals only |
| Multi-currency | Broken | AR conversion and realised FX | AP settlement, FX refresh, revaluation never reversed |
| Tax | Stub | Per-line rate, input/output posting | No returns, no market specifics, seed not deployed |
| Bank and cash | Stub | Tables only | No accounts, feeds, import or reconciliation |
| Financial reports | Partial | TB, IS, BS, cash flow, aging totals | Unpaged reads, no export, no drill-down, no GL detail |
| Project and people reports | Broken | Many reports exist | P&L wrong; utilization and WIP inconsistent |
| Resource planning | Missing | — | No allocations, leave, calendars |
| Documents and extraction | Partial | Upload, three document types, Inbox review | Filename routing, demo fixtures, no retry, five formats only |
| Inbox | Partial | Approve, edit, reject, escalate | Many kinds no-op; no assign, snooze, bulk, paging |
| Nous coverage | Partial | 15 tools (basic), 32 (Hermes) | Most business actions have no tool; runtimes differ |
| Autonomy and learning | Stub | Corrections captured | Promotion gate unreachable; evals test canned answers |
| Signup and subscription | Partial | Signup, trial, portal | No prices shown, no recovery from incomplete, plan limits unenforced |
| Firm setup and onboarding | Missing | — | No company settings, wizard, import |
| Email and notifications | Stub | Three reminder emails | No invoice, invite, receipt or alert email; no in-app notifications |

---

## 4. Can the main business flows be completed?

| Flow | Completes? | Where it stops |
|---|---|---|
| Sign up → trial → land in app | Yes | Refresh after step 1 leaves a permanently read-only tenant |
| Set up the firm (profile, tax number, fiscal year, logo) | No | No settings exist |
| Upload engagement letter → engagement, project, rate card | Yes | Results are `draft` / `planning` and cannot be activated |
| Log time in ERP → invoice by hand → approve → pay | Yes | — |
| Employee timesheet → approve → invoice | Mostly | Approved time is invoiced only through the manual drawer correctly |
| Monthly billing run → invoices | No | No screen; retainer only; run never reaches `invoiced` |
| Fixed-fee, milestone, capped, retainer-draw invoicing | No | Wrong amounts or empty invoice |
| Send invoice to client | No | No email, PDF or visible link |
| Client pays online | With Connect only | Without Connect the money goes to the platform Stripe account; `/thanks` has no route |
| Correct or refund an invoice | No | No void or credit note; refund insert rejected |
| Chase overdue invoices | No | Worker reads `billing_address.email`, which the client form never fills |
| Upload vendor invoice → approve bill | Yes | — |
| Pay bills | No | Bank-details confirmation has no UI |
| Submit, approve and reimburse an expense | No | No lifecycle |
| Month-end close | Yes | Accrual and FX proposals double-count if approved |
| Year-end close | Calendar-year firms only | Hard-coded January–December |
| File a VAT / GST / BAS return or 1099s | No | No return or report |
| Reconcile the bank | No | No bank data can enter the system |
| Plan and staff a project | No | No allocation model |

---

## 5. Findings

Severity: **Critical** = wrong money or a core flow cannot complete. **High** = a promised function is absent or materially wrong. **Medium** = partial or inconsistent. **Low** = polish.

### 5.1 Engagement-to-cash

| ID | Sev | Finding | Evidence | Chk |
|---|---|---|---|---|
| O2C-01 | Critical | Engagement and project lifecycle is unreachable. `PATCH /engagements/{id}/status` has no frontend caller; projects have no update endpoint. Everything filtered on `active` is starved. | `api/v1/endpoints/projects.py:89-208`; `engagements.py:121`; `billing_run_worker.py:100`; `copilot/graph.py:3092` | ✔ |
| O2C-02 | Critical | Agent, Nous and billing-run drafts group time by role and rate and set no `time_entry_id`, so time is never marked billed and is re-billed. | `agents/invoice_drafter_agent.py:395-424`; `services/invoices_service.py:435-447` | ✔ |
| O2C-03 | Critical | Expenses are never marked billed (no update to `project_expenses` exists anywhere), and the drafter ignores period, currency and soft-delete. | `invoice_drafter_agent.py:427-446`; no `.update` on `project_expenses` | ✔ |
| O2C-04 | Critical | Fixed fee bills the full `fixed_fee_amount` on every draft; no instalments or billed-to-date check. | `invoice_drafter_agent.py:542-567` | ✔ |
| O2C-05 | Critical | Milestone drafting reads `billing["milestones"]`, which exists in no table or model; result is always zero lines. | `invoice_drafter_agent.py:680`; `migrations/0006:153` | ✔ |
| O2C-06 | Critical | Capped T&M compares the cap with the current draft only, and the "non-persistent" draft endpoint permanently marks overflow time non-billable. | `invoice_drafter_agent.py:208-228, 650-663` | ✔ |
| O2C-07 | Critical | Retainer draw-down: nothing writes a deposit, the first draw drives the balance negative, later invoices get no draw, and no journal exists for deposit or draw. | `invoice_drafter_agent.py:192-199`; `retainer_ledger_service.py:82` | R |
| O2C-08 | Critical | Stripe refund inserts a negative payment with the original payment-intent id; the table has `CHECK (amount > 0)` and a unique intent id. The journal posts first, then the insert fails. | `stripe_checkout_payments.py:488-509, 633-641`; `migrations/0012:23, 28-29` | ✔ |
| O2C-09 | Critical | Two equal same-day receipts on one invoice produce one journal: the journal key is a content hash keyed on the invoice id. | `domain/journal_helper.py:32-68`; `invoices_service.py:634-645` | ✔ |
| O2C-10 | High | No invoice email, PDF, void, credit note, edit or delete. `voided` and `overdue` are never written. | `invoices_service.py:731-863`; grep for status writers | ✔ |
| O2C-11 | High | Public invoice page expects `total_amount`, `tax_amount`, `client_name`, `tenant_name`; the API returns `total`, `tax_total` and no names. `/p/:token/thanks` has no route. | `public-invoice.component.ts:21-28, 186, 212`; `models/invoices.py:210-212`; `invoices_service.py:810` | ✔ |
| O2C-12 | High | A tenant without Stripe Connect still gets a Payment Link, on the platform account. | `invoices_service.py:816-822` | ✔ |
| O2C-13 | High | Stripe checkout marks an invoice paid without comparing the amount with the open balance. | `stripe_checkout_payments.py:133-186` | R |
| O2C-14 | High | Collections worker reads `clients.billing_address.email`; the form stores `billing_email`. Reminders have no recipient and approval returns 422. Reminder quotes total, not balance. | `workers/collections.py:145-154`; `clients_service.py:87` | ✔ |
| O2C-15 | High | Billing run: no screen (`/app/billing-runs` is Pay Bills), retainer only, actor passed as `current_user.id` (the attribute is `user_id`), run never reaches `invoiced`, invoices get no due date. | `billing_runs.py:99-121, 212`; `billing_run_worker.py:23, 97-101` | ✔ |
| O2C-16 | High | Three bill-rate rules: drafter (override → rate card), UI drawer (override → employee default), WIP report (first rate-card line). Unrated time is dropped from agent invoices without warning. | `invoice_drafter_agent.py:398-416`; `engagement-detail.component.ts:770-777`; `reports_service.py:521-527` | R |
| O2C-17 | High | Revenue recognition proposals credit 4000 again for work that invoicing already credited to 4000; milestone proposals debit 2200, which nothing ever credits. Schedules have no creator. | `revenue_recognition_agent.py:283-307, 420-437`; `invoices_service.py:376-385` | ✔ (posting) |
| O2C-18 | High | All invoice revenue posts to 4000; the service catalogue's revenue account and seeded 4001–4003 are ignored. | `invoices_service.py:376-385` | ✔ |
| O2C-19 | Medium | Tax is overstated when an invoice carries a negative adjustment line; a negative line cannot carry tax. | `invoice_drafter_agent.py:751-761`; `migrations/0008:99` | R |
| O2C-20 | Medium | No partial-payment status or balance in the UI; over-payment rejected; one payment maps to one invoice. | `invoices_service.py:523-542`; `migrations/0012:17` | R |
| O2C-21 | Medium | Due date never comes from `clients.payment_terms_days` (drawer hard-codes +30 days; agent invoices get none, so they never age). | `engagement-detail.component.ts:911-915` | R |
| O2C-22 | Medium | Engagement terms, rate cards and assignments cannot be edited; per-client rate overrides have no writer. | `rate_cards.py:41-58`; `engagements_repo.py:90` | R |
| O2C-23 | Medium | The public endpoint serves draft invoices by token; a draft can be sent by API without an AR journal (first review, FUNC-05). | `invoices_repo.py:82-90`; `invoices_service.py:744` | R |

### 5.2 Procure-to-pay and expenses

| ID | Sev | Finding | Evidence | Chk |
|---|---|---|---|---|
| P2P-01 | Critical | Pay Bills dead-ends. Export always sets `export_is_template` and clears the confirmation; mark-sent then returns 409; `confirm-bank-details` has no frontend caller. The e2e spec mocks mark-sent. | `bill_payments_service.py:219-225, 484-494`; no `confirm-bank` in `frontend/` | ✔ |
| P2P-02 | Critical | Foreign-currency settlement builds DR AP / CR Bank with no base amount, so base defaults to the foreign amount. AP never clears; no realised FX on AP. | `bill_payments_service.py:279-296`; `journal_helper.py:99-100` | ✔ |
| P2P-03 | Critical | Approving an extracted receipt creates no expense: the draft has no project, the Inbox form has no project field, and the materialiser returns "project_id required" while the task is marked done. | `inbox_service.py:1571-1578`; `agents/schemas.py:71-81` | ✔ |
| P2P-04 | Critical | Expenses: only list and create. No status, approval, GL posting, reimbursement; `base_amount` equals the foreign amount; "No project (general)" is offered in the UI and rejected by the API. | `endpoints/expenses.py:40-79`; `expenses_service.py:53-92` | ✔ (endpoints) |
| P2P-05 | High | Voiding a bill that sits in a batch and then settling pays the voided bill; there is no batch cancel or item removal. | `bills_service.py:950-968`; `bill_payments_service.py:254-318` | R |
| P2P-06 | High | PO line-mismatch statuses are not in the DB CHECK, so the user gets a database error instead of the intended message; progress billing against a PO always fails the line match. | `bills_service.py:236-334, 907-916`; `migrations/0078` | R |
| P2P-07 | High | NACHA export is structurally invalid (records are not 94 characters, no entry hash); CSV writes the vendor UUID as the name. | `bill_payments_service.py:378-469` | R |
| P2P-08 | High | Bills carry no project, so subcontractor cost never reaches project costing; manual bill lines cannot be coded to an account in the UI and all post to 5000. | `migrations/0010`; `bills-list.component.ts:1385-1419` | R |
| P2P-09 | High | No partial payments, vendor credits, recurring bills, payment reversal, remittance advice or stored bank details. | `bill_payments_service.py:127`; `migrations/0108:15` | R |
| P2P-10 | Medium | A voided bill blocks re-entry of the same vendor invoice number; a draft bill cannot be edited. Voiding does not release PO consumption. | `bills_repo.py:71-85`; `bills_service.py:935-975` | R |
| P2P-11 | Medium | Vendor onboarding status and payment controls are stored and read by nothing. | grep `onboarding` in bill and payment services | R |
| P2P-12 | Medium | `GET /bills/aging` sums totals across currencies and ignores payments; the contact page calls `/bills?status=draft,approved`, which the enum filter rejects. | `bills_service.py:1067-1096`; `client-detail.component.ts:1105` | R |

### 5.3 Record-to-report

| ID | Sev | Finding | Evidence | Chk |
|---|---|---|---|---|
| R2R-01 | Critical | Statements, aging and year-end close select every `journal_lines` row for the tenant in one unpaged call. If the PostgREST cap is the Supabase default (1,000 rows), results truncate silently. | `reports_service.py:141-153`; `year_end_close_service.py:330-341` | ✔ (query) |
| R2R-02 | Critical | Daily FX refresh saves nothing. **Confirmed in production logs (2026-12-19):** the upsert fails because it writes a `fetched_at` column that `fx_rates` does not have, and the job still reports success. If that were fixed, the same-currency pairs it writes (USD→USD, GBP→GBP…) would violate `ck_fx_rates_different_currencies`. Lookups do no triangulation, so all conversions use rates seeded on 2026-05-19. | `workers/fx_refresh.py:115-184`; `migrations/0004:26`; worker log | ✔ live |
| R2R-03 | Critical | WIP accrual debits 1200 AR and credits 4000 with no reversal; the later invoice books both again. | `agents/accrual_agent.py:96-101` | ✔ |
| R2R-04 | High | FX revaluation is never reversed (`reverses_on` is carried but not consumed), so the FX effect hits P&L twice at settlement. Open AR/AP only; no cash. | `fx_remeasurement_agent.py:218, 295`; `inbox_service.py:1287-1330` | R |
| R2R-05 | High | Fiscal year is hard-coded January–December; year-end cannot be re-run or reversed. | `year_end_close_service.py:155-162` | ✔ |
| R2R-06 | High | Chart of accounts is read-only: one `GET /accounts`, no screen, one generic 25-account chart for all markets. | `endpoints/accounts.py:28` | ✔ |
| R2R-07 | High | No bank accounts, statement import, feeds or reconciliation; tables exist and are only read as a close blocker. | `migrations/0076`; `close_reconciliation_service.py:223-270` | R |
| R2R-08 | High | No dimensions on journal lines (project, client, department), so the ledger cannot be sliced; no GL budgets. | `migrations/0003:87-103` | R |
| R2R-09 | High | No report export (CSV, XLSX, PDF), no drill-down to journals, no GL detail report; the journal list shows the newest 50 with no filters. | `reports.py`; `journal-entries-list.component.ts:1673` | R |
| R2R-10 | High | No opening balances or migration import. | no `opening_balance` references | R |
| R2R-11 | Medium | Journal numbers are random (`JE-<8 hex>`) with no uniqueness; the sequence is unused. Reversals are not linked to originals. | `journal_helper.py:169-184` | R |
| R2R-12 | Medium | Reversal exists only for manual journals and bill void. | `manual_journal_service.py:91-95` | R |
| R2R-13 | Medium | Retained-earnings roll-forward does not tie to the balance sheet mid-year; cash-flow sections misclassify deferred revenue and suspense. | `reports_service.py:742-767, 4399-4421` | R |
| R2R-14 | Medium | Stripe receipts debit Bank gross with no fee or clearing account; a journal failure is logged and swallowed. | `stripe_checkout_payments.py:404-449` | R |
| R2R-15 | Medium | Period lock is per month and Python-only; time-entry edit/delete, portal time, expenses and drafts are not blocked; bill void posts today. | `time_entries_service.py:79`; `bills_service.py:1037` | R |
| R2R-16 | Medium | No fixed assets, payroll journals, multi-entity or consolidation (the last three are stated non-goals in the plan). | `docs/PLAN.md:187-190` | R |

### 5.4 Tax and market readiness

| Market | Seeded tax codes | What is missing to operate | Verdict |
|---|---|---|---|
| US | `US-EXEMPT` only | State rates, nexus, sales-tax liability report, 1099 tracking | Usable only if the firm charges no sales tax |
| UK | VAT 20 / 5 / 0 | Reverse charge, exempt vs zero, 9-box return, MTD, non-calendar year-end | Not ready |
| Singapore | GST 9 / 0 | GST F5, exempt / out-of-scope, InvoiceNow, year-end config | Not ready |
| India | GST slabs as single rates | CGST / SGST / IGST split, HSN/SAC, place of supply, TDS, e-invoice, April–March year, gapless numbering per year | Least ready |
| Australia | GST 10 / 0 | GST-free vs input-taxed, BAS labels, July–June year | Not ready |

Common to all five (TAX-01 to TAX-05, all High):

- **TAX-01** System tax codes live only in `backend/supabase/seed.sql`, not in a migration or in tenant provisioning, and no deploy step references the file. Whether production has them is unknown. Re-running the seed duplicates rows (no unique key). *(R)*
- **TAX-02** `tax_rates.accounting_account_id` is never read; all output tax posts to 2300 "Sales Tax Payable" and input tax to 1300. *(R)*
- **TAX-03** No effective dating, inclusive pricing, component taxes, reverse charge, exemption flags or withholding. `bill_lines.tax_rate_id` is never written. *(R)*
- **TAX-04** The only tax output is a summary of document totals and two ledger balances; it has no return boxes and cannot be exported. *(R)*
- **TAX-05** The tenant has no column for its own tax registration number, so a compliant tax invoice cannot be produced in any VAT/GST market. *(R)*

### 5.5 People, resourcing and project delivery

| ID | Sev | Finding | Evidence | Chk |
|---|---|---|---|---|
| PSA-01 | Critical | Project P&L: revenue per engagement is given to every project in it, uses tax-inclusive totals in invoice currency, drops overdue invoices, and excludes labour cost entirely. | `reports_service.py:259-345` | R |
| PSA-02 | High | No resource-planning model: assignments hold role, override rate and dates only; no allocation hours, leave, holidays or calendars. | `migrations/0007:69-87` | R |
| PSA-03 | High | Utilization is computed three ways (billable ÷ logged; logged ÷ capacity; approved ÷ a fixed 160) and none filters by time status. | `reports_service.py:375-381, 3524-3534`; `atlas_read_packs.py:1280-1285` | R |
| PSA-04 | High | An ERP user cannot be linked to an employee record, so owners and managers cannot use the timesheet portal or log time through Nous (the insert fails on a NOT NULL column). | `tenant_users_service.py:71-176`; `copilot/graph.py:3151-3152` | R |
| PSA-05 | High | ERP time entries are created `approved`, bypassing approval; there is no edit or delete UI. Timesheet approval is one tenant-wide queue with no routing by manager, and managers can approve their own time. | `time_entries_service.py:120-122`; `timesheet_approvals_service.py:28-107` | R |
| PSA-06 | High | Time entries store no bill rate, cost rate or amount; cost uses today's single `cost_rate`, so any rate change rewrites historical margin and WIP. | `migrations/0007:106-124`; `reports_service.py:2954-3015` | R |
| PSA-07 | Medium | Timesheet portal: hours only (no notes, billable flag, phase or expenses), no copy-last-week, no recall; a rejected week whose hours were right cannot be resubmitted; a cell with two entries patches the first with the typed total. | `timesheet.component.ts:97, 212-257`; `timesheet_service.py:167-205` | R |
| PSA-08 | Medium | Cancelling the reject dialog still rejects the whole week with an empty reason. | `approvals.component.ts:139-142` | R |
| PSA-09 | Medium | People form has no controls for capacity, manager or skills; emptied fields cannot be cleared (null is treated as unchanged). | `people-list.component.ts:186-266, 443-459`; `employees_service.py:110-145` | R |
| PSA-10 | Medium | Project health counts deleted and rejected time, counts entries rather than hours for scope creep, and raises a retainer warning every month until the invoice is approved. Alerts only reach the Inbox, where Approve does nothing. | `project_health_agent.py:53-62, 299-339` | R |
| PSA-11 | Medium | `/app/projects` "Hours logged" and "% used" are always empty: the API returns no such field. Budget in money is never compared with actuals. | `projects-standalone.component.ts:218-234`; `models/projects.py:46-59` | R |
| PSA-12 | Medium | Time reminder fires Friday 16:00 UTC (Saturday in Singapore and Australia) and compares against target hours, not capacity. Default date in the time form is UTC "today". | `time_entry_reminder_worker.py:27`; `time-entries-list.component.ts:355` | R |
| PSA-13 | Medium | Dashboard shows AR aging, AP aging and currency only. PSA reports have no period filter or export; utilization shows employee UUIDs. | `dashboard.component.ts:131-150`; `reports.component.ts:778-780` | R |
| PSA-14 | Low | No tasks, milestones register, templates, change orders, pipeline or proposals (tasks and capacity planning were deferred by the plan). | `docs/PLAN.md:186-192, 377` | R |

### 5.6 Agents, documents and Inbox

| ID | Sev | Finding | Evidence | Chk |
|---|---|---|---|---|
| AGT-01 | High | Unknown Inbox kinds "materialise" successfully with no entity. This covers four project-health alerts, six intelligence alerts, autonomy promotion and demotion, finance-ops escalation and the company-secretarial review. | `inbox_service.py:686-688` | ✔ |
| AGT-02 | High | Alerts are written with the anomaly type as the kind; the UI expects `intelligence_alert`. The Alerts filter is always empty and the alert card never renders. | `intelligence_worker.py:150-158`; `inbox.component.ts:288, 656` | ✔ |
| AGT-03 | High | Autonomy can never be promoted: the gate requires `eval_passed_at`, which no code writes; the edit-rate counts `approved_with_edits`, but approve-with-edits writes `approved`; approving a promotion changes nothing. | `autonomy_promoter.py:129, 160`; `inbox_service.py:167` | ✔ |
| AGT-04 | High | Documents are classified by filename keyword and default to vendor invoice; the user's prompt is ignored. Filenames containing certain demo names return hard-coded results without reading the file. | `workers/document_extraction.py:98-120, 396-470` | ✔ |
| AGT-05 | High | `intelligence_agent` queries tables and columns that do not exist (`expenses`, `collection_activities`, `invoices.issued_at`, project revenue fields); errors are swallowed, so those insights are silently empty. | `agents/intelligence_agent.py:239, 320, 417, 597, 723` | R |
| AGT-06 | Medium | Failed extraction is a dead end: no stored error, no Inbox card, no retry button, no task retry. Same file uploaded twice creates two suggestions (hash stored, never compared). | `document_extraction.py:758-776`; `documents.py:222` | R |
| AGT-07 | Medium | Formats: PDF, JPEG, PNG, WebP, TXT only. Types: engagement letter, receipt, vendor invoice. No bank statement, amendment, timesheet, tax form, email-in, multi-invoice PDF. | `documents.py:35-45` | R |
| AGT-08 | Medium | Inbox edit drawer covers four kinds, header fields only; bill lines, account and project coding are not editable. No assign, snooze, due date, server-side bulk, paging or live update. Reject always sends an empty reason. | `inbox.component.ts:47-90, 1181`; `hitl.service.ts:60` | R |
| AGT-09 | Medium | Agent autonomy is hard-coded to level 2 in extraction, close agents, project health, intelligence and bill pay; tenant settings are read only by the two reminder workers and the chat tool policy. | `document_extraction.py:739`; `accrual_agent.py:326` | R |
| AGT-10 | Medium | `reporting_agent.py` (548 lines) and `automation_schedules_service.py` are never invoked; tenants cannot disable or retime any scheduled agent. | no importers | R |
| AGT-11 | Medium | The CI eval gate scores canned fixture answers against keywords and calls no model or agent; there are no extraction accuracy evals. | `evals/gate.py:39-60` | R |

### 5.7 Nous: tool and prompt coverage

Tool coverage by business function (basic runtime 15 tools, Hermes 32):

| Function | Basic | Hermes |
|---|---|---|
| Query engagements, WIP, AR aging, AP aging | Read | Read |
| Log time, draft invoice, collections reminders, bill-pay batch, month-end and year-end prep, finance-ops check | Propose | Propose |
| Create engagement, manual journal | — | Propose |
| Update rate card, query time entries | Propose / read | — |
| Create or update client, vendor, project, phase, assignment | — | — |
| Create expense; submit or approve timesheets | — | — |
| Approve, send, void or credit an invoice; record a payment | — | — |
| Create, approve or void a bill; purchase orders; settle a batch | — | — |
| Reverse a journal; lock or unlock a period | — | — |
| Trial balance, P&L, balance sheet, cash flow as direct tools | Via statement package | Via package and management pack |
| Project P&L, utilization, capacity, backlog, profitability | — | Summaries only |
| Cash position, forecast, bank reconciliation | — | — |

| ID | Sev | Finding | Evidence | Chk |
|---|---|---|---|---|
| NOUS-01 | High | Nous `update_rate_card` writes `engagement_id`, `employee_id`, `currency` and `effective_date` to `rate_card_lines`, none of which exist; it omits required `rate_card_id` and `role`. The tool cannot succeed. | `copilot/graph.py:3277-3304`; `migrations/0006:66-75` | ✔ |
| NOUS-02 | High | The two runtimes have different tool sets (first review, AI finding on one catalogue). "Update rates" fails on Hermes; engagement creation and manual journals fail on basic. | tool lists | R |
| NOUS-03 | High | The deterministic router's known-entity list is six demo names. For a real tenant's client or vendor names the read packs are bypassed. | `atlas_deterministic_responses.py:123` | ✔ |
| NOUS-04 | Medium | Chat time logging requires an `active` project and a linked employee record; otherwise it returns "No active projects" or a raw database error. | `copilot/graph.py:3092, 3151-3190` | R |
| NOUS-05 | Medium | Hermes skills describe actions with no tool: classify and retry extraction, post a journal, lock a period, reconcile, mark a dispute. | `integrations/hermes/.../SKILL.md` files | R |
| NOUS-06 | Low | The basic system prompt still names the assistant "Aethos Copilot" and prints the tenant UUID. | `copilot/graph.py:102-106` | R |

Prompt library verdict (by category, read not run):

| Category | Supported | Partial | Not supported |
|---|---|---|---|
| Finance operations | Daily check, work plan, dispatch | Executive weekly brief | Configure the schedule by chat |
| Order-to-cash | Draft invoice, WIP review, log time | Revenue tie-out, public invoice check | Multi-currency settlement review; rate update on Hermes |
| Collections | Draft, sweep, status | Single-invoice drill-down | — |
| Procure-to-pay | Payment risk, bill-pay run, approval packet | Intake by chat, exception and duplicate review | — |
| Record-to-report | Close prep, statement package, variance, manual journal review | Close blockers and tie-out on basic, override review | Journal reversal as an action |
| Audit | Decision trail, approval controls (Hermes) | AI decision sample, auditor walkthrough | Policy what-if |
| Onboarding | Engagement letter intake | Project setup checklist | Vendor onboarding |
| Reports | Report pack, document search (Hermes) | Project margin | 30-day cash view |
| Demo set | Retainer and milestone prompts draft | Period lock, trial balance, utilisation | "Update the milestone amount and invoice" |

Many "supported on Hermes" prompts are not supported on the basic runtime, which is the fallback when Hermes is unavailable.

### 5.8 SaaS platform, onboarding and settings

| ID | Sev | Finding | Evidence | Chk |
|---|---|---|---|---|
| SAAS-01 | High | No company settings: no tenant update endpoint, no legal name, address, tax number, fiscal year, payment terms, numbering or branding. `brand_name` and `brand_logo_url` are never read; the public invoice is branded "Aethos". | `endpoints/tenants.py`; `settings.component.ts:55-160` | R |
| SAAS-02 | High | No onboarding: the feature folder holds only `.gitkeep`; no route, checklist, sample data or import. | `frontend/src/app/features/onboarding/` | ✔ |
| SAAS-03 | High | Signup is not idempotent. A refresh after step 1 returns "email already registered"; signing in gives a read-only tenant with no way to add a card. `incomplete` and `canceled` tenants have no in-app recovery. | `endpoints/auth.py:336-379`; `core/tenant.py:169-176` | R |
| SAAS-04 | High | No password reset, email verification, MFA, SSO or tenant switcher. Invites send no email; the admin relays a temporary password. | `login.component.ts:20-24`; `tenant_users_service.py:157-175` | R |
| SAAS-05 | High | Plan tiles show a Stripe price id, not a price. Plan limits (seats, invoice caps, multi-entity) are advertised and neither enforced nor built. `plan_tier` goes stale after a portal change. | `signup.component.ts:347-353, 590-603`; `webhooks.py:284-292` | R |
| SAAS-06 | Medium | Transactional email covers three reminder types only, raw HTML, fixed sender, no bounce handling. No in-app notifications. | `resend_service.py:31-83` | R |
| SAAS-07 | Medium | No data import; export only for the event ledger and the bank file. Integrations screen is a static roadmap. No public API or outbound webhooks. | `integrations_service.py:11-118` | R |
| SAAS-08 | Medium | Trial badge persists after conversion; `sessionExpired` and `returnUrl` are set and never read; terms and privacy links go nowhere; a deleted tenant can still sign in. | `shell.component.ts:124, 238-241`; `auth.interceptor.ts:103-105` | R |
| SAAS-09 | Medium | No localisation: money pipe hard-codes `en-US`; tenant locale and timezone are stored and unused. No global search. Help guides are admin-only. | `money.pipe.ts` | R |
| SAAS-10 | Low | Settings is about twenty panels on one scrolling page; several data tables have no horizontal scroll on small screens. | `settings.component.ts:46-160` | R |

### 5.9 UI wiring and test coverage

The backend exposes 225 endpoints. No frontend call targets a path that does not exist; the breakage is in parameters, response shapes and missing steps.

| ID | Sev | Finding | Evidence | Chk |
|---|---|---|---|---|
| UI-01 | Critical | Test gates do not protect the UI. CI runs `playwright test --list` only, never the specs; nine `enterprise-*` specs mock the whole API; the real-stack `tests/api` suite is not in CI; the backend e2e file is 51 `xfail` skeletons. This is why P2P-01 and O2C-11 have not been caught. | `.github/workflows/ci.yml:136`; `playwright.config.ts:39`; `tests/e2e/test_engagement_to_cash.py` | ✔ |
| UI-02 | High | Contact detail AR and AP panels never show data: the calls send `client_id` (not a parameter) and comma-separated statuses to a single-value enum filter, and expect `{items}` where the API returns a list. | `client-detail.component.ts:1086-1105`; `invoices_repo.py:57-60` | ✔ (repo) |
| UI-03 | High | Bills list shows the vendor UUID (the response has no name field) and the "Overdue" chip sends a status the enum does not have. | `bills-list.component.ts:292-297, 1045, 1099`; `models/bills.py:72-84` | R |
| UI-04 | High | No pagination, sorting or text search on any data screen. Server caps are silent: 50 (bills, Inbox, payments, journals), 100 (engagements, projects, time), 200 (documents, people), none (invoices, clients). Pickers built from these lists drop rows past the cap. | grep for paginator/sort; endpoint limits | R |
| UI-05 | High | Endpoints with no screen: engagement status, bank-details confirmation, batch list and resume, AR billing runs (four endpoints), time-entry edit and delete, project delete, public-link rotation, audit events and export, per-client collections policy, group member removal, eval candidates, L3 policy, tenant deletion. | endpoint-to-caller match | R |
| UI-06 | Medium | Money is computed with JavaScript floats on values that are submitted: bill and PO lines, manual journal amounts and the balance check, people rates, approval thresholds. | `bills-list.component.ts:1389-1458`; `journal-entries-list.component.ts:2250-2343` | R |
| UI-07 | Medium | Currency defaults to a hard-coded USD on bills, POs and expenses; "today" is the UTC date in twelve places, which is yesterday for Singapore, India and Australia in the morning. | `bills-list.component.ts:1015`; `time-entries-list.component.ts:359` | R |
| UI-08 | Medium | Status labels do not match the database: invoice `voided` is unlabelled (UI handles `void`); bill `partially_paid` and `cancelled` have no label; project chips omit `planning`, the status every new project gets. | `invoices-list.component.ts:500`; `projects-standalone.component.ts:22-26` | R |
| UI-09 | Medium | Client create has four fields (no email, address, tax ID, currency); edit omits billing address, tax ID and payment terms, which the API accepts. | `clients-list.component.ts`; `models/clients.py:41-43` | R |
| UI-10 | Medium | Pay Bills keeps the batch id in memory only; a reload orphans the batch. Its mark-sent error hides the server's actionable message. | `pay-bills.component.ts:308-310` | R |
| UI-11 | Low | No unsaved-changes guard anywhere; slide-over forms close on backdrop click. Forms validate "required" only. | grep `canDeactivate` | R |

Create / read / update / delete by entity (API / UI):

| Entity | Create | Read | Update | Delete, void or archive |
|---|---|---|---|---|
| Client / vendor | Yes / 4 fields | Yes / Yes | Yes / partial | None |
| Engagement | Yes / Yes | Yes / Yes | Status only / **No** | None |
| Project | Yes / Yes | Yes / list only | **None** | Yes / **No** |
| Phase | Yes / Yes | Yes / Yes | Yes / Yes | None |
| Assignment | Yes / Yes | Yes / Yes | None | Yes / Yes |
| Person | Yes / Yes | Yes / Yes | Yes / Yes | Yes / Yes |
| Rate card | Yes / Yes | Yes / Yes | None | None |
| Time entry (ERP) | Yes / Yes | Yes / Yes | Yes / **No** | Yes / **No** |
| Time entry (portal) | Yes / Yes | Yes / Yes | Yes / Yes | Yes / Yes |
| Expense | Yes / Yes | List / Yes | None | None |
| Invoice | Yes / via engagement | Yes / Yes | Approve, send only | None |
| Credit note | Does not exist | | | |
| Payment received | Yes / Yes | List / Yes | None | None |
| Bill | Yes / Yes | Yes / Yes | Approve only | Void / Yes |
| Payment batch | Yes / Yes | Yes / **No** | Blocked at mark-sent | None |
| Purchase order | Yes / Yes | Yes / list | Approve, convert | None |
| Account | **None** | Picker only | None | None |
| Journal | Yes / Yes | Newest 50 | Immutable | Reverse (manual only) |
| Tax code | Yes / Yes | Yes / Yes | Yes / Yes | Deactivate |
| Document | Upload via Nous only | Yes / Yes | Re-extract via Nous only | Yes / Yes |

Test coverage:

| Suite | Size | In CI? |
|---|---|---|
| Backend unit and property | 177 files, about 1,450 tests | Yes (coverage floor 79) |
| Backend real-stack API | 33 files, 182 tests | **No** |
| Backend e2e | 51 tests, all `xfail` skeletons | — |
| Frontend unit | 28 spec files; none for the timesheet portal | Yes |
| Playwright | 39 specs, 154 tests, 114 conditional skips | **Listed only, never run** |

Flows with no real-stack browser test: public invoice render and pay, Pay Bills end to end, expense creation, people, contact edit, journal reversal, engagement activation, dashboard. Services no test names: clients, projects, expenses, procurement, period lock, rate cards, tax rates, timesheet approvals, and the FX refresh worker.

### 5.10 Schema fit

| ID | Sev | Finding | Evidence | Chk |
|---|---|---|---|---|
| SCH-01 | High | No tables for credit notes, payment allocations, bank accounts, milestones, resource allocations, leave, fiscal periods, tax returns, notifications or comments. | migration inventory | R |
| SCH-02 | High | Missing columns the product logic needs: `invoices.amount_paid` and `billing_run_id`; `bills.amount_paid` and `project_id`; `payments.method`; rate and amount on `time_entries`; status on `project_expenses`; tax registration on `tenants`. | `migrations/0007, 0008, 0010, 0012`; `0122:64` | R |
| SCH-03 | Medium | Tables with no writer (always empty): `bank_transactions`, `bank_reconciliation_matches`, `rate_card_client_overrides`, `revenue_recognition_schedules`, `cosec_compliance_obligations`. Dead: `agent_memory_items`. | usage scan | R |
| SCH-04 | Medium | Status values no code sets: invoice `voided`/`overdue`; bill `partially_paid`/`cancelled`; batch `cancelled`; billing run `reviewed`/`invoiced`; procurement `submitted`/`cancelled`; journal `standard`/`reversing`. | status scan | ✔ (invoice) |
| SCH-05 | Medium | Missing uniqueness: tax code per tenant, employee email per tenant, vendor invoice number per vendor, journal number per tenant. `idx_payments_invoice` is declared twice; the tenant-leading version was never created. | `migrations/0004, 0012:36, 0014:32` | R |
| SCH-06 | Medium | Invoice and bill numbers are consumed at draft insert (gaps on abandon), fixed format, no per-year series. | `migrations/0008:143-157` | R |
| SCH-07 | Low | Migration numbering gaps (0023–0026, 0106), no rollbacks, many early migrations not re-runnable. | migration list | R |

---

## 6. Promises in the plan and guides that the product does not keep

- **Invoice delivery:** email with pay button and PDF; branded public page; `/thanks` page; no payment link without Connect (PLAN §8.2–8.4).
- **Invoice void** endpoint and token rotation on void (PLAN §5.2).
- **"All 5 invoice models"** from the drafter (PLAN line 797): only T&M is right.
- **Expense lifecycle and journals** on approval and on billing (PLAN §4.6, §4.8).
- **Pre-bill billing-run screen** with reviewed → approved → invoiced (PLAN line 321).
- **Tax seeded at tenant creation by country**, US state catalogue, tax code mapped to its posting account (PLAN §4.10).
- **FX revaluation reverses on day one of the next period** (PLAN D25); cross-rates computed on the fly (`fx_refresh.py` docstring).
- **Reports multi-currency toggle** (PLAN lines 606, 808).
- **Bills page AI suggestions bar; re-extract; discount capture; NACHA validated before download** (PLAN §11.5, R10).
- **Period lock means everything on or before the latest locked period** (PLAN line 658).
- **User guide:** "Create or import a client"; Settings for "firm and tenant configuration"; "share the public invoice link manually" (the UI never shows it); Pay Bills carries a batch to settled; time and expenses approved before invoicing; People stores managers.
- **Signup tier copy:** seat limits, invoice caps, multi-entity, priority support.

The user guide is candid about several gaps (no invoice email or PDF, no password reset, no partial bill payment, placeholder bank files). Those are known; the items above are not flagged in it.

---

## 7. What a top-class professional-services ERP has that is absent

**Revenue**
- Billing schedules: fixed-fee instalments, milestone billing tied to acceptance, progress billing, cumulative not-to-exceed.
- Pre-bill workbench: write-up and write-down with reasons, hold, transfer, narrative edit, partner approval, realisation.
- Credit notes, write-offs, unapplied cash, multi-invoice receipts, client deposits and trust accounting.
- Branded PDF invoices, email delivery with tracking, client statements, client portal, late fees, dispute and promise-to-pay tracking.
- Revenue recognition tied to invoicing: unbilled and deferred revenue split at posting, automatic schedules.

**Cost**
- Expense reports with policy, mileage, per-diem, mobile capture, reimbursement runs, corporate cards.
- Project-coded bills and POs, subcontractor management, rebill with markup.
- Real payment files (CCD, BACS, ABA, GIRO, NEFT, ISO 20022), stored bank details with change approval, remittance advice.
- Vendor credits, partial and scheduled payments, early-payment discounts, recurring bills, three-way match.

**Finance**
- Configurable fiscal calendar, chart-of-accounts maintenance with roll-ups, ledger dimensions.
- Bank feeds, statement import, reconciliation, cash forecast.
- Tax engine and statutory returns per market, withholding.
- Budgets and forecasts, comparatives, drill-down, export, report packs, opening-balance and migration wizard.
- Fixed assets, payroll journals, multi-entity and consolidation.

**Delivery and people**
- Resource scheduling board, allocations, skills search, bench forecast, leave and holiday calendars.
- Tasks, milestones, templates, baselines, change orders, estimate-to-complete, earned value.
- Timers, mobile timesheets, notes per cell, recall, compliance report, approval routing and delegation.
- Pipeline, estimates, proposals, win-to-project conversion.

**Platform**
- Guided setup with sample data, imports, company profile and branding.
- Password reset, verification, MFA, SSO, emailed invites, tenant switcher.
- Notifications centre, global search, comments and activity feed.
- Integrations (bank, accounting, payroll, calendar, chat), public API, webhooks.
- Localisation per market.

**Agentic**
- Content-based document classification, more types and formats, email-in, per-field confidence, side-by-side review.
- Chat tools for every business action, one catalogue for both runtimes, entity search by name.
- Bank-reconciliation, cash-application, staffing and change-order agents; a real billing-run agent.
- Inbox assignment, snooze, due dates, bulk actions; alerts that lead to an action.
- A learning loop that uses corrections (vendor-specific coding defaults), real evals, and a working promotion gate.

---

## 8. What works well

- **Posting discipline.** Every journal goes through one function, a guardian and an atomic RPC; balance and immutability are enforced in the database.
- **Vendor bill path.** Extraction, vendor matching, duplicate guard, account suggestions, FX at approval, void with reversing journal.
- **Multi-currency on receivables.** Rates frozen at approval, realised FX on receipt.
- **Month-end close.** Checklist, reconciliation gates, overrides with audit, close package.
- **Manual journals.** Threshold approval, reasons, multi-currency, reversal.
- **Human-in-the-loop model.** Suggestions are immutable, decisions are recorded, corrections are captured.
- **Audit trail.** Hash-chained financial events on posting and on lock and unlock.
- **Breadth of read packs** on the Hermes side for finance operations, collections, payment risk and close.
- **The user guide** is honest about many of its own gaps.

---

## 9. Relation to the first review

| First review | This review |
|---|---|
| FUNC-01 Pay Bills cannot complete | Root cause confirmed: P2P-01 |
| FUNC-02 Run Billing creates nothing | O2C-15 |
| FUNC-03 Milestone and mixed billing | O2C-04, O2C-05 (and capped, retainer: O2C-06, O2C-07) |
| FUNC-04 Classification by filename and fixtures | AGT-04 |
| FUNC-05 Draft invoice can be sent | O2C-23 |
| FUNC-06 `automation_schedules` unwired | AGT-10 |
| FUNC-07 Approvals that materialise nothing | AGT-01, AGT-02, AGT-03 |
| FUNC-08 Known gaps (#516–#519) | O2C-10, P2P-04, SAAS-02, SAAS-04 |
| FUNC-09 Auto-approved ERP time; expenses unapproved | PSA-05, P2P-04 |

Everything else here is new.

---

## 10. Recommended order

1. **Stop wrong money** (O2C-02 to O2C-09, P2P-02, R2R-02, R2R-03, O2C-17): double-billing, billing arrangements, refunds, duplicate-receipt journals, AP FX, FX refresh, accrual double-count.
2. **Unblock the flows** (O2C-01, P2P-01, P2P-03, O2C-14, O2C-11): lifecycle, Pay Bills, receipts, collections email, public invoice.
3. **Close the loop with the client** (O2C-10, O2C-12, SAAS-01): invoice email and PDF, void and credit note, company profile and branding.
4. **Make the numbers trustworthy** (R2R-01, PSA-01, PSA-03, O2C-16): paged ledger reads, project P&L, one definition each for utilization, WIP and bill rate.
5. **Expenses and tax foundations** (P2P-04, TAX-01 to TAX-05, R2R-05): expense lifecycle and GL, tax codes in provisioning with account mapping, fiscal calendar.
6. **First-day experience** (SAAS-02 to SAAS-05): onboarding, imports, password reset, invites, plan prices.
7. **Then breadth**: bank reconciliation, resource planning, statutory returns, chat tools for every action, integrations.

The companion implementation plan sets out the changes for each step by layer.

## 11. Production validation (2026-12-20)

Read-only, through the Hostinger connector: the server's container list and the most recent log lines of the `aethos-ps` project (up to 300 per service; API lines span 13–18 December, worker lines 19–20 December). I read the logs by collapsing repeats and searching for errors and the relevant workers, not line by line. The connector has no SQL access; the database was checked separately, below.

**Confirmed in production**

| Finding | What the server shows |
|---|---|
| R2R-02 FX refresh | `fx_refresh_worker` ran 2026-12-19 08:00 UTC, logged `Could not find the 'fetched_at' column of 'fx_rates'`, returned `updated=0 … errors=1`, and the job ended with status Success. The API logged "FX rate for GBP→USD on 2026-06-30 is 42 days old (using rate from 2026-05-19)". Rates in use are the May seed. |
| AGT-03 autonomy promotion | `autonomy_promoter_worker` ran 2026-12-20 02:00 UTC: `promotions_proposed: 0, demotions_applied: 0`. Consistent with the gate that cannot open; not proof on its own. |
| PSA-10 / AGT-05 swallowed errors | `project_health_worker` ran 2026-12-19 07:00 UTC and logged "failed to fetch engagement context", "…engagement invoices" and "…billing terms" several times, then reported success with `total_alerts_created: 0`. The health checks are failing on their own queries in production and nothing surfaces it. |
| Agent autonomy fixed at level 2 (AGT-09) | Every suggestion logged carries `autonomy_level: 2`. |

**New findings from the server**

| ID | Sev | Finding |
|---|---|---|
| LIVE-01 | High | Vendor-invoice extraction ran on `liquid/lfm-3-1.7b:free` (reached through the `openrouter/free` fallback), returned no usable JSON, and was saved as a zero-confidence draft flagged as a suspected injection. The free-model chain can silently produce empty extractions; the paid fallback was not reached. |
| LIVE-02 | Resolved | The server's last migration run was 2026-09-03 and ended at `0122`, but the database carries the `erp_member_only` policy that `0123` adds, so `0123` was applied another way. The gap is that the deploy step is not what applies migrations. |
| LIVE-03 | Medium | Several agent log lines carry an empty `tenant_id`, so those events cannot be traced to a tenant. |
| LIVE-04 | Medium | The API logged a worker process dying and restarting three times in five days (14, 17 and 18 December). Cause not visible in the captured lines. |
| LIVE-05 | High | The database holds one tenant, created 2026-12-13, and every invoice, bill, journal and chat message dates from 13–14 December. The logs show test email domains. The production database currently contains seed and automated-test data only, and automated tests are being run against it. |

**Corrections to what the documents assumed**

- **Which database production uses.** The server runs a self-hosted Supabase stack named `supabase-aethos` (Postgres 15), but the connection in the local `.env` points to a Supabase cloud project (Postgres 17.6). The cloud database matches what the production logs show (one tenant, no `fetched_at` column, rates dated 2026-05-19), so Aethos PS production appears to use the cloud project and the self-hosted stack appears to belong to the sister product. I could not see the server's own environment, so this is an inference. If it is right, local development and production share one database, which is the open item A2 from the September launch-gap plan.
- **No Hermes container runs in the `aethos-ps` project.** The runtime default is `hermes_agent`; unless Hermes runs outside Docker on the host (the install script uses a system service), chat is running on the built-in fallback, where many prompt-library entries are unsupported (section 5.7).
- **Deployed build** is commit `ead87c4`, two test-only commits behind the `main` reviewed here; no finding is affected.

**Passed to the security review** (not functional, noted because it was visible): the database pooler (ports 5432 and 6543), the Supabase gateway (8000 and 8443) and an unrelated automation tool (32768) are published on all interfaces, and the server has no firewall group attached. This should be added to the first review as an infrastructure finding.

### Database check (2026-12-20)

Aggregate `SELECT` queries only, run once through the connection in the local `.env`. The session did not accept the read-only setting I requested (the pooler ignores it), so read-only rests on the queries themselves: all were `SELECT`. No names, emails or document contents were read. The database holds one tenant (US, USD), 31 engagements, 24 invoices, 18 bills and 38 journal lines, so this is pilot-scale data and several findings have nothing to show yet.

**Confirmed in the data**

| Finding | Result |
|---|---|
| O2C-01 lifecycle | 20 of 31 engagements are `draft`; 20 of 29 projects are `planning`. Two-thirds of the work is in states the billing and health logic ignores. |
| O2C-02 time not linked | 24 invoice lines; none carries a time-entry or expense link. No time entry has ever reached `billed` (10 entries, all unbilled or non-billable, none approved). |
| O2C-23 invoices without a ledger entry | **18 of 21 sent or paid invoices have no journal. Traced (see below): all 18 were sent while still draft**, which the send endpoint allows. Receivables in the ledger are 13,500.00 against 34,440.00 of open invoices. |
| O2C-08 refunds | `payments` has the positive-amount checks and the unique payment-intent key in the live schema; a refund row would be rejected. No refund has occurred yet. |
| O2C-14 collections email | 40 clients: 18 have `billing_email`, 12 have an email inside `billing_address`. The worker reads only the second, so it misses clients that have only the first. The mismatch is real; it is partial, not total. |
| P2P-01 Pay Bills | Five payment batches exist, all `draft`, none with bank details confirmed. No bill has ever reached `paid`. |
| P2P-04 expense FX | The one expense on file is in a foreign currency with `base_amount` equal to the foreign amount. |
| P2P-06 PO match | The live constraint lacks `line_mismatch` and `service_period_mismatch`. |
| R2R-02 FX rates | Twenty currency pairs, one row each, all dated 2026-05-19. `fx_rates` has no `fetched_at` column. Nothing has been written since the seed. |
| TAX-02, TAX-03 | 13 system tax codes exist; none is mapped to a ledger account. None of 18 bill lines carries a tax code. |
| AGT-03 autonomy | Three autonomy settings, all level 2, none with an eval pass. Suggestions are `pending` (130), `approved` (42) or `rejected` (4); `approved_with_edits` never appears. |
| AGT-05 | Tables `expenses` and `collection_activities` do not exist. |
| NOUS-01 | `rate_card_lines` has no `engagement_id`, `employee_id`, `currency` or `effective_date`. |
| SCH-03 empty tables | `bank_transactions`, `bank_reconciliation_matches`, `revenue_recognition_schedules`, `rate_card_client_overrides`, `agent_memory_items` and `automation_schedules` all hold zero rows. |
| SCH-05 index | `idx_payments_invoice` is on `invoice_id` alone. |
| SAAS-01 branding | The tenant has no brand name or logo. |
| PSA-04 | Two of six people are linked to a user; there are seven tenant users. |

**Resolved or corrected**

- **TAX-01:** the system tax codes are present in this database (13 rows), so the seed has been applied here. The gap that remains is that provisioning does not create them and a re-run would duplicate them.
- **Time zone column:** seven of ten time entries carry `Europe/London`, so the column is not always `UTC` as the audit reported.
- **Journal type:** two manual journals carry `standard`; only `reversing` is never used.
- **Expense fields:** the one expense has an employee and is marked reimbursable, so those fields can be populated (most likely by a seed script); no application path was found that sets them.
- **Double billing (D1) and fixed-fee over-billing (D2a):** no rows found. Six fixed-fee engagements have more than one live invoice but none exceeds its fee by this check, which skips engagements with no fee amount recorded. The defect is in the code; the data does not yet show damage.

**New findings from the database**

| ID | Sev | Finding |
|---|---|---|
| LIVE-06 | High | Schema drift between the database and the migration files. `invoices.billing_run_id` exists in the database but no migration creates it. `billing_runs.approved_at` is defined in migration `0122` but is absent from the database (the table existed before `0122`, which uses "create if not exists"). A database rebuilt from migrations would not match production. |
| LIVE-07 | High | Payables did not tie (control 8,892.10 against 4,753.10 of open bills). **Traced and explained** below: two seeded GBP bills with no base total, and a manual accrual credited straight to the AP control account. |
| LIVE-08 | Medium | 55 open `finance_ops_escalation` tasks and 130 pending suggestions. The scheduled manager is filling the Inbox with items that, when approved, do nothing (AGT-01). |
| LIVE-09 | Info | Postgres is 17.6; the project documents say 15+. No functional issue seen. |

### Trace of the two ledger breaks (2026-12-21)

Read-only transaction (confirmed `transaction_read_only = on`), `SELECT` only, ids and amounts only.

**Invoices with no journal.** All 18 share one pattern:

- Every one is a fixed-fee invoice on an engagement still in `draft`, created on 13 or 14 December, dated 1 or 2 January 2025, for 1,250.00 or 990.00, with one line each. That repetition is an automated test run.
- Each has a sent time and a public link but no base-currency total. Approval is the step that sets the base total and posts the receivable, so none was ever approved: they went from draft straight to sent.
- This is finding O2C-23 (the send endpoint accepts a draft) happening 18 times, and finding O2C-01 (engagements stuck in draft) in the same records. The test suite exercises the path and nothing fails.
- The three invoices that do have journals (`INV-1001` to `INV-1003`) come from the seed script. Two are in GBP and their journals carry the GBP amount as the USD base amount, with no base total on the invoice: the seed posts unconverted figures.

**Payables difference of 4,139.00.** Fully explained:

| Part | Amount | Cause |
|---|---|---|
| Two seeded GBP bills (`BILL-1001`, `BILL-1002`) | 3,389.00 | Their journals are in the control account, but the bills have no base total, so a sum of open bills in base currency leaves them out. Their journals also carry GBP amounts as USD base amounts. |
| One manual accrual | 750.00 | A manual journal credited account 2000 directly. Nothing stops a manual journal posting to a control account, so the control account no longer equals the sub-ledger. |
| Eleven bills approved through the product | 0.00 | Each has exactly one journal equal to its base total. The product path ties. |

No approved bill lacks a journal, and no bill has two.

**What this adds**

| ID | Sev | Finding |
|---|---|---|
| LIVE-10 | High | Manual journals can post to control accounts (AR 1200, AP 2000). One has. Control accounts should accept postings only from their sub-ledger, or require a counterparty on the line. |
| LIVE-11 | Medium | The seed script writes foreign-currency invoices and bills with unconverted base amounts and no base totals. Demo data therefore shows wrong multi-currency balances and hides real FX defects. |
| LIVE-12 | Medium | Test runs leave records in production that can never be corrected (sent, never approved, no void). They need a cleanup path, and the tests need their own database. |

**Still open:** the PostgREST row cap. It is not readable from the database; with 38 journal lines nothing truncates today.

---

⚠ DRAFT ONLY — Requires review and approval by a qualified Alvarez and Marsal professional before use.

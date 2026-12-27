# Aethos PS — Functional Implementation Plan

**Date:** 2026-12-18 · **Companion to:** `AETHOS_PS_FUNCTIONAL_REVIEW_2026-12-18.md` · **Sits alongside:** `AETHOS_PS_IMPLEMENTATION_PLAN_2026-12-18.md` (security, roles, Hermes, platform admin)

Finding IDs (`O2C-02`, `P2P-01`…) refer to the functional review, where each has its evidence. This plan says what to change, layer by layer, and in what order.

---

## 1. How to read this plan

- **Twelve workstreams, FA to FL.** FA to FD fix what exists. FE to FL add what is missing.
- **Each item lists changes by layer:** database, API and services, UI, agents and Nous, tests, logging and observability. A dash means no change in that layer.
- **SQL is a sketch**, not a tested migration. Migration numbers are assigned when the work is picked up; the first plan already proposes `0124`.
- **Sizes** are engineering effort for one person who knows the code: S = up to 2 days, M = 3–5 days, L = 1–2 weeks, XL = more than 2 weeks.
- **Nothing here has been built or run.** Per the project rules, each item needs a GitHub issue before code, and the items marked **ADR** need an architecture decision and Founder approval first.

### Sequence

| Phase | Weeks | Workstreams | Outcome |
|---|---|---|---|
| 0 | 1 | FA | CI actually runs the browser and real-stack tests, so later fixes stay fixed |
| 1 | 2–4 | FB | No flow produces wrong money |
| 2 | 4–6 | FC | Every flow in the user guide can be completed from the UI |
| 3 | 6–9 | FD, FE | A client can receive, pay and be credited; reports agree with each other |
| 4 | 9–13 | FF, FG, FH | Expenses, tax foundations and fiscal calendar, AP completeness |
| 5 | 13–18 | FI, FJ | First-day experience; time, people and project financials |
| 6 | 18+ | FK, FL | Bank and cash; agent and chat coverage; resource planning; statutory returns |

**Decided 2026-12-24:** this plan runs first and the security plan follows (register DEC-04). One builder works one issue and one PR at a time, reviewed by the owner (DEC-03, DEC-01). The current Supabase project and Hostinger deployment are the dev and test environment; production is chosen later (DEC-07), so week numbers are an order, not a calendar. Security containment (WS-A) must be complete before any real tenant data is loaded. FK (chat tools) depends on the security plan's "one tool catalogue" item (D1). Decisions are tracked in `AETHOS_PS_DECISIONS_AND_DESIGN_REGISTER_2026-12-24.md`.

---

## 2. FA — Make the tests guard the product (week 1)

The two worst user-facing defects (Pay Bills, public invoice) survive because no automated check exercises the real UI against the real API (UI-01).

| # | Change | Layer detail | Size |
|---|---|---|---|
| FA1 | Run Playwright in CI against a real stack | **CI:** add a job to `.github/workflows/ci.yml` that points at the dev Supabase project used in `.env` (decided 2026-12-24, DEC-08; keys held as GitHub secrets), checks that all migrations are applied, starts API, worker and both web apps, then runs `npx playwright test` (not `--list`). Each run creates its own tagged test tenant, seeds it with `scripts/seed_demo_v2.py`, and deletes it at the end; runs are queued (one at a time) because they share a database. **Tests:** tag the nine API-mocked `enterprise-*` specs `@mocked` and keep them, but do not count them as closure evidence. | M |
| FA2 | Run `backend/tests/api` in CI | Same stack as FA1; `uv run pytest tests/api -q`. Add the missing domains: clients, employees, projects, expenses, procurement, timesheet, close, tenant users. | M |
| FA3 | Replace the 51 `xfail` skeletons | `backend/tests/e2e/test_engagement_to_cash.py`: implement one real test per billing arrangement (seven), each asserting invoice lines, journal lines and time/expense billing status. These become the regression net for FB. | L |
| FA4 | Contract test between UI models and API models | Generate TypeScript types from the FastAPI OpenAPI document (`openapi-typescript`) into `frontend/src/app/core/api-types.ts`; make the public-invoice, bills and client components use them. `npm run typecheck` then fails on any field drift such as O2C-11 and UI-03. | M |
| FA5 | Golden-ledger property tests | `backend/tests/property`: for every posting path, assert (a) base debits equal base credits, (b) the sub-ledger total equals the control-account balance in base currency, (c) re-running the same operation creates no second journal and no missing one. Catches P2P-02, O2C-09, R2R-03. | M |
| FA6 | Reduce conditional skips | 114 `test.skip` calls depend on missing tokens or keys. Provide the CI secrets for auth and Stripe test mode; report skipped count as a CI metric and fail if it rises. | S |


### FA7 — Findings from the production check (2026-12-20) · S each

| # | Finding | Change |
|---|---|---|
| FA7a | LIVE-02 | `0123` is applied, but not by the deploy step (its last run was 2026-09-03). Make the deploy workflow apply migrations every time and fail when the repo holds migrations the database lacks. |
| FA7b | R2R-02, PSA-10 | A periodic job that records errors must end as Failed, not Success: raise from `fx_refresh_worker` and `project_health_worker` when any step errors, so the queue and alerts see it. Log the exception text in the project-health warnings (currently only "failed to fetch"). |
| FA7c | LIVE-01 | Treat an empty or unparseable model reply as a failed attempt and move to the next model in the chain; never save a zero-confidence draft from an empty reply. Keep the free-first model chain (decided 2026-12-24: use free models as much as possible; provider choice DEC-41 is deferred). Skip models that return empty replies twice in a row for the rest of the run. Record the model used on the suggestion. |
| FA7d | LIVE-03 | Require `tenant_id` in `suggestion_writer` log context; fail the eval gate if a log record on an agent path lacks it. |
| FA7e | LIVE-04 | Capture the exit reason of the API worker process (memory limit or unhandled exception) and alert on restarts. |
| FA7f | Environment | **Decided 2026-12-24 (DEC-07):** the Supabase project in `.env` and the Hostinger deployment are dev and test. No separation work now. Add a launch prerequisite: a production Supabase project and deployment, with WS-A complete, before the first real tenant. |
| FA7g | LIVE-06 | Reconcile schema drift: dump the live schema, diff it against a database built from migrations, and add a migration that brings the files in line (`invoices.billing_run_id`, `billing_runs.approved_at` and whatever else the diff shows). Add the diff as a deploy gate. |
| FA7h | O2C-23, LIVE-12 | Traced: the 18 invoices with no journal were all sent while draft, by automated test runs. Make `send_invoice` require `approved` (one-line change in `invoices_service.py:744`) and add a test that sending a draft returns 409. Then reset the tenant (decided 2026-12-24, DEC-09): a script that deletes the tenant's transactional rows and re-seeds through the service layer. The script is shown to the owner and run only on their confirmation. |
| FA7j | LIVE-10 | Block direct postings to control accounts. Add `accounts.is_control BOOLEAN`; set it for 1200 and 2000 (and tax and retainer controls later). `accounting_guardian` rejects a manual journal line on a control account unless it carries a client or vendor id and a document reference. Add an hourly check that each control balance equals its sub-ledger. Reclassify the existing 750.00 accrual to an accrued-liabilities account by reversing journal. |
| FA7k | LIVE-11 | Seed scripts must create foreign-currency documents through the service layer (so base totals and FX rates are set) or compute base amounts with the seeded rate. Add an assertion at the end of each seed script that AR and AP control balances equal their sub-ledgers. |
| FA7l | LIVE-05, LIVE-12 | Tests share the dev Supabase project (DEC-08). Tag every test tenant (`tenants.is_test`), delete it at the end of the run, and add a purge script for leftovers older than a day. Specs run only against a tenant created by the run. |
| FA7i | LIVE-08 | Stop the scheduled manager creating escalations for items that have no action; bulk-close the 55 open escalations once FC4 gives them an acknowledge path. |

**Observability:** publish test counts (run, skipped, mocked) on each CI run. **Definition of done:** a PR that reintroduces P2P-01 or O2C-11 fails CI.

---

## 3. FB — Stop wrong money (weeks 2–4)

Each item ends with a repair step, because tenants may already hold wrong data. Run the detection queries in §15 before deciding what to repair.

### FB1 — Link every invoice line to its source and mark it billed (O2C-02, O2C-03) · L

| Layer | Change |
|---|---|
| Database | New `invoice_line_sources (id, tenant_id, invoice_line_id FK, source_type CHECK IN ('time_entry','expense','milestone','retainer','fixed_fee_instalment'), source_id UUID, quantity NUMERIC(10,2), amount NUMERIC(15,2))` with `UNIQUE (source_type, source_id)` where the source may be billed once. Add FKs on `time_entries.invoice_id` and `project_expenses.invoice_id`. |
| Services | `invoice_drafter_agent._draft_tm_lines`: keep the role/rate grouping for display but emit the list of entry ids per line. `invoices_service.create_invoice`: write `invoice_line_sources`; reject a source that is unapproved, already linked, or soft-deleted. `approve_invoice`: set `time_entries.billing_status='billed'` and `project_expenses.billing_status='billed'` from the sources table (one statement each). Void (FD3) reverses it. |
| API | `InvoiceLineCreate` accepts `source_ids: list[UUID]`. Draft endpoints stay read-only (see FB3). |
| UI | Engagement drawer: list only approved, unbilled time; show billable expenses with a checkbox. |
| Agents / Nous | `draft_invoice` tool returns the count of entries and expenses covered. |
| Tests | FA3 tests: draft twice in a row; the second draft must be empty. |
| Logging | Log `invoice.sources_linked` with counts; alert if an invoice is approved with zero sources on a T&M engagement. |
| Repair | Query D1 in §15 lists time and expenses that appear on more than one non-void invoice. Fix by credit note (FD3), not by editing. |

### FB2 — Correct the four billing arrangements (O2C-04 to O2C-07) · XL · **ADR**

| Layer | Change |
|---|---|
| Database | `billing_schedule_items (id, tenant_id, engagement_id FK, kind CHECK IN ('instalment','milestone','retainer_period'), label, due_date, amount NUMERIC(15,2), currency CHAR(3), phase_id NULL, status CHECK IN ('planned','ready','invoiced','cancelled'), invoice_id NULL)`. `engagement_billing_terms`: add `cap_scope CHECK IN ('engagement','period')`. `invoices`: add `billing_run_id`. Retainer ledger: add `journal_entry_id`; add account 2250 "Client Deposits" to the seed chart. |
| Services | **Fixed fee:** draft only `ready` instalments not yet invoiced; if none exist, refuse with a clear message instead of billing the full fee. **Milestone:** draft from `billing_schedule_items` of kind `milestone` marked `ready` (set when the linked phase is completed or by the user). **Capped:** compute billed-to-date for the engagement from approved and later invoices, bill only the remaining headroom, and return the overflow as a proposed write-down line. **Retainer draw:** a deposit is created when a retainer invoice is paid (DR Bank / CR 2250); a draw at approval posts DR 2250 / CR AR offset; a draw can never exceed the balance. Record the draw at approval, not at draft, and stop matching on the description text. |
| API | CRUD for `/engagements/{id}/billing-schedule`. `PATCH /engagements/{id}/billing-terms`. |
| UI | Engagement detail: "Billing schedule" tab (instalments, milestones, mark ready); retainer balance card with deposit and draw history; cap usage bar. |
| Agents / Nous | Engagement-letter agent extracts instalments and milestones into the schedule. New tool `update_billing_schedule` (propose). This makes the "update the milestone amount and invoice" prompt work. |
| Tests | One FA3 test per arrangement, including a second-month run. |
| Logging | Emit `billing.cap_headroom` and `retainer.balance` per engagement after each invoice; alert on a negative retainer balance. |
| Repair | Query D2 lists fixed-fee engagements invoiced for more than the fee, capped engagements over cap, and negative retainer balances. |

### FB3 — Make draft endpoints side-effect free (O2C-06) · S

Remove `_mark_capped_overflow_non_billable` from the drafting path. Move the write-down to invoice approval, recorded as a `write_down` source row with a reason. Add a unit test asserting the draft endpoints issue no writes (mock the client and assert no `update`/`insert`).

### FB4 — Refunds that persist (O2C-08) · M

| Layer | Change |
|---|---|
| Database | New `payment_refunds (id, tenant_id, payment_id FK, amount NUMERIC(15,2) CHECK (amount > 0), base_amount, currency, stripe_refund_id TEXT UNIQUE, reason, journal_entry_id, refunded_at)`. Keep `payments.amount > 0`. |
| Services | `stripe_checkout_payments`: insert the refund row first inside the same unit as the journal (journal reference = refund id); then recompute invoice status from payments minus refunds. Support partial refunds. |
| API | `POST /payments/{id}/refund` for manual refunds (approver and above; routed through approval policy). |
| UI | Payments list and invoice detail: refund action, refund history. |
| Tests | Webhook replay test: `charge.refunded` twice yields one refund and one journal. |
| Logging | The webhook must return a non-2xx if the handler fails, so Stripe retries. Alert on any `charge.refunded` older than one hour with no `payment_refunds` row. |
| Repair | Query D3: refund journals with no matching refund row and an invoice still `paid`. |

### FB5 — One journal per business event (O2C-09, R2R-11) · M · **ADR** (amends ADR 0001)

| Layer | Change |
|---|---|
| Services | `post_journal` takes a required `idempotency_key` from the caller, built from the business event: `payment:{payment_id}`, `invoice:{id}:approve`, `bill:{id}:approve`, `bill_payment_item:{id}`, `refund:{id}`, `manual:{request_id}`. Keep the content hash only as a fallback for legacy callers, and log when it is used. Receipt journals reference the payment id, not the invoice id. |
| Database | Make `ux_journal_entries_idempotency_key` unique on `(tenant_id, idempotency_key)`. Replace `JE-<hex>` with a per-tenant gapless sequence: `journal_number_sequences (tenant_id, fiscal_year, last_value)` taken inside the posting RPC; add `UNIQUE (tenant_id, entry_number)`. |
| Tests | Two equal receipts on one invoice on one day produce two journals. |
| Repair | Query D4: payments with no journal referencing them. |

### FB6 — Payables in foreign currency (P2P-02) · M

| Layer | Change |
|---|---|
| Services | `bill_payments_service.settle_batch`: for each item, DR 2000 at the bill's booked base amount, CR 1100 at the settlement-date base amount, and post the difference to 7900 Realised FX. Extend `fx_gain_loss_service` with `realise_ap()`, mirroring the receivables path. Re-check each bill is still `approved` before posting (also closes P2P-05). Make the loop per-item atomic with a per-item idempotency key (FB5). |
| Database | `bill_payment_items`: add `base_amount`, `fx_rate_id`, `realised_fx_amount`, `journal_entry_id`. |
| UI | Settlement summary shows the FX difference per item. |
| Tests | FA5 property test: after settlement the base AP balance for the bill is zero. |
| Repair | Query D5: paid foreign-currency bills with a non-zero base residual in 2000; correct with a manual journal to 7900. |

### FB7 — FX rates that refresh (R2R-02) · S

| Layer | Change |
|---|---|
| Worker | **Confirmed failing in production on 2026-12-19** (`fetched_at` column missing; job still reports success). `fx_refresh.py`: remove `fetched_at` from the row (or add the column), stop writing same-currency rows; write only columns that exist. Backfill rates from 2026-05-20 to today in one run after the fix. Also compute and store cross pairs among the five launch currencies from the USD pivots. Raise on a failed upsert instead of returning `updated=0`. |
| Services | `domain/fx.py`: same currency returns 1 without a lookup; if a direct pair is missing, triangulate through USD. |
| UI | Settings → FX: show the date of the latest rate per pair and a stale warning; allow a tenant override rate for a date (new `tenant_fx_rate_overrides`). |
| Observability | Metric `fx_refresh_rows_written`; alert if zero for 36 hours or if the newest rate is more than three days old. |
| Tests | Add the missing unit test for the worker against the real constraint. |

### FB8 — Accruals and revaluations that reverse; recognition that does not double-count (R2R-03, R2R-04, O2C-17) · L · **ADR**

| Layer | Change |
|---|---|
| Database | `journal_entries`: use the existing `entry_type='reversing'` and `original_entry_id`; add `auto_reverse_on DATE`. Add accounts 1250 "Unbilled Revenue (WIP)" and 2250 (FB2) to the seed chart and to existing tenants by migration. |
| Services | **WIP accrual:** DR 1250 / CR 4000, with `auto_reverse_on` the first day of the next period. **FX revaluation:** same auto-reverse. A small worker (or the close scheduler) posts due reversals through `post_journal`. **Recognition:** decide one model per arrangement and enforce it: T&M recognises at invoice; fixed fee and milestone recognise by schedule, with invoice approval crediting 2200 Deferred Revenue (not 4000) when the engagement has a recognition schedule. `revenue_recognition_schedule_service.create_schedule` is called when such an engagement is activated. |
| UI | Close screen: "Reversals due" list; the FX remeasurement button that is currently missing. |
| Agents | Proposal payloads carry `auto_reverse_on` and the materialiser honours it. |
| Tests | Accrue, reverse, invoice: revenue for the period equals the invoice amount, once. |
| Repair | Query D6: approved accrual and revaluation journals with no reversal. |

### FB9 — Small money defects · M in total

| Finding | Change |
|---|---|
| O2C-13 | Checkout handler: compare `amount_total` with the open balance; excess goes to unapplied cash (FH1) or is flagged. Create the Payment Link for the balance, not the total. |
| O2C-19 | Apply tax to the net taxable base per rate; drop `ck_il_tax_amount_pos` in favour of a sign-consistency check. |
| O2C-18 | Revenue account per line from `service_catalogue.revenue_account_id`, defaulting to 4000. |
| R2R-14 | Stripe receipts: DR 1150 Stripe Clearing gross; payout reconcile moves net to Bank and fees to 6xxx. Never swallow a failed journal: fail the webhook. |
| NOUS-01 | Fix `update_rate_card` to write to a real structure (FJ2), or remove the tool until then. |
| P2P-04 (part) | Convert expense `base_amount` with the FX rate at expense date. |

---

## 4. FC — Unblock the flows (weeks 4–6)

| # | Finding | Database | API and services | UI | Size |
|---|---|---|---|---|---|
| FC1 | O2C-01 lifecycle | `projects`: add `project_manager_id`. Allowed-transition table in code. | `PATCH /engagements/{id}` (fields and terms) and existing `/status` with transition guards. New `PATCH /projects/{id}`. Activating an engagement activates its `planning` projects. Letter-approved engagements default to `active` when the reviewer ticks "Activate". | Status menus on engagement and project; edit forms; add `planning` chip. | M |
| FC2 | P2P-01 Pay Bills | `bill_payment_batches`: `cancelled_at`, `cancelled_by`. | Add `POST /batches/{id}/cancel` and `DELETE /batches/{id}/items/{item}`. Keep the confirmation gate. | Wizard step "Confirm bank details" calling `confirm-bank-details`; show the server's 409 text; "Resume batch" list from `GET /batches`; persist batch id in the route. | M |
| FC3 | P2P-03 receipts | — | `_materialise_expense`: raise 422 when the project is missing instead of returning success. | Inbox edit drawer for expenses gains project, employee, billable and reimbursable fields; project suggested from the uploader's recent time. | S |
| FC4 | AGT-01, AGT-02 Inbox no-ops | `hitl_tasks.kind` stays free text; add `task_class CHECK IN ('action','alert','decision')`. | `_materialise`: unknown kind returns 422. Alerts get an explicit `acknowledge` path with optional follow-up action (draft invoice, open project). `promote_autonomy` and `autonomy_demotion` get real materialisers that update `agent_autonomy_settings`. | Alerts tab keyed on `task_class='alert'`; buttons "Acknowledge" and "Take action" in place of Approve. | M |
| FC5 | O2C-14 collections | — | Worker reads `billing_email`, then primary contact; quotes the open balance; skips invoices on hold. | Client form: billing email required for clients with sent invoices. | S |
| FC6 | O2C-11 public invoice | — | `PublicInvoiceResponse`: add `tenant_name`, `tenant_logo_url`, `client_name`, `amount_paid`, `balance_due`, line currency; refuse draft invoices. | Bind to the generated types (FA4); add `/p/:token/thanks` route. | S |
| FC7 | O2C-15 billing run | Use `billing_runs.reviewed/invoiced`, `approved_by`, `invoiced_at`; `invoices.billing_run_id` (FB2). | Fix actor to `current_user.user_id`; set due dates from terms; cover every arrangement using FB2 schedules; surface per-engagement failures instead of swallowing them. | New `/app/billing-runs` pre-bill screen (review lines, hold, approve, generate); move Pay Bills to `/app/pay-bills` and fix the nav label. | L |
| FC8 | UI-02, UI-03, P2P-12 | — | `GET /invoices` and `GET /bills`: accept `client_id` and a status list (`.in_`); return `vendor_name`; add a computed `overdue` filter. Remove `GET /bills/aging` or delegate to reports. | Contact panels and bills list use the new parameters. | S |
| FC9 | P2P-04 general expense | `project_expenses.project_id` nullable (table renamed in FF1). | Accept overhead expenses. | — | S |
| FC10 | P2P-06 PO matching | Widen `ck_bills_po_match_status` to include `line_mismatch`, `service_period_mismatch`. | Line matcher nets earlier bills per PO line so progress bills match; void releases PO consumption (P2P-10). | Bill detail shows the mismatch reason. | M |
| FC11 | PSA-04 link user to person | `UNIQUE (tenant_id, user_id)` on `employees`. | `POST /employees/{id}/link-user`; `invite_tenant_user` optionally creates the person. | People: "Link to user" action. | S |
| FC12 | PSA-08, PSA-07 (part) | — | Reject requires a reason; rejected rows return to draft on resubmit without an edit. | Replace `window.prompt` with a dialog; cancel cancels. | S |
| FC13 | PSA-05 time approval | — | ERP time is created `submitted` unless the tenant setting "auto-approve ERP time" is on; approver cannot approve own time. | Time list: status column, edit and delete; approvals filtered to the approver's reports or projects (FJ4). | M |

**Logging:** every 409 and 422 on these paths logs the business reason code, so support can see why a flow stopped.

---

## 5. FD — Close the loop with the client (weeks 6–9)

### FD1 — Company profile and branding (SAAS-01, TAX-05) · M

| Layer | Change |
|---|---|
| Database | `tenants`: add `legal_name`, `registered_address JSONB`, `tax_registration_number`, `tax_registration_scheme`, `company_number`, `default_payment_terms_days`, `invoice_prefix`, `invoice_footer`, `fiscal_year_start_month SMALLINT DEFAULT 1`, `reply_to_email`. Use existing `brand_name`, `brand_logo_url`. |
| API | `PATCH /tenants/current` (owner and admin). Logo upload to a public-read storage path with size and type limits. Base currency change allowed only before the first posted journal. |
| UI | Settings → Company (first tab). Settings split into tabs with deep links (SAAS-10). |
| Agents | Tenant profile added to the context given to drafting agents (name and terms only, no tax IDs to the model). |

### FD2 — Invoice PDF and email (O2C-10) · L

| Layer | Change |
|---|---|
| Services | `invoice_pdf_service`: render an HTML template to PDF (WeasyPrint in the API image). The template shows supplier and customer legal names, addresses, tax numbers, line tax, totals in invoice currency, and bank or pay-link instructions. Store the PDF in `documents` linked to the invoice. `send_invoice`: require `approved`; email through Resend with the PDF attached and a pay button; record a `sent_to`, `sent_at`, message id. |
| Database | `invoice_deliveries (id, tenant_id, invoice_id, channel, recipient, provider_message_id, status, opened_at, bounced_at)`. Email templates table (see FI5). |
| API | `GET /invoices/{id}/pdf`; `POST /invoices/{id}/send` takes recipients, cc, message. Resend webhook `POST /webhooks/resend` updates delivery status. |
| UI | Send dialog with preview; delivery status and "Copy public link" on the invoice; PDF download on the public page. |
| Without Connect (O2C-12) | Do not create a platform Payment Link. Send the PDF with bank details from the company profile, and show a "Connect Stripe to accept cards" prompt. |
| Tests | Real-stack: send, receive webhook, status updates. |
| Observability | Metrics for send, bounce and open; alert on bounce rate. |

### FD3 — Void, credit note, write-off (O2C-10, SCH-01) · L · **ADR**

| Layer | Change |
|---|---|
| Database | `invoices`: add `document_type CHECK IN ('invoice','credit_note')`, `credited_invoice_id`, `amount_paid`, `balance_due` (maintained by trigger from allocations), status `partially_paid`, `written_off`. Credit notes take a separate number series (`CN-`). |
| Services | **Void** (unpaid, same open period): reversing journal, release sources (FB1), rotate the public token. **Credit note:** new document with negative effect, own journal (DR Revenue and tax / CR AR), allocated against the original or left as client credit. **Write-off:** DR 6xxx Bad Debt / CR AR through approval policy. Draft invoices become editable and deletable. |
| API | `POST /invoices/{id}/void`, `POST /invoices/{id}/credit-notes`, `POST /invoices/{id}/write-off`, `PATCH` and `DELETE` for drafts. |
| UI | Actions on invoice detail; credit notes listed under the invoice; status labels fixed (UI-08). |
| Nous | Tools `void_invoice`, `create_credit_note` (propose only). |
| Tests | Void restores time to unbilled; credit note reduces AR and tax. |

### FD4 — Client statement and receipts · M

`GET /clients/{id}/statement?from&to` (PDF and JSON) with opening balance, invoices, credits, receipts and closing balance by currency. Receipt email to the client on payment. Notification to the firm on payment (FI6).

---

## 6. FE — Numbers people can trust (weeks 6–9, in parallel with FD)

| # | Finding | Change | Size |
|---|---|---|---|
| FE1 | R2R-01 | Move ledger aggregation into SQL. Create `rpc_trial_balance(tenant, as_of)`, `rpc_account_activity(tenant, from, to)` and `rpc_control_account_open_items(tenant, account, as_of)` as `SECURITY INVOKER` functions that `GROUP BY` in the database and return at most one row per account. Replace every unpaged `journal_lines` read in `reports_service`, `year_end_close_service` and the close services. Add a guard helper that pages any remaining PostgREST read and raises if a page is full and no range was set. | L |
| FE2 | PSA-01 | Rebuild project P&L: revenue from invoice lines by project (via FB1 sources), net of tax, in base currency; labour cost = hours × the cost rate captured on the entry (FJ1); plus project-coded bills (FH3) and expenses. One shared function used by reports, health worker and Nous packs. | L |
| FE3 | PSA-03, O2C-16 | One definition each, in `app/domain/metrics.py`: utilization (billable approved hours ÷ capacity hours net of leave), billable ratio, WIP (approved unbilled hours × captured bill rate, plus unbilled billable expenses), and one bill-rate resolver (assignment override → engagement rate → client override → rate card by role → person default) used by drafter, drawer, WIP and summary. Delete the three variants. | M |
| FE4 | R2R-09 | Export for every report and list: `?format=csv|xlsx|pdf` served by a shared exporter. Drill-down: statement line → account ledger → journal → source document. New GL detail report. Journal list gets server-side paging and filters by account, date, text and source. | L |
| FE5 | R2R-13 | Fix retained-earnings roll-forward (include prior unclosed periods); classify cash flow by an explicit `cash_flow_section` on `accounts` instead of account-code prefixes and name matching. | M |
| FE6 | PSA-13 | Period and comparison pickers on all PSA reports; names instead of UUIDs; dashboard tiles for utilization, WIP, unbilled, pending approvals and project health. | M |
| FE7 | AR and AP aging | Per-client and per-vendor rows with invoice detail and a "not yet due" bucket, in document and base currency. | M |

**Database for FE1 (sketch):**

```sql
CREATE OR REPLACE FUNCTION public.rpc_trial_balance(p_tenant uuid, p_as_of date)
RETURNS TABLE (account_id uuid, code text, name text, type text,
               debit numeric(15,2), credit numeric(15,2))
LANGUAGE sql STABLE SECURITY INVOKER AS $$
  SELECT a.id, a.code, a.name, a.type::text,
         COALESCE(SUM(jl.base_amount) FILTER (WHERE jl.direction = 'DR'), 0),
         COALESCE(SUM(jl.base_amount) FILTER (WHERE jl.direction = 'CR'), 0)
  FROM accounts a
  LEFT JOIN journal_lines jl ON jl.account_id = a.id AND jl.tenant_id = a.tenant_id
  LEFT JOIN journal_entries je ON je.id = jl.journal_entry_id
       AND je.entry_date <= p_as_of AND je.posted_at IS NOT NULL
  WHERE a.tenant_id = p_tenant
  GROUP BY a.id, a.code, a.name, a.type;
$$;
CREATE INDEX IF NOT EXISTS idx_journal_lines_tenant_account_entry
  ON journal_lines (tenant_id, account_id, journal_entry_id);
```

**Observability:** log row counts and duration per report; alert when any PostgREST read returns exactly the row cap.

---

## 7. FF — Expenses (weeks 9–11) · **ADR** for the posting model

| # | Layer | Change |
|---|---|---|
| FF1 | Database | Rename `project_expenses` to `expenses` (view with the old name for one release). Add `status CHECK IN ('draft','submitted','approved','rejected','reimbursed')`, `employee_id` required for employee-paid, `paid_by CHECK IN ('employee','company_card','company')`, `category_id FK expense_categories`, `tax_rate_id`, `tax_amount`, `markup_pct`, `expense_report_id`, `approved_by`, `approved_at`, `journal_entry_id`, `reimbursement_batch_id`. New `expense_categories (code, name, expense_account_id, policy_limit, requires_receipt_over)`, `expense_reports (employee, period, status, total)`. |
| FF2 | Services | Lifecycle with transition guards. **Approve:** DR expense account (from category) and input tax / CR 2100 Employee Reimbursements (or CR card clearing). **Bill to client:** via FB1 sources with markup. **Reimburse:** batch payment DR 2100 / CR Bank, reusing the bill-payment batch machinery. Period-lock check on every transition. |
| FF3 | API | Full CRUD, submit, approve, reject, `POST /expense-reports`, reimbursement batch endpoints. |
| FF4 | UI | Expenses screen with status tabs, edit, report grouping; approvals screen gains an Expenses tab; timesheet portal gains "My expenses" with photo upload. |
| FF5 | Agents / Nous | Receipt extractor proposes category, tax, project and employee; tool `log_expense` (propose). Accrual agent reads approved-unreimbursed expenses. |
| FF6 | Tests | Lifecycle with journals; billed once; reimbursed once. |
| FF7 | Later | Mileage and per-diem rates per market; policy warnings; corporate card feed import. |

Size: L for FF1–FF6.

---

## 8. FG — Tax foundations and fiscal calendar (weeks 9–13) · **ADR**

### FG1 — Fiscal calendar (R2R-05, R2R-15) · L

| Layer | Change |
|---|---|
| Database | `fiscal_years (tenant_id, label, start_date, end_date, status)` and `fiscal_periods (tenant_id, fiscal_year_id, period_no, start_date, end_date, status CHECK IN ('open','soft_closed','locked'))`, generated from `tenants.fiscal_year_start_month`. Add a nullable `adjustment` period per year. Backfill from `period_locks`. |
| Services | Period lookup by date replaces the `'YYYY-MM'` string. Lock means "this period and all earlier ones". Enforce the lock inside `post_journal_entry` (database) as well as in Python. Year-end close uses the fiscal year, can be reversed by an owner, and can roll post-close adjustments. Add `assert_period_open` to time update and delete, portal time, expenses, and draft documents. Bill void may post in the current open period by choice. |
| UI | Settings → Company → Fiscal year; close screen shows fiscal periods. |
| Defaults by market | US January, UK April (editable), Singapore January (editable), India April, Australia July. |

### FG2 — Tax codes that work (TAX-01 to TAX-03) · L

| Layer | Change |
|---|---|
| Database | Move system tax codes from `seed.sql` into a migration and into tenant provisioning by country. `tax_rates`: add `UNIQUE (tenant_id, code)`, `tax_type CHECK IN ('output','input','both')`, `treatment CHECK IN ('standard','reduced','zero','exempt','out_of_scope','reverse_charge')`, `valid_from`, `valid_to`, `jurisdiction`, `is_inclusive`, `payable_account_id`, `recoverable_account_id`, `return_box_code`. New `tax_rate_components (tax_rate_id, name, rate, account_id)` for India CGST/SGST/IGST. New `document_tax_lines (document_type, document_id, tax_rate_id, taxable_amount, tax_amount, base_tax_amount)`. |
| Seed chart | Per-market tax accounts: UK "VAT Control"; Singapore and Australia "GST Control"; India CGST, SGST, IGST payable and receivable and TDS receivable and payable; US "Sales Tax Payable". Rename by migration where a tenant has not customised. |
| Services | Posting uses the tax code's accounts. Bills write `tax_rate_id` per line. Clients and vendors get `tax_treatment` and registration number; reverse charge and exemption applied in `invoices_service` and `bills_service`. |
| UI | Tax settings show treatment, validity, accounts; tax code picker on invoice and bill lines; client tax fields. |
| Tests | Per-market fixture: one sale and one purchase per treatment, asserting accounts and amounts. |

### FG3 — Tax reporting · L per market, in this order

1. **Generic tax report** by code and period from `document_tax_lines`, with export and a tax-payment journal (clears control to bank).
2. **UK VAT 9-box**, **Australia BAS (G1, 1A, 1B)**, **Singapore GST F5** as mappings of `return_box_code`.
3. **India:** place of supply, HSN/SAC on lines, GSTR-1 and 3B summaries, TDS on receipts and payments, gapless invoice series per financial year (SCH-06).
4. **US:** 1099-NEC vendor flag and year-end report; sales tax by state only if a design partner needs it (most services are untaxed).

Electronic filing (MTD, IRAS, GSTN) is out of scope until a market has paying tenants; produce the figures and an export first.

---

## 9. FH — Receivables and payables completeness (weeks 11–13)

| # | Finding | Database | Services and API | UI | Size |
|---|---|---|---|---|---|
| FH1 | O2C-20 allocations | `payment_allocations (payment_id, invoice_id, amount, base_amount)`; `payments.invoice_id` nullable; `payments.method`, `reference`, `unapplied_amount`. | One receipt across many invoices; over-payment kept as unapplied cash (CR 2260 Customer Credits); apply later. | Receive-payment screen on Payments; balance and history on invoice. | L |
| FH2 | P2P-09 partial and credits | `bills.amount_paid`, `balance_due`; drop the one-active-item index in favour of "sum of active items ≤ balance"; `bills.document_type` adds `vendor_credit`. | Partial item amounts; vendor credit applied to bills; payment reversal. | Amount column in the wizard; credits on vendor page. | L |
| FH3 | P2P-08 project on bills | `bill_lines.project_id`, `billable`, `markup_pct`; same on PO lines. | Cost flows to project P&L (FE2); billable bill lines become invoice sources (FB1). | Account, tax and project per line on bill create and edit; draft bill edit (P2P-10). | M |
| FH4 | P2P-07 payment files | `vendor_bank_accounts` (encrypted fields, change approval, masked in API); `bank_accounts` (FK). | Valid NACHA CCD with a format validator; then BACS, ABA, GIRO and a generic CSV; remittance advice email. CSV carries the vendor name. | Bank details on vendor (masked), approval for changes. Coordinate with the security plan: these fields must never reach a model. | L |
| FH5 | P2P-11 vendor controls | — | Block bill approval and batch inclusion for vendors not `approved`; honour payment controls. | Clear message with a link to onboarding. | S |
| FH6 | Due dates and terms (O2C-21) | `payment_terms (code, days, discount_pct, discount_days)`. | Due date from client or vendor terms, else tenant default; early-payment discount captured at settlement. | Terms picker. | M |
| FH7 | Recurring bills and invoices | `recurring_documents (type, template JSONB, cadence, next_run)`. | Worker drafts documents for review. | Setup on bill and invoice. | M |

---

## 10. FI — First-day experience and platform basics (weeks 13–16)

| # | Finding | Change | Size |
|---|---|---|---|
| FI1 | SAAS-03 | Make signup resumable: look up the existing auth user and tenant by email and continue from the stored step; clean up orphans. Add an in-app "Complete subscription" page for `incomplete` and `canceled` tenants that calls `start-trial` or opens Checkout. Handle `invoice.payment_failed` and `trial_will_end` webhooks; map price to `plan_tier` on `subscription.updated`. Show real prices from Stripe on the plan tiles. Fix the trial badge. | M |
| FI2 | SAAS-02 | Onboarding checklist (`tenant_onboarding_state`) shown on first login and pinned in the shell until done: company profile, tax registration, fiscal year, invite team, connect Stripe, import clients, first engagement, first invoice. Each step deep-links to the screen. Optional sample data that can be removed in one click. Nous can walk the user through the same steps. | L |
| FI3 | SAAS-07, R2R-10 | Import service: CSV and XLSX for clients, vendors, people, rate cards, open invoices, open bills, time, and opening trial balance. Upload → column mapping → validation report → dry run → commit, as a Procrastinate job with an `import_jobs` table and per-row errors. Opening balances post one journal dated the day before go-live against 3900 Opening Balance Equity. | XL |
| FI4 | SAAS-04 | Password reset and email verification through Supabase (routes `/reset-password`, `/verify`), in both apps. Emailed invites with an accept link. Tenant switcher for users in more than one tenant. Read `returnUrl` and `sessionExpired`. MFA (TOTP) for owner and admin. SSO later. Real terms and privacy pages. | L |
| FI5 | SAAS-06 | Email templates in the database with per-tenant overrides, tenant reply-to, optional verified sender domain; templates for invite, invoice, receipt, reminder, approval request, trial ending, payment failed. Resend webhook for delivery status (shared with FD2). | M |
| FI6 | Notifications | `notifications (tenant_id, user_id, type, title, body, link, read_at)` with per-user preferences; bell in the shell; daily digest email. Sources: approvals waiting, payment received, extraction failed, budget alert, timesheet rejected. | M |
| FI7 | SAAS-05 | Entitlements: `plan_entitlements` table read by a single `require_entitlement()` dependency; enforce seats and invoice volume, or remove the claims from the signup copy until built. | M |
| FI8 | UI-04 | Shared list infrastructure: server-side paging (`limit`, `cursor`), sort and search on every list endpoint, a shared Angular table component with paging, sort, search, column chooser and export. Global search across clients, engagements, invoices, bills and people. | L |
| FI9 | UI-06, UI-07, SAAS-09 | Money input component backed by decimal strings (no float maths); tenant base currency as default; "today" from the tenant time zone; money and date pipes take the tenant locale (INR lakh grouping). | M |
| FI10 | SAAS-08 | Deleted tenants cannot sign in; tenant export (all tables as CSV plus documents) and scheduled purge. Help guides visible to all roles, filtered by role. | M |
| FI11 | R2R-06 | Chart of accounts screen: add, rename, deactivate, parent and roll-up, sub-type, cash-flow section; block deactivation when the account has a balance; per-market chart templates at provisioning. | M |

---

## 11. FJ — Time, people and project financials (weeks 14–18)

| # | Finding | Database | Services and API | UI | Size |
|---|---|---|---|---|---|
| FJ1 | PSA-06 rate capture | `time_entries`: `bill_rate`, `bill_currency`, `cost_rate`, `cost_currency`, `bill_amount`, `cost_amount`, set at approval. `employee_rates (employee_id, valid_from, valid_to, bill_rate, cost_rate, currency)`. | Resolver from FE3 stamps the entry at approval; re-price action for unbilled time after a rate change. Backfill existing entries with the current rates and flag them. | Rate history on the person. | L |
| FJ2 | O2C-22 rate cards | `rate_card_lines`: `valid_from`, `valid_to`, `currency`. `engagement_rates (engagement_id, employee_id NULL, role NULL, rate, currency, valid_from)`. | CRUD for rate cards, lines, client overrides and engagement rates. `update_rate_card` tool writes `engagement_rates`. | Edit screens in Settings and on the engagement. | M |
| FJ3 | PSA-07 timesheet portal | `timesheets (employee_id, week_start, status, submitted_at, approved_by)` as a week header. | Notes, billable flag, phase per row; copy last week; recall; correct multi-entry cells; period lock; daily cap warning. | Row expander for notes; mobile layout; add to home screen. | L |
| FJ4 | PSA-05 approval routing | `approval_routes (scope, approver rule)`; `delegations (from_user, to_user, from, to)`. | Route by project manager, else line manager; delegation; no self-approval; per-entry approve and reject. | "My approvals" with history. | M |
| FJ5 | PSA-09 people | `employees`: `start_date`, `end_date`, `grade`, `cost_centre`. | Explicit null clears a field (use `model_fields_set`). | Capacity, manager, skills and dates on the form. | S |
| FJ6 | PSA-11 project financials | `project_budgets (project_id, phase_id, cost_type, hours, amount)`. | Budget vs actual vs forecast per project and phase; estimate-to-complete entered by the manager; burn alerts to the manager through notifications. | Project detail page with financial tab. | L |
| FJ7 | PSA-10 project health | — | Filter deleted and unapproved time; count hours not entries; retainer check keyed on whether the period invoice exists; one alert per engagement. Alerts carry an action (FC4). | Health badge on project. | S |
| FJ8 | PSA-12 reminders | `tenants.timesheet_reminder_local_time`. | Run in tenant time zone; compare with capacity net of leave; include a portal link. | — | S |
| FJ9 | PSA-02 resource planning | `resource_allocations (employee_id, project_id, role, start, end, hours_per_week or pct, status soft/hard)`, `leave_requests`, `holiday_calendars`. | Capacity = working hours − holidays − leave; forward utilization; bench list; staffing suggestions by skills. | Scheduling board; leave request in the portal. | XL |
| FJ10 | PSA-14 | `change_orders`, `milestones` (shares `billing_schedule_items`), project templates. Pipeline and proposals are a separate product decision (§14). | | | XL |

---

## 12. FK — Agents, documents, Inbox and Nous coverage (weeks 16+)

| # | Finding | Change | Size |
|---|---|---|---|
| FK1 | AGT-04 | Remove the filename fixtures from `workers/document_extraction.py`; move them to test fixtures. Classify by content: a short model call returns document type and confidence, using the user's message as a hint; below threshold, ask the user in an Inbox card. Let the user change the type and re-run. | M |
| FK2 | AGT-06, AGT-07 | Store the failure reason; create an Inbox card on failure; retry with backoff; "Re-run extraction" on the Documents page; dedupe on the stored hash. Add DOCX, XLSX, CSV and EML; split multi-invoice PDFs; add bank statement, contract amendment and vendor tax form types. Per-tenant email-in address. | L |
| FK3 | AGT-08 | Inbox: side-by-side document viewer; editable lines with account, tax and project; per-field confidence; assignment and "my queue"; snooze; due dates; server-side bulk; paging; required reject reason; live refresh. | L |
| FK4 | AGT-05, AGT-10 | Fix `intelligence_agent` queries against the real schema and stop swallowing errors (fail the run, record it in `agent_runs`). Delete or wire `reporting_agent`. Wire `automation_schedules` so tenants can enable, disable and retime each scheduled agent in their own time zone. | M |
| FK5 | AGT-03, AGT-09, AGT-11 | Read autonomy from `agent_tool_policy` everywhere. Record `approved_with_edits` as the suggestion status. Real evals: labelled documents per extractor with field-level accuracy, run nightly against the live model; the nightly result stamps `eval_passed_at`. Promotion approval updates the level. Use corrections: vendor-specific coding defaults and few-shot examples retrieved per tenant. (The security plan's D10 covers the governance of this loop.) | L |
| FK6 | NOUS-02 | One tool catalogue for both runtimes (security plan D1), then add tools so every business action in §5.7 of the review has one. Read tools: entity search by name, invoice/bill/payment lookup, statements, project P&L, utilization, capacity, cash position. Propose tools: client, vendor, project, staffing, expense, timesheet approval, invoice approve/send/void/credit, payment application, bill create/approve/void, PO, journal reversal, period lock, billing schedule, dispute and promise-to-pay. Every write stays a proposal through the Inbox. | XL |
| FK7 | NOUS-03, NOUS-04 | Replace the hard-coded demo-name list with a tenant entity resolver (clients, vendors, people, projects by name). Chat time logging works for any linked user and gives a helpful message otherwise. | M |
| FK8 | NOUS-05 | Align Hermes skills with the real tools; add a CI check that every tool name and capability phrase in a skill maps to a registered tool. Refresh the prompt library and mark each prompt with the runtime it needs. | S |
| FK9 | New agents | Bank reconciliation (after FL1), cash application (match receipts to invoices), billing-run agent across all arrangements, change-order drafter from scope-creep alerts, flux narrative at close, daily digest. | XL |

---

## 13. FL — Bank and cash (weeks 18+) · **ADR**

| # | Change | Size |
|---|---|---|
| FL1 | `bank_accounts (tenant_id, name, currency, gl_account_id, masked_number)`; statement import (CSV, OFX, CAMT.053) into `bank_transactions`; matching rules and suggestions to receipts, bill-payment items, Stripe payouts and journals; reconciliation statement per account and period; close gate reads real data. | XL |
| FL2 | Cash position and 13-week forecast from open AR (by expected pay date), open AP (by due date), recurring documents and payroll estimate. Report and Nous tool. | L |
| FL3 | Bank feed integration through an aggregator, per market. Product decision in §14. | XL |
| FL4 | Cash and bank revaluation in the FX remeasurement agent. | S |

---

## 14. Decisions needed from you

| # | Decision | Options | My recommendation |
|---|---|---|---|
| 1 | Revenue recognition model for fixed-fee and milestone work | (a) Recognise at invoice for everything; (b) schedule-based with deferred revenue | (b) for engagements flagged at setup, (a) by default. Removes the double-count either way. |
| 2 | Retainers | (a) Treat as prepaid deposits with a liability; (b) treat as monthly fixed fee only | (a); it is what "retainer draw" means and what the schema started. |
| 3 | Which markets to make filing-ready first | Any order of US, UK, SG, IN, AU | UK and Australia first (simple box mapping), then Singapore, then India (largest build), US 1099 alongside. |
| 4 | Expense reimbursement route | (a) Through the bill-payment batch; (b) separate payroll export | (a) now, (b) when payroll integration exists. |
| 5 | Signup tier claims (seats, invoice caps, multi-entity) | (a) Build entitlements; (b) remove claims | (b) immediately, (a) under FI7. |
| 6 | Pipeline, proposals and CRM | Build, integrate, or leave out | Leave out for launch; integrate with a CRM later. |
| 7 | Bank data | (a) File import only; (b) aggregator feeds | (a) first; decide (b) per market on demand. |
| 8 | Existing tenant data affected by FB | (a) Repair by correcting journals and credit notes; (b) reset demo and pilot tenants | **Decided 2026-12-24: reset** (FA7h). |
| 9 | ERP time auto-approval | Keep, remove, or make a tenant setting | Tenant setting, off by default. |

---

## 15. Detection queries to run on the live database (read-only)

These were run on 2026-12-20 (results in review section 11). D1 to D6 found no damaged rows: the database holds one pilot tenant with 38 journal lines, no billed time, no paid bills and no refunds. Keep them as regression checks after each FB item and re-run them before any real tenant is onboarded. Two breaks were found outside these queries and are in FA7h.

```sql
-- D1  Time entries or expenses on more than one live invoice
SELECT il.time_entry_id, COUNT(DISTINCT i.id) AS invoices
FROM invoice_lines il JOIN invoices i ON i.id = il.invoice_id
WHERE il.time_entry_id IS NOT NULL AND i.status <> 'voided'
GROUP BY 1 HAVING COUNT(DISTINCT i.id) > 1;
-- (agent-drafted lines carry no time_entry_id; compare hours invoiced vs hours logged per engagement)
SELECT e.id, e.name,
       (SELECT COALESCE(SUM(hours),0) FROM time_entries t JOIN projects p ON p.id=t.project_id
         WHERE p.engagement_id=e.id AND t.billable) AS hours_logged,
       (SELECT COALESCE(SUM(il.quantity),0) FROM invoice_lines il JOIN invoices i ON i.id=il.invoice_id
         WHERE i.engagement_id=e.id AND i.status IN ('approved','sent','paid')) AS qty_invoiced
FROM engagements e WHERE e.billing_arrangement IN ('time_and_materials','capped_tm');

-- D2  Fixed fee billed above the fee; negative retainer balances
SELECT e.id, bt.fixed_fee_amount, SUM(i.subtotal) AS billed
FROM engagements e JOIN engagement_billing_terms bt ON bt.engagement_id=e.id
JOIN invoices i ON i.engagement_id=e.id AND i.status IN ('approved','sent','paid')
WHERE e.billing_arrangement='fixed_fee' GROUP BY 1,2 HAVING SUM(i.subtotal) > bt.fixed_fee_amount;
SELECT engagement_id, SUM(CASE WHEN entry_type='draw' THEN -amount ELSE amount END) AS balance
FROM retainer_ledger_entries GROUP BY 1 HAVING SUM(CASE WHEN entry_type='draw' THEN -amount ELSE amount END) < 0;

-- D3  Refund journals with the invoice still paid
SELECT je.id, je.reference_id FROM journal_entries je
JOIN invoices i ON i.id = je.reference_id
WHERE je.reference_type='refund' AND i.status='paid';

-- D4  Payments with no cash journal of their own
SELECT p.invoice_id, COUNT(*) AS payments,
       (SELECT COUNT(*) FROM journal_entries je
         WHERE je.reference_id = p.invoice_id AND je.reference_type IN ('payment','invoice_payment')) AS journals
FROM payments p GROUP BY 1 HAVING COUNT(*) >
       (SELECT COUNT(*) FROM journal_entries je
         WHERE je.reference_id = p.invoice_id AND je.reference_type IN ('payment','invoice_payment'));

-- D5  Paid foreign-currency bills (candidates for a base-currency AP residual)
SELECT b.id, b.bill_number, b.currency, b.total, b.base_total
FROM bills b JOIN tenants t ON t.id=b.tenant_id
WHERE b.status='paid' AND b.currency <> t.base_currency;

-- D6  Accrual / revaluation journals never reversed
SELECT id, entry_date, description FROM journal_entries
WHERE (description ILIKE '%accrual%' OR description ILIKE '%remeasure%')
  AND id NOT IN (SELECT original_entry_id FROM journal_entries WHERE original_entry_id IS NOT NULL);

-- D7  Are system tax codes present? Is the FX table fresh?
SELECT COUNT(*) FROM tax_rates WHERE tenant_id IS NULL;
SELECT from_currency, to_currency, MAX(rate_date) FROM fx_rates GROUP BY 1,2 ORDER BY 3;

-- D8  Largest ledgers (exposure to the unpaged report reads)
SELECT tenant_id, COUNT(*) FROM journal_lines GROUP BY 1 ORDER BY 2 DESC LIMIT 10;

-- D9  Work stuck in non-active states
SELECT status, COUNT(*) FROM engagements GROUP BY 1;
SELECT status, COUNT(*) FROM projects GROUP BY 1;

-- D10 Inbox tasks "done" with nothing created
SELECT kind, COUNT(*) FROM hitl_tasks WHERE status='done'
  AND kind NOT IN ('create_engagement_draft','create_bill_draft','create_expense_draft','send_email',
                   'draft_journal','create_bill_payment_batch','copilot_draft_invoice','approve_billing_run',
                   'send_time_entry_reminder') GROUP BY 1;
```

Reference types and enum spellings in these queries should be checked against the live schema before running; they are written from the migration files.

---

## 16. Cross-cutting requirements for every item

**Logging**
- Each state transition logs entity, from, to, actor and a reason code. No financial path may catch and continue: either the whole operation fails or it completes.
- Replace broad `except` blocks in agents and workers with a recorded failed run in `agent_runs`.

**Observability**
- Business health checks run hourly and raise an alert (the security plan's F-stream wires the alert channel): sub-ledger equals control account for AR and AP in base currency; no payment without a journal; no approved invoice without sources; FX rates fresh; no worker with zero successful runs in its expected window; no Inbox task done with no entity.
- A "ledger integrity" panel in Settings → Operational health shows the same checks to the tenant owner.

**Security** (functional changes that touch it)
- New endpoints use `require_privilege` with a named privilege, not the legacy role ladder (security plan WS-B).
- Vendor bank details, tax IDs and tenant tax registration are masked before any model call and never returned in full by the API.
- Imports (FI3) validate type and size, run as background jobs under the tenant, and are logged to the audit trail.
- Refund, void, credit note, write-off and payment reversal go through the approval policy with separation of duties.
- All new tables carry `tenant_id`, RLS policies and the employee firewall where relevant.

**Data and migrations**
- Every schema change ships with a backfill and a check query. Renames keep a compatibility view for one release.
- `tests/unit/test_migration_chain_contract.py` is extended for each new table.

**Documentation**
- Update `docs/user-guide/platform-user-guide.md`, `docs/PLAN.md` §0.2 drift table and the prompt library in the same PR as the behaviour change, then regenerate the in-app guides.

---

## 17. Definition of done

- **Per item:** GitHub issue; real-stack API test; Playwright spec for anything with a screen; guide updated; no new unpaged list or ledger read; money in Decimal and strings end to end.
- **Phase 1 (FB):** the seven billing-arrangement tests pass for two consecutive periods; property tests show AR and AP sub-ledgers equal their control accounts in base currency after every flow; detection queries D1–D6 return nothing on a freshly seeded tenant after a full demo run.
- **Phase 2 (FC):** every flow in §4 of the review marked "No" for a missing step completes in a browser test with no API calls mocked.
- **Phase 3 (FD, FE):** a client receives an emailed PDF invoice, pays or is credited, and receives a statement; trial balance, aging and project P&L agree with the ledger on a tenant with more than 10,000 journal lines.
- **Launch-ready for a market:** company profile with tax registration, fiscal year for that market, tax codes with accounts, a tax report for the period, and a compliant invoice layout.

---

⚠ DRAFT ONLY — Requires review and approval by a qualified Alvarez and Marsal professional before use.

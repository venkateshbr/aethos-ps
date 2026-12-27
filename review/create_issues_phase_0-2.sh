#!/usr/bin/env bash
# Creates the unblocked GitHub issues for functional phases 0-2.
# Source: review/AETHOS_PS_FUNCTIONAL_IMPLEMENTATION_PLAN_2026-12-18.md (item IDs FA.., FB.., FC..)
#         review/AETHOS_PS_FUNCTIONAL_REVIEW_2026-12-18.md (finding IDs)
# Run once from the repository root:  bash review/create_issues_phase_0-2.sh
# Dry run (prints titles only):       DRY_RUN=1 bash review/create_issues_phase_0-2.sh
# Not included (waiting on decisions): FA7j, FB2, FB5, FB8, FB9 over-payment and Stripe clearing, FC7, FC13.
# Before running, check for existing issues that cover the same work:  gh issue list --state open --limit 300
set -euo pipefail

# Already run on 2026-12-24: created issues #619-#654. Running again would create duplicates.
if [[ -z "${DRY_RUN:-}" ]]; then echo "Already run (issues #619-#654). Refusing to create duplicates."; exit 1; fi

PLAN="review/AETHOS_PS_FUNCTIONAL_IMPLEMENTATION_PLAN_2026-12-18.md"

mk() { # mk <type> <area> <plan-id> <findings> <title> <change> <done-when>
  local type="$1" area="$2" id="$3" findings="$4" title="$5" change="$6" donewhen="$7"
  if [[ -n "${DRY_RUN:-}" ]]; then echo "[$id] $title"; return; fi
  gh issue create \
    --title "[$id] $title" \
    --label "type:$type" --label "area:$area" --label "status:triage" \
    --body-file - <<EOF
**Plan item:** $id in \`$PLAN\`
**Findings:** $findings (evidence in \`review/AETHOS_PS_FUNCTIONAL_REVIEW_2026-12-18.md\`)

## Change
$change

## Done when
$donewhen

Closure evidence follows \`docs/team/SDLC_PROTOCOL.md\`: real-stack pytest for backend; a passing Playwright spec for anything with a screen.
EOF
}

# ---------- Phase 0: FA - tests guard the product ----------
mk task infra FA1 "UI-01" "Run Playwright in CI against a real stack" \
  "Add a CI job that points at the dev Supabase project (keys as GitHub secrets), checks all migrations are applied, starts API, worker and both web apps, and runs the Playwright suite (not --list). Each run creates and deletes its own tagged test tenant; runs are queued. Tag the nine API-mocked enterprise-* specs @mocked." \
  "A PR that removes the Pay Bills confirmation step or renames a public-invoice field fails CI."
mk task backend FA2 "UI-01" "Run backend/tests/api in CI and add missing domains" \
  "Run tests/api on the FA1 stack. Add API tests for clients, employees, projects, expenses, procurement, timesheet, close and tenant users." \
  "tests/api runs on every PR; each listed domain has at least create, read, update and permission tests."
mk task backend FA3 "O2C-02..07" "Replace the xfail skeletons with one real test per billing arrangement" \
  "In backend/tests/e2e/test_engagement_to_cash.py implement seven tests (one per arrangement) asserting invoice lines, journal lines and time/expense billing status, each over two periods. Tests for arrangements not yet fixed are marked expected-fail with the FB issue number." \
  "No bare xfail skeletons remain; the T&M test passes."
mk task frontend FA4 "O2C-11, UI-03" "Generate TypeScript API types from OpenAPI and use them" \
  "Generate frontend/src/app/core/api-types.ts with openapi-typescript in the build. Make public-invoice, bills and client components use the generated types." \
  "npm run typecheck fails when an API field used by those components is renamed."
mk task backend FA5 "P2P-02, O2C-09, R2R-03" "Golden-ledger property tests" \
  "Add backend/tests/property: for every posting path assert base debits equal base credits, sub-ledger equals control account in base currency, and a repeated operation creates no second journal and loses none." \
  "Property suite runs in CI; known failures are linked to their FB issue."
mk task infra FA6 "UI-01" "Reduce conditional test skips and report the count" \
  "Provide CI secrets for auth and Stripe test mode. Publish run, skipped and mocked counts per CI run; fail when the skipped count rises." \
  "Skipped count is visible on each run and guarded."
mk bug infra FA7a "LIVE-02" "Deploy must apply migrations every time" \
  "Make the deploy workflow run the migrate step on every deploy and fail when the repository holds migrations the database lacks." \
  "A deploy with an unapplied migration either applies it or fails."
mk bug backend FA7b "R2R-02, PSA-10" "Periodic jobs that record errors must end as Failed" \
  "Raise from fx_refresh_worker and project_health_worker when any step errors. Log the exception text in project-health warnings." \
  "A forced error in either worker shows the job as failed in the queue."
mk bug agents FA7c "LIVE-01" "Empty or unparseable model reply moves to the next model" \
  "Treat an empty or unparseable reply as a failed attempt and try the next model in the chain; never save a zero-confidence draft from an empty reply. Keep the free-first chain. Skip a model for the rest of the run after two empty replies. Record the model used on the suggestion." \
  "Unit test: first model returns empty, second returns valid JSON, suggestion is saved with the second model's name."
mk bug agents FA7d "LIVE-03" "Require tenant_id in agent log context" \
  "Require tenant_id in suggestion_writer log context; fail the eval gate if an agent-path log record lacks it." \
  "No agent log record has an empty tenant_id in the eval run."
mk task infra FA7e "LIVE-04" "Capture API worker exit reason and alert on restarts" \
  "Log the exit reason (memory limit or unhandled exception) of the API worker process and alert on restarts." \
  "A killed worker produces a log line with the reason."
mk task backend FA7g "LIVE-06" "Reconcile schema drift and add a diff gate" \
  "Dump the dev database schema, diff against a database built from migrations, add a migration that brings the files in line (invoices.billing_run_id, billing_runs.approved_at and anything else found). Add the diff as a deploy gate." \
  "Schema built from migrations equals the dev schema; the gate fails on new drift."
mk bug backend FA7h "O2C-23, LIVE-12" "Sending an invoice requires approved status; reset the pilot tenant" \
  "send_invoice accepts approved only (invoices_service.py). Add a test that sending a draft returns 409. Write a tenant reset script (delete transactional rows, re-seed through the service layer); run it only after owner confirmation." \
  "Draft send returns 409; after reset, AR and AP control accounts equal their sub-ledgers."
mk bug agents FA7i "LIVE-08" "Stop creating finance-ops escalations that have no action" \
  "The scheduled manager must not create escalations for items with no action. Bulk-close the open ones once FC4 provides an acknowledge path." \
  "No new action-less escalations after a scheduled run."
mk bug backend FA7k "LIVE-11" "Seed scripts must convert foreign-currency documents" \
  "Seed foreign-currency documents through the service layer or compute base amounts with the seeded rate. End each seed script with an assertion that AR and AP control balances equal their sub-ledgers." \
  "Seed run ends with the assertion passing."
mk task infra FA7l "LIVE-05, LIVE-12" "Tag and purge test tenants" \
  "Add tenants.is_test. Every automated run creates its own tagged tenant and deletes it at the end. Add a purge script for tagged tenants older than a day." \
  "After a CI run no test tenant remains; the purge script removes leftovers."

# ---------- Phase 1: FB - stop wrong money ----------
mk bug backend FB1 "O2C-02, O2C-03" "Link every invoice line to its source and mark it billed" \
  "Add invoice_line_sources with a billed-once constraint. Drafter emits entry ids per line; create_invoice writes sources and rejects unapproved, linked or deleted sources; approve_invoice marks time and expenses billed. Engagement drawer lists only approved unbilled time and billable expenses." \
  "Drafting twice in a row gives an empty second draft; approved invoice marks its time and expenses billed."
mk bug backend FB3 "O2C-06" "Draft endpoints must not write" \
  "Remove _mark_capped_overflow_non_billable from the drafting path; record the write-down at invoice approval with a reason." \
  "Unit test asserts draft endpoints issue no insert or update."
mk bug backend FB4 "O2C-08" "Refunds that persist" \
  "Add payment_refunds. Insert the refund row with its journal (journal reference = refund id), recompute invoice status from payments minus refunds, support partial refunds. Add POST /payments/{id}/refund through approval policy. Webhook returns non-2xx on handler failure. UI: refund action and history." \
  "charge.refunded replayed twice gives one refund row and one journal; invoice status is correct."
mk bug backend FB6 "P2P-02, P2P-05" "Settle foreign-currency bills at booked rate with realised FX" \
  "settle_batch: DR 2000 at the bill's booked base amount, CR 1100 at settlement-date base amount, difference to 7900. Add realise_ap() to fx_gain_loss_service. Re-check each bill is approved before posting. Add base_amount, fx_rate_id, realised_fx_amount, journal_entry_id to bill_payment_items." \
  "Property test: after settlement the base AP balance for the bill is zero."
mk bug backend FB7 "R2R-02" "FX rates that refresh" \
  "fx_refresh.py: write only columns that exist, stop same-currency rows, raise on failed upsert, backfill from 2026-05-20, store cross pairs among the five launch currencies. domain/fx.py: same currency returns 1; triangulate through USD. Settings: latest rate date per pair, stale warning, tenant override rate." \
  "Worker run writes rows for today; unit test runs against the real constraint; stale warning shows when the newest rate is over three days old."
mk bug backend FB9a "O2C-19" "Apply tax to the net taxable base per rate" \
  "Compute tax on the net taxable base per rate; replace ck_il_tax_amount_pos with a sign-consistency check." \
  "Invoice with a discount line taxes the net amount."
mk bug backend FB9b "O2C-18" "Revenue account per invoice line from the service catalogue" \
  "Use service_catalogue.revenue_account_id per line, defaulting to 4000." \
  "Lines for two services with different revenue accounts post to both."
mk bug backend FB9c "P2P-04" "Convert expense base amount at the expense-date FX rate" \
  "Set expense base_amount with the FX rate at expense date." \
  "A GBP expense in a USD tenant stores a converted base amount."
mk bug agents FB9d "NOUS-01" "Remove the update_rate_card tool until rate cards are editable" \
  "Remove or disable update_rate_card (it writes to a structure that does not exist); restore it with FJ2." \
  "The tool is not offered on either runtime."

# ---------- Phase 2: FC - unblock the flows ----------
mk feature backend FC1 "O2C-01" "Engagement and project status and edit" \
  "PATCH /engagements/{id} and /status with transition guards; new PATCH /projects/{id}; add projects.project_manager_id. Activating an engagement activates its planning projects; reviewer can tick Activate on letter approval. UI: status menus, edit forms, planning chip." \
  "Browser test: create engagement, activate, project becomes active, time can be logged and invoiced."
mk bug frontend FC2 "P2P-01" "Pay Bills: confirm bank details, cancel and resume" \
  "Wizard step that calls confirm-bank-details; show the server's 409 text; resume list from GET /batches; batch id in the route. API: POST /batches/{id}/cancel, DELETE /batches/{id}/items/{item}; add cancelled_at, cancelled_by." \
  "Browser test with no mocked calls takes a batch from draft to settled."
mk bug backend FC3 "P2P-03" "Receipt to expense: require a project, edit in Inbox" \
  "_materialise_expense returns 422 when the project is missing. Inbox edit drawer for expenses gains project, employee, billable and reimbursable; project suggested from the uploader's recent time." \
  "Approving a receipt creates an expense row; missing project shows a clear error."
mk bug backend FC4 "AGT-01, AGT-02" "Inbox: no silent no-ops; alerts get acknowledge" \
  "Add hitl_tasks.task_class (action, alert, decision). Unknown kind returns 422. Alerts get acknowledge with optional follow-up. Real materialisers for promote_autonomy and autonomy_demotion. Guard test: every task kind written has a handler. UI: Acknowledge and Take action on alerts." \
  "No task kind can be marked done without a handler; guard test passes."
mk bug backend FC5 "O2C-14" "Collections emails use the billing email and open balance" \
  "Worker reads billing_email, then primary contact; quotes the open balance; skips invoices on hold. Client form requires billing email for clients with sent invoices." \
  "Reminder for a client with only billing_email set is addressed correctly."
mk bug frontend FC6 "O2C-11" "Public invoice page shows correct fields; add thanks route" \
  "PublicInvoiceResponse adds tenant_name, tenant_logo_url, client_name, amount_paid, balance_due, line currency and refuses drafts. Bind the page to generated types (FA4). Add /p/:token/thanks." \
  "Browser test: public page shows firm, client, lines and balance; payment return lands on the thanks page."
mk bug backend FC8 "UI-02, UI-03, P2P-12" "Invoice and bill list filters; vendor name on bills" \
  "GET /invoices and GET /bills accept client_id and a status list, return vendor_name, add an overdue filter. Remove or delegate GET /bills/aging. Contact panels and bills list use the new parameters." \
  "Contact panel shows only that contact's documents; bills list shows vendor names."
mk feature backend FC9 "P2P-04" "Allow overhead expenses with no project" \
  "Make project_expenses.project_id nullable and accept overhead expenses." \
  "An expense with no project saves and appears in the list."
mk bug backend FC10 "P2P-06, P2P-10" "PO matching for progress bills" \
  "Widen ck_bills_po_match_status (line_mismatch, service_period_mismatch). Line matcher nets earlier bills per PO line; void releases PO consumption. Bill detail shows the mismatch reason." \
  "Second progress bill against a PO matches; void restores the PO balance."
mk feature backend FC11 "PSA-04" "Link a user to a person" \
  "UNIQUE (tenant_id, user_id) on employees; POST /employees/{id}/link-user; invite can create the person. People screen: Link to user." \
  "A linked user can log time in the portal and in chat."
mk bug frontend FC12 "PSA-08, PSA-07" "Time rejection needs a reason; dialog replaces prompt" \
  "Reject requires a reason; rejected rows return to draft on resubmit. Replace window.prompt with a dialog whose cancel cancels." \
  "Cancel on the dialog leaves the entry unchanged."

echo "Done."

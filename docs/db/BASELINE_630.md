# #630: adopt the W0 legacy migration prefix without replaying it

**Scope:** the DEC-07 API Supabase project `glcljucaayeesvrsjths` observed in [W0](https://github.com/venkateshbr/aethos-ps/issues/630#issuecomment-8243421759), and a separately identified isolated restore of that project. Not a default for arbitrary legacy databases. No live write is authorized by this runbook. Do not run a migration-enabled deploy using the current #658 cutoff behavior. The synthetic rehearsal is not approval to baseline the actual target.

The W0 Supabase ledger recorded 99 versions through `0103`; 19 files (`0104`, `0105`, `0107`–`0123`) were unrecorded. The public catalog already had most of their effects. The clean `0123` replay alone has no `invoices.billing_run_id` or `type`; the target lacked three approval/invoicing columns and five checks. `0124` converges both shapes without changing application rows or editing shipped files. It retains the known `type` values but does not implement credits; the existing non-negative storage contract is restored, and #517 must settle posting/sign conventions. It replaces the legacy single-column run FK with a tenant-matched FK, drops the redundant tenant-only run index (the canonical full tenant/created index remains), and removes only the legacy run policy, keeping authenticated member SELECT and the service-role write path.

## 1. Identify and pin (operator plus reviewer)

- Confirm the project reference and database via the trusted Supabase control plane and the pinned API deployment's configuration, **not** database name `postgres`, the existence of `tenants`, or a user-supplied string. Use a TLS-verified direct endpoint with an approved target-specific libpq service and credential, never a DSN in evidence. For a restored clone check its *distinct* provider/instance ID and the source backup ID/restore point. Stop on disagreement. Keep the live and clone service names distinct; never put live connection config into the sandbox.
- Pin the exact candidate Git SHA and migration bundle. The verifier checks every historical filename and file byte against W0 `44a50aed150544f17fc6f3f259797d792361825d`; obtain that commit in the checkout (not a shallow archive). Do not run a lower/upper numeric cutoff against an arbitrary bundle. Retain digests of the release manifest, both comparison snapshots, and the proposed 118-file historical manifest with the target/clone ID and operator/reviewer. No DSNs, raw rows or credentials in the evidence.
- Require the #666 backup/restore plan and a quiesced maintenance window with app, worker, manual writers and migration jobs stopped or fenced before **any** authorized adoption. Rehearse on the isolated restore first. G5 still holds all real firm data off the platform.

## 2. Read-only preflight (on the isolated restore first)

Build a clean reference with compatible PostgreSQL 17/Supabase bootstrap, the immutable 118 files through `0123` in filename order, `ON_ERROR_STOP`, and no app seed. Snapshot before and after applying `0124` to the reference. Ensure each snapshot command succeeds; do not pass partial files to the comparator. The examples assume a private working directory and preconfigured libpq services:

```sh
psql -d service=clean_reference -XqAt -v ON_ERROR_STOP=1 -v legacy=off \
  -f docs/db/sql/snapshot_630.sql > clean-0123.jsonl
psql -d service=approved_restore -XqAt -v ON_ERROR_STOP=1 -v legacy=on \
  -f docs/db/sql/snapshot_630.sql > restore-pre.jsonl
python3 docs/db/verify_baseline_630.py legacy clean-0123.jsonl restore-pre.jsonl
```

A pass requires the exact 99-version Supabase roster, no #658 app ledger, exactly the W0 app-catalog differences and no unexpected shared-key changes, plus zero data violations. A missing or extra object, unknown history, detached or unexpected `ensure_rls` configuration, invalid billing periods, negative amounts, or cross-tenant run references blocks adoption. Review the printed definitions of the retired legacy policy/index against W0 and the canonical replacements: the comparator checks their keys, not their old semantics; `0124` checks the preserved column, FK and check definitions and the required canonical policy/index. Never edit the allowlist to get a pass without tracing and reviewing the discrepancy.

Additional required evidence, distinct from catalog parity:

| Files | Evidence / limits |
| --- | --- |
| `0104`, `0110` | Zero stale Atlas labels for the five stable codes and no tenant lacking a compatible active 7910. Verify all five expected privilege codes exist and review 7910 metadata (including collision/parent anomalies) without exporting rows. `0110`'s new-tenant routine is also compared. If missing, obtain separate reviewed data repair; do not blindly replay. |
| `0105`, `0107`–`0109`, `0111`–`0117`, `0120`–`0123` | Compare final routines (including supersession by `0117`), constraints, indexes, triggers, columns, policy definitions and RLS. Review managed/default grants, effective ACLs, owners and application paths separately, especially the ERP policies and service RPC grants. `0121`'s default does not establish that historic Stripe work actually succeeded: reconcile cash vs Stripe/journal by approved read-only means and keep known exceptions gated. |
| `0118`–`0119` | Temporary `schema_inventory_audit()` is absent in the final catalog. Do not create it just to claim it ran; record this pair as superseded, not as observed execution. |
| `0001`–`0103` | Roster plus structural parity is not a historical DML audit. Explicitly check Storage bucket/policies (`0016`/`0017`), prior cleanup/backfills and data invariants as applicable on the restore; investigate exceptions rather than rerunning the prefix. |
| Platform | The sole public routine exception is the event-trigger form of `rls_auto_enable()`. Compare its definition, owner, `ensure_rls` link/tags, and managed posture to the approved Supabase bootstrap. Non-public schemas, grants, ownership, physical column order, comments, and managed platform objects are outside catalog parity; review relevant ACL/RLS and Storage separately. The rehearsal uses a minimal Storage shim and a no-op managed trigger surrogate. |

## 3. Reconcile on the restore, then verify again

In the isolated approved restore only, run `0124_reconcile_billing_schema.sql` with `psql -X -v ON_ERROR_STOP=1`. It is one bounded transaction; set a maintenance window even for an additive change because constraint validation and the unique index can lock/scan billing tables. A timeout, invalid row or incompatible shape rolls back the whole file. Do not silently repair rows to pass. Repeat on the clean reference, re-snapshot it as `clean-0124.jsonl` (`legacy=off`), and snapshot the reconciled restore as `restore-post.jsonl` (`legacy=on`). Run:

```sh
python3 docs/db/verify_baseline_630.py reconciled clean-0124.jsonl restore-post.jsonl \
  --manifest-out historical-manifest.json
```

This requires exact public structural parity, the same 99 Supabase history rows, and all aggregate predicates. Review the outcome against the reference built from the pinned candidate. This command outputs only the **candidate** checksum map; it neither authorizes a target nor writes any database history. Retain outcome, manifest digest, reference build identity, target proof, and the separate reviews from step 2 in the deploy receipt. For subsequent releases compare against a clean replay of that release, not against `0124` or with a wider allowlist; wiring the fail-closed release gate/receipt into #658 is G0.2.

## 4. Handoff to #658 (design boundary; no execution here)

Use the corrected, independently tested #658 applier, never a hand-written history insert or the existing default baseline. For the real target, repeat identity, DDL and data checks under the same maintenance fence and DB lock used by the applier. The approved adoption plan must bind the target, release, receipt and exact historical checksum map to that operation; stale/out-of-band approvals are not sufficient. The applier must commit the 118 historical records atomically as **baselined**, leaving `supabase_migrations.schema_migrations` untouched; execute and record `0124` as **applied** (not baselined), then `0125` and any authorized successors with their checkpoints. Prove that the actual operation applies the same `0124` tested on the restore and validates postconditions before release; coordinate atomicity, locks, receipt & retry with G0.2. Refuse unknown/partial state. The preflight/reconciliation tools supplied here do not record the ledger and are not a bypass for that gate.

Forward-only: if the `0124` transaction fails, no partial DDL is kept. After a commit, preserve the checkpoint and use a reviewed forward fix or the #666 verified restore/PITR procedure. Do not relax financial constraints, restore the legacy policy, or treat an application image rollback as database rollback.

## Disposable proof

From repo root: `bash docs/db/tests/run_630.sh`. Runs a pinned Supabase Postgres 17 image (must be present locally) with `--network none`, no host database mounts or ports, and only a read-only source mount plus local evidence directory. The bounded foreground container exits and auto-removes; the script checks no named container remains. This proves clean replay and an explicit synthetic W0-shape upgrade, not the actual target data, ownership/ACLs or full managed Supabase behavior.

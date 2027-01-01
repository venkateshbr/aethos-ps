# Aethos pilot migration versions (#669)

| Version | Owner/work | Status |
| --- | --- | --- |
| `0124` | #630 — reconcile billing schema | Implemented in this PR |
| `0125` | #625 / PR #658 — migration ledger, `0125_schema_migration_ledger.sql` | Assigned; rename the unshipped `0124` file and update references/tests on #658 |
| `0126` | #663 — A7 privilege hardening | Assigned; supersedes A7's plan placeholder `0124` |
| `0127` | #674 — C1 financial immutability and DB period lock | Assigned |
| `0128` | #635 — FB1 invoice-line sources and atomic claims | Reserved |
| `0129` | #675 — FB2 capped-T&M headroom | Reserved |
| `0130` | #676 — FB5 one journal per business event | Reserved |
| `0131` | #678 — FE1 server-side ledger aggregation | Reserved |

Ascending versions are apply order, not approval to ship. G0.1 reconciliation and
G0.2 applier acceptance precede the first migration-enabled deploy. C1 must
precede FB5; FB1 must precede FB2. Other plan dependencies still apply. Do not
ship a higher slot past a required lower slot and fill the gap later. No
placeholder SQL for a reservation. Coordinate extra files, split migrations,
or any deliberate reorder with Dhruva on #669 and the affected PRs before merge;
update this register and the release manifest. Do not renumber published/applied
history. CI/release must reject duplicate versions even when filenames differ.

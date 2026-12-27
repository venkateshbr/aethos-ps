# Issue reconciliation — 2026-12-25

Source: `gh issue list --state all --limit 400` (400 issues, run by the owner), checked against
`AETHOS_PS_DECISIONS_AND_DESIGN_REGISTER_2026-12-24.md` and both implementation plans.

## 1. Review issues #619–#654: all tracked

- All 34 live review issues are **open**: #619–#645, #648–#654. #646 and #647 were closed as duplicates of #566 and #567 (as the register says).
- #644, #651, #653 were auto-closed by `feature-role-guard.yml` and reopened today with `agent:vishwa`.
- **Gap:** none of the 31 non-feature review issues has an `agent:*` label. Under `docs/agents/triage-labels.md` an issue needs an `agent:*` label and `status:assigned` before work starts. Label each one as its batch begins, not all at once.

## 2. Plan items with no issue

| Plan item | Why missing | Action |
|---|---|---|
| FA7j, FB2, FB5, FB8, FB9 over-payment + Stripe clearing, FC13 | Waiting on P1 decisions (DEC-11–17, 21, 22, 28) | File once decided |
| FC7 | Covered by #515 | None |
| **WS-A: A2** Hermes profile lockdown | Not filed | File (security, after functional phases per DEC-04) |
| **WS-A: A4** PII masking at the Hermes/broker chokepoints | #498 covers scanned PDFs only | File, or widen #498 |
| **WS-A: A5** nginx 404 on `/api/v1/atlas-tools/` | Not filed | File |
| **WS-A: A6** committed test-account JSON files | Not filed | File |
| **WS-A: A7** `0124_privilege_revokes.sql` | Not filed | File |
| **WS-A: A8** privilege checks on documents, billing portal, Inbox escalate | Not filed | File |
| **WS-A: A10** fail startup on empty secrets | #536 covers the Hermes key only | File, or widen #536 |
| **NEW (found 2026-12-24/25):** self-hosted `supabase-aethos` on the VPS publishes the pooler (5432/6543) and Kong (8000/8443) on 0.0.0.0; n8n on 32768 | FACT-6, not filed | **Filed 2026-12-25 as #655** |
| **NEW:** which database the deployed API uses (cloud project in `.env` or VPS Supabase) | FACT-1, reopened by the VPS finding | Confirm before FA1/FA7g/FA7h |

## 3. Hygiene on existing open issues

**No `type:*` label** (they will not show in type-filtered views):
#615, #613, #610, #606, #595, #358, #359, #360, #361, #362, #363.
Do **not** give #358–#363 `type:feature` without `agent:vishwa`: the role guard will close them. Use `type:task`.

**Stuck in `status:in-qa` for a long time** (verify or move back): #353, #354, #355, #356, #357, #365, #550, #595.

**Old umbrella epics** that predate the 2026-12 review and overlap it: #278, #368, #572, #573, #574. Recommend: comment linking the new plan items, then close as superseded, or keep one as the parent.

**Possibly stale:** #95 (`STRIPE_CONNECT_CLIENT_ID` placeholder). The sister issue #94 is closed. Check the deployed env before deciding.

**Old P3 backlog** #410–#419: already mapped to FL / FH4 / FL2 in the register; no action.

## 4. Proposed batch 1 (phase 0, smallest first)

| Issue | Item | Agent label | Notes |
|---|---|---|---|
| #631 | FA7h send requires approved | `agent:karya` | Code fix only; tenant reset script shown before running (DEC-09) |
| #625 | FA7a deploy applies migrations | `agent:sthira` | Server migrate container last ran ~3 months ago |
| #626 | FA7b failing jobs end as Failed | `agent:karya` | |
| #627 | FA7c empty model reply falls through | `agent:karya` | Agent change → eval pack update |
| #628 | FA7d tenant_id in agent logs | `agent:karya` | |

Then batch 2: #619 FA1, #620 FA2, #634 FA7l, #630 FA7g (need the DB question in §2 answered first).

## 5. Commands for the owner to run

**Applied 2026-12-25:** batch 1 assigned (#625 `agent:sthira`; #626, #627, #628, #631 `agent:karya`, all `status:assigned`); type labels added to #615, #613 (`type:bug`) and #610, #606, #595, #358–#363 (`type:task`).

```bash
# Batch 1: assign
for n in 631 626 627 628; do gh issue edit $n --repo venkateshbr/aethos-ps --add-label agent:karya --add-label status:assigned --remove-label status:triage; done
gh issue edit 625 --repo venkateshbr/aethos-ps --add-label agent:sthira --add-label status:assigned --remove-label status:triage

# Missing type labels
for n in 615 613; do gh issue edit $n --repo venkateshbr/aethos-ps --add-label type:bug --add-label status:triage; done
for n in 610 606 595 358 359 360 361 362 363; do gh issue edit $n --repo venkateshbr/aethos-ps --add-label type:task; done
```

The P0 issue for the exposed ports (§2) was filed as #655.

⚠ DRAFT ONLY — Requires review and approval by a qualified Alvarez and Marsal professional before use.

#!/usr/bin/env python3
"""Compare #630 snapshots; no DB access and no ledger writes."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIG = "backend/supabase/migrations"
PIN = "44a50aed150544f17fc6f3f259797d792361825d"

LEGACY_ONLY = {
    ("column", "invoices.billing_run_id"),
    ("column", "invoices.type"),
    ("constraint", "invoices.invoices_billing_run_id_fkey"),
    ("constraint", "invoices.invoices_type_check"),
    ("index", "billing_runs.idx_billing_runs_tenant_id"),
    ("policy", "billing_runs.billing_runs_tenant"),
}
CLEAN_ONLY = {
    ("column", f"billing_runs.{name}") for name in ("approved_at", "approved_by", "invoiced_at")
} | {
    ("constraint", "billing_runs.billing_runs_period_order"),
    ("constraint", "invoice_lines.ck_il_tax_amount_pos"),
    *[("constraint", f"invoices.ck_invoices_{name}_pos") for name in ("subtotal", "tax_total", "total")],
}
CATEGORIES = {"relation", "column", "constraint", "index", "trigger", "policy", "routine", "enum", "sequence"}
METRICS = {
    "0104_stale_labels", "0110_missing_or_conflicting_7910", "0121_inconsistent_webhook_state",
    "630_reversed_periods", "630_negative_invoice_amounts", "630_negative_line_tax",
    "630_orphaned_or_cross_tenant_runs",
}


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def manifest():
    """Recompute the exact historical manifest and reject changed/missing/late files."""
    paths = sorted(git("ls-tree", "-r", "--name-only", PIN, "--", MIG).decode().splitlines())
    checksums = {}
    for path in paths:
        name = Path(path).name
        if not re.fullmatch(r"\d{4}_[a-zA-Z0-9_.-]+\.sql", name):
            raise ValueError(f"unexpected historical filename: {name}")
        blob = git("show", f"{PIN}:{path}")
        if (ROOT / path).read_bytes() != blob:
            raise ValueError(f"historical SQL differs from W0 pin: {name}")
        checksums[name] = hashlib.sha256(blob).hexdigest()
    versions = [name[:4] for name in checksums]
    actual = {p.name for p in (ROOT / MIG).glob("*.sql") if p.name[:4] <= "0123"}
    if len(versions) != 118 or len(set(versions)) != 118 or actual != set(checksums):
        raise ValueError("unexpected historical migration manifest")
    return checksums


def snapshot(path):
    rows = {}
    for line in path.read_text().splitlines():
        kind, name, definition = json.loads(line)
        if (kind, name) in rows:
            raise ValueError(f"duplicate record: {kind}/{name}")
        rows[kind, name] = definition
    if {kind for kind, _ in rows} & CATEGORIES != CATEGORIES:
        raise ValueError("incomplete structural snapshot")
    return rows


def check(reference, target, checksums, phase):
    def catalog(rows):
        return {k: v for k, v in rows.items() if k[0] in CATEGORIES}

    ref, tgt = catalog(reference), catalog(target)
    extras, missing = tgt.keys() - ref.keys(), ref.keys() - tgt.keys()
    changed = {k for k in ref.keys() & tgt.keys() if ref[k] != tgt[k]}
    expected = (LEGACY_ONLY, CLEAN_ONLY) if phase == "legacy" else (set(), set())
    if (extras, missing) != expected or changed:
        raise ValueError(f"catalog mismatch: target-only={sorted(extras)}, reference-only={sorted(missing)}, changed={sorted(changed)}")
    if phase == "legacy":
        # Previously present columns and constraints are also checked in 0124.
        # The redundant legacy policy/index definitions require explicit review.
        for k in sorted(LEGACY_ONLY):
            print(f"legacy {k[0]} {k[1]}: {json.dumps(tgt[k])}")
    if phase == "clean-parity":
        print(f"PASS: {len(ref)} matching catalog entries")
        return
    history = {key: value for (kind, key), value in target.items() if kind == "history"}
    prefix = {name[:4]: True for name in checksums if name[:4] <= "0103"}
    if len(prefix) != 99 or history != prefix:
        raise ValueError("Supabase history is not exactly the W0 prefix (99 through 0103)")
    if target.get(("environment", "postgres_major")) != 17:
        raise ValueError("expected PostgreSQL 17")
    if target.get(("environment", "migration_ledger_absent")) is not True:
        raise ValueError("unexpected existing applier ledger; do not rebaseline")
    triggers = target.get(("environment", "ensure_rls"))
    if not (
        isinstance(triggers, list) and len(triggers) == 1
        and isinstance(triggers[0], list) and len(triggers[0]) == 5
        and triggers[0][:3] == ["ensure_rls", "ddl_command_end", "O"]
        and triggers[0][4] is True
    ):
        raise ValueError("unexpected ensure_rls configuration; confirm provider baseline")
    metrics = {key: value for (kind, key), value in target.items() if kind == "violations"}
    if set(metrics) != METRICS or any(type(v) is not int or v != 0 for v in metrics.values()):
        raise ValueError(f"data preconditions failed: {metrics}")
    print(f"PASS: {phase}; {len(ref.keys() & tgt.keys())} common catalog entries, "
          f"{len(history)} recorded versions, {len(metrics)} zero-violation checks")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("legacy", "reconciled", "clean-parity"))
    parser.add_argument("reference", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--manifest-out", type=Path, help="write historical file/checksum map after reconciled comparison")
    args = parser.parse_args()
    if args.manifest_out and args.phase != "reconciled":
        parser.error("manifest output requires reconciled comparison")
    try:
        checksums = manifest()
        check(snapshot(args.reference), snapshot(args.target), checksums, args.phase)
        if args.manifest_out:
            with args.manifest_out.open("x") as output:
                json.dump(checksums, output, sort_keys=True, indent=2)
                output.write("\n")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"REFUSE baseline: {exc}\n")


if __name__ == "__main__":
    main()

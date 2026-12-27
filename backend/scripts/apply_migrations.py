#!/usr/bin/env python3
"""Deploy-time migration applier (runs on the VPS, where the DB is reachable).

#625 (FA7a): every deploy applies the migrations the database lacks, or fails.

How it decides what to run
--------------------------
Applied migrations are recorded in ``public.schema_migration_ledger`` (one row
per file). On each run every file under ``supabase/migrations/`` that has no
ledger row is applied in filename order and recorded.

First run against a database that predates the ledger: the historical
migrations are not idempotent, so they must not be replayed. Every file up to
and including ``BASELINE`` is recorded as already applied without running it
(override with ``MIGRATIONS_BASELINE``); later files are applied. A database
with no ``public.tenants`` table is treated as fresh and gets the full history.

``APPLY_MIGRATIONS`` (comma-separated filenames) is now optional and means
"re-apply these even though they are recorded" — only for idempotent files.

Each file is sent as one simple-protocol query, which Postgres runs as a single
implicit transaction (files with their own BEGIN/COMMIT keep them), followed
by the ledger insert. A failure exits non-zero; the ``api`` service depends on
this one completing successfully, so the new build does not start.

Used by the one-shot ``migrate`` service in docker-compose.hostinger.yml.
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

MIG_DIR = Path(__file__).resolve().parents[1] / "supabase" / "migrations"

# Last migration known to be applied to the existing database before the ledger
# existed (review register, 2026-12: "0123 is applied").
BASELINE = "0123_agent_tool_invocations_erp_firewall.sql"

LEDGER_TABLE = "schema_migration_ledger"
SAFE_NAME = re.compile(r"[0-9]{4}[a-z]?_[A-Za-z0-9_.-]+\.sql")

# Kept identical in effect to migration 0124 so a database built from the
# migration files matches one bootstrapped by this script.
LEDGER_DDL = f"""
CREATE TABLE IF NOT EXISTS public.{LEDGER_TABLE} (
    filename    TEXT PRIMARY KEY,
    checksum    TEXT NOT NULL,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    baselined   BOOLEAN NOT NULL DEFAULT false
);
ALTER TABLE public.{LEDGER_TABLE} ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.{LEDGER_TABLE} FROM PUBLIC, anon, authenticated;
"""


class MigrationPlanError(RuntimeError):
    """The applier cannot decide safely what to run."""


@dataclass
class MigrationPlan:
    record_only: list[str] = field(default_factory=list)
    apply: list[str] = field(default_factory=list)


def migration_filenames(directory: Path = MIG_DIR) -> list[str]:
    return sorted(p.name for p in directory.glob("*.sql"))


def plan_migrations(
    files: list[str],
    *,
    applied: set[str],
    database_is_fresh: bool,
    baseline: str | None,
    force: list[str] | None = None,
) -> MigrationPlan:
    """Decide which files to record as already applied and which to run."""
    files = sorted(files)
    force = force or []
    unknown = [name for name in force if name not in files]
    if unknown:
        raise MigrationPlanError(f"APPLY_MIGRATIONS names files that do not exist: {unknown}")

    plan = MigrationPlan()
    if not applied and not database_is_fresh:
        if baseline is None or baseline not in files:
            raise MigrationPlanError(
                "existing database has no migration ledger and the baseline "
                f"({baseline!r}) is not a migration file; set MIGRATIONS_BASELINE "
                "to the last migration already applied"
            )
        plan.record_only = [name for name in files if name <= baseline]

    done = applied | set(plan.record_only)
    pending = [name for name in files if name not in done]
    plan.apply = sorted(set(pending) | set(force))
    return plan


def _checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _record_sql(name: str, checksum: str, *, baselined: bool) -> str:
    # Values are embedded because the statement rides in the same simple-protocol
    # query as the migration; both are validated to a safe alphabet first.
    if not SAFE_NAME.fullmatch(name) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise MigrationPlanError(f"unsafe migration filename or checksum: {name!r}")
    return (
        f"INSERT INTO public.{LEDGER_TABLE} (filename, checksum, baselined) "
        f"VALUES ('{name}', '{checksum}', {'true' if baselined else 'false'}) "
        "ON CONFLICT (filename) DO UPDATE SET checksum = EXCLUDED.checksum, applied_at = now();"
    )


def main() -> int:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        print("apply_migrations: DATABASE_URL not set", file=sys.stderr, flush=True)
        return 1

    force = [n.strip() for n in os.environ.get("APPLY_MIGRATIONS", "").split(",") if n.strip()]
    baseline = os.environ.get("MIGRATIONS_BASELINE", "").strip() or BASELINE
    files = migration_filenames()

    import psycopg

    with psycopg.connect(database_url, autocommit=True, connect_timeout=30) as conn:
        with conn.cursor() as cur:
            # No advisory lock: DATABASE_URL may go through a transaction-mode
            # pooler, where a session lock would leak onto a pooled backend.
            # The deploy workflow's concurrency group keeps deploys serial.
            cur.execute("SELECT to_regclass('public.tenants') IS NULL")
            database_is_fresh = bool(cur.fetchone()[0])
            cur.execute(LEDGER_DDL)
            cur.execute(f"SELECT filename FROM public.{LEDGER_TABLE}")
            applied = {row[0] for row in cur.fetchall()}

            try:
                plan = plan_migrations(
                    files,
                    applied=applied,
                    database_is_fresh=database_is_fresh,
                    baseline=baseline,
                    force=force,
                )
            except MigrationPlanError as exc:
                print(f"apply_migrations: ERROR {exc}", file=sys.stderr, flush=True)
                return 1

            if plan.record_only:
                print(
                    f"apply_migrations: baselining {len(plan.record_only)} migrations "
                    f"through {plan.record_only[-1]} (recorded, not run)",
                    flush=True,
                )
                for name in plan.record_only:
                    cur.execute(_record_sql(name, _checksum(MIG_DIR / name), baselined=True))

            if not plan.apply:
                print("apply_migrations: nothing pending", flush=True)

            for name in plan.apply:
                path = MIG_DIR / name
                print(f"apply_migrations: applying {name} ...", flush=True)
                try:
                    cur.execute(path.read_text(encoding="utf-8"))
                    cur.execute(_record_sql(name, _checksum(path), baselined=False))
                except Exception as exc:
                    print(
                        f"apply_migrations: ERROR applying {name}: {exc}",
                        file=sys.stderr,
                        flush=True,
                    )
                    return 1
                print(f"apply_migrations: applied {name}", flush=True)

    print("apply_migrations: done", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

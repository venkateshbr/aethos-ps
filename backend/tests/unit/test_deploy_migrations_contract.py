"""#625 (FA7a) — every deploy applies pending migrations, or fails.

Before this change the deploy applied only the filenames an operator typed into
the workflow form, kept no record of what was applied, and nothing depended on
the applier, so a deploy with an unapplied migration stayed green.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from scripts import apply_migrations as am

pytestmark = pytest.mark.unit

_REPO_ROOT = Path(__file__).resolve().parents[3]
_COMPOSE = _REPO_ROOT / "docker-compose.hostinger.yml"
_REGISTRY_COMPOSE = _REPO_ROOT / "docker-compose.hostinger.registry.yml"
_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "deploy-hostinger.yml"
_MIGRATIONS = _REPO_ROOT / "backend" / "supabase" / "migrations"

FILES = ["0001_a.sql", "0002_b.sql", "0003_c.sql", "0004_d.sql"]


# --- planning -------------------------------------------------------------


def test_existing_database_without_ledger_is_baselined_then_newer_files_apply() -> None:
    plan = am.plan_migrations(
        FILES, applied=set(), database_is_fresh=False, baseline="0002_b.sql"
    )
    assert plan.record_only == ["0001_a.sql", "0002_b.sql"]
    assert plan.apply == ["0003_c.sql", "0004_d.sql"]


def test_fresh_database_applies_the_whole_history() -> None:
    plan = am.plan_migrations(FILES, applied=set(), database_is_fresh=True, baseline="0002_b.sql")
    assert plan.record_only == []
    assert plan.apply == FILES


def test_ledger_decides_once_it_has_rows() -> None:
    plan = am.plan_migrations(
        FILES,
        applied={"0001_a.sql", "0002_b.sql", "0003_c.sql"},
        database_is_fresh=False,
        baseline="0002_b.sql",
    )
    assert plan.record_only == []
    assert plan.apply == ["0004_d.sql"]


def test_nothing_pending_is_a_no_op() -> None:
    plan = am.plan_migrations(FILES, applied=set(FILES), database_is_fresh=False, baseline=None)
    assert plan.record_only == [] and plan.apply == []


def test_out_of_order_gap_is_still_applied() -> None:
    """A migration merged late with a lower number must not be skipped."""
    plan = am.plan_migrations(
        FILES,
        applied={"0001_a.sql", "0003_c.sql", "0004_d.sql"},
        database_is_fresh=False,
        baseline=None,
    )
    assert plan.apply == ["0002_b.sql"]


def test_existing_database_without_ledger_and_unknown_baseline_refuses() -> None:
    with pytest.raises(am.MigrationPlanError):
        am.plan_migrations(FILES, applied=set(), database_is_fresh=False, baseline="9999_x.sql")
    with pytest.raises(am.MigrationPlanError):
        am.plan_migrations(FILES, applied=set(), database_is_fresh=False, baseline=None)


def test_forced_files_are_reapplied_even_when_recorded() -> None:
    plan = am.plan_migrations(
        FILES,
        applied=set(FILES),
        database_is_fresh=False,
        baseline=None,
        force=["0003_c.sql"],
    )
    assert plan.apply == ["0003_c.sql"]


def test_forced_unknown_file_refuses() -> None:
    with pytest.raises(am.MigrationPlanError):
        am.plan_migrations(
            FILES, applied=set(FILES), database_is_fresh=False, baseline=None, force=["nope.sql"]
        )


# --- repository facts -----------------------------------------------------


def test_baseline_names_a_real_migration_and_ledger_migration_follows_it() -> None:
    names = am.migration_filenames(_MIGRATIONS)
    assert am.BASELINE in names
    after = names[names.index(am.BASELINE) + 1 :]
    assert after, "the ledger migration must sort after the baseline"
    ledger_sql = (_MIGRATIONS / after[0]).read_text(encoding="utf-8")
    assert am.LEDGER_TABLE in ledger_sql


def test_every_migration_filename_is_safe_and_unique() -> None:
    names = am.migration_filenames(_MIGRATIONS)
    assert names == sorted(names)
    assert len(names) == len(set(names))
    for name in names:
        assert am.SAFE_NAME.fullmatch(name), name


def test_ledger_is_closed_to_api_roles() -> None:
    """A public table without RLS is readable through PostgREST."""
    for sql in (am.LEDGER_DDL, _ledger_migration_sql()):
        assert "ENABLE ROW LEVEL SECURITY" in sql
        assert "REVOKE ALL" in sql and "anon" in sql and "authenticated" in sql


def _ledger_migration_sql() -> str:
    names = am.migration_filenames(_MIGRATIONS)
    return (_MIGRATIONS / names[names.index(am.BASELINE) + 1]).read_text(encoding="utf-8")


# --- compose and workflow wiring -----------------------------------------


@pytest.mark.parametrize("compose_path", [_COMPOSE, _REGISTRY_COMPOSE])
def test_api_starts_only_after_migrations_succeed(compose_path: Path) -> None:
    services = yaml.safe_load(compose_path.read_text(encoding="utf-8"))["services"]
    migrate = services["migrate"]
    assert "profiles" not in migrate, "migrate must run on every deploy, not behind a profile"
    assert migrate["restart"] == "no"
    assert services["api"]["depends_on"]["migrate"] == {
        "condition": "service_completed_successfully"
    }


def test_workflow_always_confirms_migrations_and_fails_when_it_cannot() -> None:
    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["deploy"]["steps"]
    confirm = next(s for s in steps if "migrations" in s.get("name", "").lower())
    assert confirm["if"].replace(" ", "") == "${{always()}}"
    script = confirm["run"]
    assert "apply_migrations: done" in script
    assert "::warning::could not confirm" not in script
    assert script.rstrip().endswith("exit 1")

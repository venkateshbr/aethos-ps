"""Behavioral tests for the read-only existing-project SSH entry point."""

import json
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/deploy/hostinger-deploy.sh"


@pytest.fixture
def project(tmp_path):
    workdir = tmp_path / "manager"
    workdir.mkdir(mode=0o700)
    manifest = workdir / "compose.yml"
    manifest.touch(mode=0o600)
    envfile = workdir / ".env"
    envfile.write_text("FIXTURE=do-not-print-this\n")
    envfile.chmod(0o600)
    labels = {
        "com.docker.compose.project": "aethos-ps",
        "com.docker.compose.project.working_dir": str(workdir),
        "com.docker.compose.project.config_files": str(manifest),
        "com.docker.compose.project.environment_file": str(envfile),
        "com.docker.compose.oneoff": "False",
    }
    rows = [
        dict(id=f"{i:064x}", labels={**labels, "com.docker.compose.service": name},
             state={"Status": "running", "Health": {"Status": "healthy"}})
        for i, name in enumerate(("api", "frontend", "worker", "timesheet"), start=1)
    ]
    rows.append(dict(id=f"{5:064x}", labels={**labels, "com.docker.compose.service": "migrate"},
                     state={"Status": "exited", "ExitCode": 0}))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "docker"
    fake.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ['FAKE_LOG'], 'a') as out:
    print(json.dumps(args), file=out)
rows = json.loads(Path(os.environ['FAKE_ROWS']).read_text())
if args == ['--host', 'unix:///var/run/docker.sock', 'ps', '--all', '--quiet', '--no-trunc',
            '--filter', 'label=com.docker.compose.project=aethos-ps']:
    print(*(row['id'] for row in rows), sep='\\n')
elif args[:4] == ['--host', 'unix:///var/run/docker.sock', 'container', 'inspect']:
    for row in rows:
        print(json.dumps(dict(Id=row['id'], Labels=row['labels'], State=row['state']['Status'],
                              Health=row['state'].get('Health', {}).get('Status'),
                              ExitCode=row['state'].get('ExitCode', 0))))
else:
    sys.exit('unexpected Docker command')
""")
    fake.chmod(0o700)
    return rows, workdir, bin_dir


def invoke(project, *args):
    rows, workdir, bin_dir = project
    parent = workdir.parent
    record, source = parent / "calls", parent / "rows.json"
    source.write_text(json.dumps(rows))
    result = subprocess.run(
        ["bash", SCRIPT, *args], text=True, capture_output=True, check=False,
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
             "FAKE_LOG": str(record), "FAKE_ROWS": str(source),
             "DOCKER_HOST": "tcp://fake.invalid", "DOCKER_CONTEXT": "untrusted"},
    )
    calls = [json.loads(row) for row in record.read_text().splitlines()] if record.exists() else []
    return result, calls


@pytest.mark.parametrize("args", [(), ("--apply",), ("--existing-preflight", "other"),
                                  ("--existing-preflight", "aethos-ps", "--apply")])
def test_unrecognized_or_mutating_invocation_never_calls_docker(project, args):
    result, calls = invoke(project, *args)
    assert result.returncode != 0
    assert not calls


@pytest.mark.parametrize(("case", "status"), [
    ("presence-only", "manager_ownership_unverified"),
    ("missing-dir", "labelled_workdir_unavailable"),
    ("missing-env", "labelled_env_unavailable_or_not_private"),
    ("not-private", "labelled_env_unavailable_or_not_private"),
    ("drift", "inconsistent_source_labels"),
    ("running-migrate", "unexpected_service_state"),
    ("unexpected-service", "unexpected_service_state"),
    ("duplicate-api", "unexpected_service_state"),
    ("unhealthy-worker", "unexpected_service_state"),
])
def test_existing_preflight_fails_closed_without_printing_paths_or_secrets(project, case, status):
    rows, workdir, _ = project
    if case == "missing-dir":
        workdir.rename(workdir.with_name("moved"))
    if case == "missing-env":
        (workdir / ".env").unlink()
    if case == "not-private":
        (workdir / ".env").chmod(0o644)
    if case == "drift":
        rows[0]["labels"]["com.docker.compose.project.working_dir"] += "-different"
    if case == "running-migrate":
        rows[-1]["state"]["Status"] = "running"
    if case in {"unexpected-service", "duplicate-api"}:
        rows[1]["labels"]["com.docker.compose.service"] = "other" if case == "unexpected-service" else "api"
    if case == "unhealthy-worker":
        rows[2]["state"]["Health"]["Status"] = "unhealthy"
    result, calls = invoke(project, "--existing-preflight", "aethos-ps")
    assert result.returncode != 0
    assert status in result.stderr
    assert str(workdir.parent) not in result.stdout + result.stderr
    assert "do-not-print-this" not in result.stdout + result.stderr
    assert len(calls) == 2
    assert calls[0][2] == "ps"
    assert calls[1][2:4] == ["container", "inspect"]

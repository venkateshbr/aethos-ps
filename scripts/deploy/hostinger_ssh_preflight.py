"""Inventory only. Docker's historical labels cannot authorize a managed deploy."""

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

PROJECT = "aethos-ps"
SERVICES = {"api", "worker", "frontend", "timesheet"}
PREFIX = "com.docker.compose."
SOURCE_LABELS = ("project.working_dir", "project.config_files", "project.environment_file")
ID = re.compile(r"[0-9a-f]{64}")
DOCKER = ("docker", "--host", "unix:///var/run/docker.sock")
FORMAT = '{"Id":{{json .Id}},"Labels":{{json .Config.Labels}},"State":{{json .State.Status}},"Health":{{if .State.Health}}{{json .State.Health.Status}}{{else}}null{{end}},"ExitCode":{{json .State.ExitCode}}}'


def docker(*args):
    env = os.environ.copy()
    env.pop("DOCKER_CONTEXT", None)
    env.pop("DOCKER_HOST", None)
    return subprocess.run(
        [*DOCKER, *args], env=env, check=True, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=15,
    ).stdout


def usable(path, *, directory=False, private=False):
    if not path.is_absolute() or path.resolve(strict=True) != path:
        return False
    info = path.stat()
    if directory:
        return stat.S_ISDIR(info.st_mode)
    return stat.S_ISREG(info.st_mode) and (
        not private or (info.st_uid in {0, os.geteuid()} and not info.st_mode & 0o077)
    )


def readback():
    ids = docker("ps", "--all", "--quiet", "--no-trunc",
                 "--filter", f"label={PREFIX}project={PROJECT}").splitlines()
    if not ids:
        return "project_inventory_unavailable"
    if len(ids) > 5 or len(set(ids)) != len(ids) or not all(ID.fullmatch(i) for i in ids):
        return "unexpected_service_state"
    rows = [json.loads(line) for line in docker(
        "container", "inspect", "--format", FORMAT, *ids,
    ).splitlines()]
    if len(rows) != len(ids) or {row["Id"] for row in rows} != set(ids):
        return "project_inventory_unavailable"

    sources = []
    seen = set()
    for row in rows:
        labels = row["Labels"]
        service = labels.get(PREFIX + "service")
        if (labels.get(PREFIX + "project") != PROJECT
                or labels.get(PREFIX + "oneoff") != "False"
                or service in seen):
            return "unexpected_service_state"
        seen.add(service)
        if service == "migrate" and row["State"] == "exited" and row["ExitCode"] == 0:
            continue  # Historical one-shot; neither a target nor a recovery source.
        if service not in SERVICES or row["State"] != "running" or row["Health"] != "healthy":
            return "unexpected_service_state"
        sources.append(tuple(labels.get(PREFIX + key, "") for key in SOURCE_LABELS))
    if seen - {"migrate"} != SERVICES:
        return "unexpected_service_state"
    if any(source != sources[0] for source in sources):
        return "inconsistent_source_labels"

    workdir, manifests, env_files = sources[0]
    try:
        if not usable(Path(workdir), directory=True):
            return "labelled_workdir_unavailable"
    except OSError:
        return "labelled_workdir_unavailable"
    for paths, private, status in (
        (manifests, False, "labelled_compose_unavailable"),
        (env_files, True, "labelled_env_unavailable_or_not_private"),
    ):
        try:
            if not all(usable(Path(path), private=private) for path in paths.split(",")):
                return status
        except OSError:
            return status
    # Presence is not provenance, precedence, or proof of safe apply/rollback.
    return "manager_ownership_unverified"


def main():
    try:
        status = readback()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, AttributeError, TypeError, RuntimeError):
        status = "project_inventory_unavailable"
    print(f"HOLD: {status} (no deployment attempted)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

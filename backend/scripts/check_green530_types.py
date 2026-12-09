"""Fail-closed incremental release type gate for #530 (not a full backend check).

Run with: uv run --with mypy==2.4.1 python -m scripts.check_green530_types
Negative control: append --self-test to prove a scoped type error fails mypy.
Imported modules are intentionally skipped; this gate checks only the explicit
source files below. Full backend typing and the remaining changed modules are debt.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MYPY_VERSION = "2.4.1"
ALLOWLIST = (
    "app/green530.py",
    "app/main.py",
    "app/core/paired_stop.py",
    "app/core/stream_lifecycle.py",
    "app/services/hermes_client.py",
    "app/services/atlas_broker.py",
)
FLAGS = ("--follow-imports=skip", "--ignore-missing-imports", "--no-incremental", "--show-error-codes")
PROBE = '__green530_type_gate_probe__: int = "this must fail"'


def run(paths: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "mypy", *FLAGS, *paths],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    try:
        installed = importlib.metadata.version("mypy")
    except importlib.metadata.PackageNotFoundError:
        print("FAIL: mypy is missing", file=sys.stderr)
        return 1
    if installed != MYPY_VERSION:
        print(f"FAIL: expected mypy {MYPY_VERSION}, got {installed}", file=sys.stderr)
        return 1
    if any(not (ROOT / path).is_file() for path in ALLOWLIST):
        print("FAIL: a scoped source file is missing", file=sys.stderr)
        return 1
    print(f"Incremental #530 type gate: mypy {installed}; allowlist: {', '.join(ALLOWLIST)}", flush=True)
    baseline = run(ALLOWLIST)
    print(baseline.stdout, end="")
    if baseline.returncode:
        print(f"FAIL: scoped mypy exited {baseline.returncode}", file=sys.stderr)
        return 1
    if args.self_test:
        with tempfile.TemporaryDirectory(prefix="green530-mypy-") as temp:
            injected = Path(temp) / "green530_type_probe.py"
            injected.write_text((ROOT / ALLOWLIST[0]).read_text() + "\n" + PROBE + "\n")
            result = run((str(injected),))
            if result.returncode == 0 or "Incompatible types in assignment" not in result.stdout:
                print(f"FAIL: scoped type error was not rejected: {result.stdout}", file=sys.stderr)
                return 1
            print("PASS: deliberate scoped type error rejected by mypy")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

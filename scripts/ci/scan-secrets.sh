#!/usr/bin/env bash
# Scan new commits, not known exposures retained in pre-existing history (DEC-10).
set -euo pipefail

config="$(cd -- "$(dirname -- "$0")/../.." && pwd)/.gitleaks.toml"
repo=${1:?repository path required}
base=$(git -C "$repo" rev-parse --verify --end-of-options "${2:?base required}^{commit}")
tip=$(git -C "$repo" rev-parse --verify --end-of-options "${3:?tip required}^{commit}")
# Exit 13 means a finding; CLI/config errors also fail the job.
flags=(--config "$config" --no-banner --redact=100 --ignore-gitleaks-allow --exit-code 13)
gitleaks git "${flags[@]}" --log-opts="--diff-merges=first-parent $base..$tip" "$repo"

# The patch scan can miss a multiline field when only its value changed.
# Check the full candidate for the JSON rule, without re-gating legacy findings.
snapshot=$(mktemp -d)
trap 'rm -rf -- "$snapshot"' EXIT
git -C "$repo" archive "$tip" | tar -x -C "$snapshot"
gitleaks dir "${flags[@]}" --enable-rule aethos-json-credential "$snapshot"

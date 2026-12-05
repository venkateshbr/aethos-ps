#!/usr/bin/env bash
# Read-only SSH-side preflight for the existing Hostinger project.
# The former source-sync deploy is retired: it could replace an existing project.
set +x
set -euo pipefail

if [[ $# == 1 && ( $1 == --help || $1 == -h ) ]]; then
  printf '%s\n' 'On the approved VPS via SSH: hostinger-deploy.sh --existing-preflight aethos-ps' \
    'Docker and labelled-path readback only. All apply/rollback invocations are disabled.'
  exit 0
fi
if [[ $# != 2 || $1 != --existing-preflight || $2 != aethos-ps ]]; then
  printf '%s\n' 'HOLD: unsupported_command (see --help; no deployment attempted)' >&2
  exit 2
fi

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
exec python3 -I "$script_dir/hostinger_ssh_preflight.py"

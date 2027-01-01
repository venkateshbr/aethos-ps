#!/usr/bin/env bash
# Exercise the same gate used by CI against disposable Git commits.
set -euo pipefail

gate="$(cd -- "$(dirname -- "$0")" && pwd)/scan-secrets.sh"
repo=$(mktemp -d)
trap 'rm -rf -- "$repo"' EXIT
git -C "$repo" init -q
git -C "$repo" config user.name 'Secret scan regression'
git -C "$repo" config user.email 'secret-scan@example.invalid'
git -C "$repo" config commit.gpgsign false
git -C "$repo" commit -qm base --allow-empty
base=$(git -C "$repo" rev-parse HEAD)

commit_json() {
  # Assemble JSON at runtime so the examples are not stored as credentials.
  printf '{\n  "%s": %s\n}\n' "$1" "$2" > "$repo/$3"
  git -C "$repo" add -- "$3"
  git -C "$repo" commit -qm 'Add synthetic scan fixture'
}

commit_json password '""' empty.json
commit_json jwt 'null' unset.json
commit_json password_hint '"not a credential"' metadata.json
bash "$gate" "$repo" "$base" HEAD
clean=$(git -C "$repo" rev-parse HEAD)

expect_block() {
  local code=0
  bash "$gate" "$repo" "$1" HEAD || code=$?
  if [[ "$code" != 13 ]]; then
    printf 'Expected secret gate to block %s (exit 13), got %s\n' "$2" "$code" >&2
    exit 1
  fi
  printf 'Secret gate blocked %s (exit 13)\n' "$2"
}

commit_json password '"a\"aaaa"' planted-password.json
expect_block "$clean" 'a JSON password with an escaped quote'
# An empty commit range still checks the candidate snapshot.
expect_block HEAD 'a planted password in the candidate snapshot'
git -C "$repo" rm -q -- planted-password.json
git -C "$repo" commit -qm 'Remove synthetic fixture'
expect_block "$clean" 'a planted password added and removed within the push'

clean=$(git -C "$repo" rev-parse HEAD)
commit_json JWT '"xyxyxyxy"' planted-session.JSON
expect_block "$clean" 'an opaque JWT field value in an uppercase JSON extension'

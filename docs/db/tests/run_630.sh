#!/usr/bin/env bash
# Run on a Docker host only; no network, live config, secrets or production data.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
out=$(mktemp -d "${TMPDIR:-/tmp}/aethos-630.XXXXXXXX")
name="dhruva-aethos-w1-t129f4a16-${out##*.}"
echo "Sandbox: $name; evidence directory: $out"
verify_cleanup() {
    local remaining
    remaining=$(docker ps -aq --filter "name=^/${name}$") || return 1
    if [[ -n $remaining ]]; then
        printf 'Sandbox still exists: %s\n' "$name" >&2
        return 1
    fi
    printf 'Verified sandbox removed: %s\n' "$name"
}
# Foreground, time-bounded PID 1 plus --rm; no external stop/remove needed.
status=0
docker run --rm --network none --pull never --name "$name" \
    --mount "type=bind,source=$root,target=/repo,readonly" \
    --mount "type=bind,source=$out,target=/evidence" \
    --entrypoint timeout \
    public.ecr.aws/supabase/postgres:17.6.1.106 \
    -k 15 180 bash /repo/docs/db/tests/in_container_630.sh || status=$?
verify_cleanup
(( status == 0 )) || exit "$status"
cd "$root"
verify() { python3 docs/db/verify_baseline_630.py "$@"; }
verify legacy "$out/clean-0123.jsonl" "$out/legacy.jsonl"
verify clean-parity "$out/clean-0124.jsonl" "$out/reconciled.jsonl"
verify reconciled "$out/clean-0124.jsonl" "$out/reconciled.jsonl" --manifest-out "$out/historical-manifest.json"
expect_refusal() {
    if verify legacy "$out/clean-0123.jsonl" "$out/$1.jsonl" >"$out/$1.refusal" 2>&1; then
        echo "Unexpected baseline acceptance: $1" >&2; exit 1
    fi
    grep -F "$2" "$out/$1.refusal"
}
expect_refusal bad-history 'Supabase history is not exactly'
expect_refusal bad-ddl 'catalog mismatch:'
expect_refusal bad-data 'data preconditions failed:'

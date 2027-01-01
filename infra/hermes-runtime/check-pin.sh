#!/bin/sh
# Invoked via /bin/sh by systemd; do not enable xtrace or print credentials.
set -eu

fail() { printf '%s\n' "Aethos Hermes preflight: $1" >&2; exit 1; }
profile=/var/lib/aethos-hermes-runtime/profile
src=/usr/local/lib/hermes-agent
pin=d8778557d325ba4ad5c7da02ec9717c7e7b72e66

[ "${HERMES_HOME:-}" = "$profile" ] || fail 'unexpected HERMES_HOME'
[ "${HOME:-}" = /var/lib/aethos-hermes-runtime/home ] || fail 'unexpected HOME'
/usr/bin/findmnt -n --mountpoint "$profile" --types tmpfs >/dev/null || fail 'profile must be a tmpfs mount'
[ -w "$profile" ] && [ -r "$profile/config.yaml" ] && [ ! -w "$profile/config.yaml" ] &&
    [ -d "$profile/skills" ] && [ ! -w "$profile/skills" ] && [ ! -w "$HOME" ] &&
    [ ! -x /root/.hermes ] || fail 'unexpected filesystem access under service UID'
for path in config.yaml skills "$src"; do
    case "$path" in /*) target=$path ;; *) target=$profile/$path ;; esac
    /usr/bin/findmnt -n --mountpoint "$target" -O ro >/dev/null || fail 'required read-only bind not mounted'
done

[ "$(/usr/bin/git --no-optional-locks -c safe.directory="$src" -C "$src" rev-parse HEAD)" = "$pin" ] ||
    fail 'unexpected Hermes commit'
status=$(/usr/bin/git --no-optional-locks -c safe.directory="$src" -C "$src" status --porcelain --untracked-files=all) ||
    fail 'cannot verify pinned checkout'
[ -z "$status" ] || fail 'pinned checkout is not clean'
/usr/bin/sha256sum --check --status /etc/aethos-hermes-runtime/pilot/runtime.sha256 || fail 'pinned artifact digest mismatch'

[ -n "${API_SERVER_KEY:-}" ] && [ "${API_SERVER_ENABLED:-}" = true ] && [ "${API_SERVER_HOST:-}" = 172.16.0.1 ] &&
    [ "${API_SERVER_PORT:-}" = 8643 ] && [ "${#API_SERVER_KEY}" -ge 32 ] || fail 'API listener contract not satisfied'
[ -n "${AETHOS_HERMES_MODEL:-}" ] && [ -n "${AETHOS_HERMES_MODEL_KEY:-}" ] &&
    [ -n "${AETHOS_INTERNAL_API_URL:-}" ] && [ -n "${AETHOS_HERMES_TOOL_TOKEN:-}" ] ||
    fail 'missing required pilot credentials/settings'
case "${AETHOS_HERMES_MODEL_BASE_URL:-}" in https://?*) ;; *) fail 'approved upstream HTTPS route required' ;; esac
case "${AETHOS_HERMES_MODEL}" in *:free|*'/free') fail 'free model prohibited' ;; esac

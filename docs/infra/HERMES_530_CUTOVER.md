# #530 combined release: operator review, not authorization

No Telegram, team gateway, transient loopback QA, database migrations, or legacy listener changes. Do not merge or dispatch the ordinary tag-based Hostinger workflow for this rollout. Part A keeps 8643 denied; Part B starts the dedicated listener and grants exactly one endpoint. These require separate recorded owner approvals. Stop on drift, never continue as a batch script.

## Read-only Manager checkpoint — HOLD until reconciled

Have an already-authorized operator use documented hPanel Docker Manager views
or [documented Manager GETs](https://github.com/hostinger/api-php-sdk/blob/main/docs/Api/VPSDockerManagerApi.md).
Verify the exact VPS, existing Manager project and container identities against
an independent scoped host inventory before any separately authorized,
secret-bearing project contents read. Share only sanitized identity/source
statuses. Treat absent, redacted or incomplete source readback as unavailable.
The [SSH preflight](HOSTINGER_DEPLOYMENT.md#manual-ssh-preflight-existing-aethos-ps-project)
is status-only: it cannot establish Manager ownership, recover inputs, apply or
roll back. Do not dispatch the ordinary or credential-consuming workflow, send
a raw deployment POST, publish private source, use a laptop `.env`, or recreate
a missing workdir or a parallel project.

Before Part A, privately recover and seal the authoritative ordered Compose
and env inputs, profiles, project directory, storage and network identities for
both directions. If unavailable, stop and escalate via approved owner backup
or Hostinger support. Rehearse digest-pinned apply, rollback and a follow-on
Manager Update without migrations on a disposable nonproduction project with
the same Manager version and mode. Prove preservation of the same project,
inputs, resources and running digests. A matching GET is not that proof.
Require separate recorded owner authorization before Part A, and again before
Part B. Do not improvise a rollback if its authoritative inputs are missing.

## Release and rollback checkpoint (before any change)

Download the exact-head artifact, then `sha256sum -c SHA256SUMS` beside it. Confirm `revision.txt` matches the approved SHA and CI, and `docker compose --env-file /dev/null --profile worker -f compose.registry.pinned.yml config --images` shows only three approved `tag@sha256` references. Verify each GHCR digest and linux/amd64 image, its OCI revision, and the mapping to the local image ID after approved pull. The published artifact is derived from `docker-compose.hostinger.registry.yml`, not a raw Hostinger URL; do not feed it to a manager path that drops env interpolation. Never dump production Compose config or an env file. Verify with allowlisted readbacks only.

Baseline: `ba5feadf7a81480a95d9ca670c1896be8606f031` (Hostinger run `38101376581`). Live labels refer to the source manifest; the referenced file matched the baseline source bytes when checked. The existing project is `aethos-ps`; resolve and preserve its actual workdir, ordered Compose files, env source, profiles, volumes, network metadata and Hostinger ownership. Do not assume a Hostinger-generated workdir under `/tmp` will survive. Securely capture an exact recoverable copy and image digest override before proceeding. The baseline API, frontend, timesheet GHCR manifest digests respectively are:

```
sha256:d7961be54edbed9e030eaec73672a7784665cd24af90ff977e631c2046fb3411
sha256:67f2493ffbaf19935d9d3811311cd529162cd5db39acaaa90b51216345f24cbf
sha256:c814a9333a44322461b7fdd6f590e73acff94b06e112d5b6fe81aa5d6a2f304a
```

**Stop** if the owner/operator cannot prove the local Compose apply and rollback preserve Hostinger management, project identity, networks, env and endpoints. The prior successful Actions run is not an exact rollback command. Review a restart/recreation plan and fallback/tenant behavior (ready does not cover Hermes). Record signed-off hashes of controller, both candidate unit files, and dedicated profile edit; verify the old installed files against approved bundle `59349437a7e00c65a2a9c4d9244245057eb02adcfc44d9d5331d1958e54b9357`. Use root-controlled backups/staging; no secret values in logs or tickets.

## A. Closed-to-closed host migration and app rollout (interactive only)

1. Confirm `aethos-nous-hermes.service` and `aethos-hermes-runtime.service` are inactive/disabled, MainPID=0, no pending jobs, no 8643 socket or Docker/Traefik publication/redirect. Read `systemctl show -p ActiveState -p UnitFileState -p MainPID -p DropInPaths` for both, `ss -Hlnpt 'sport = :8643'`, `nft list table inet aethos_530_guard`, and scoped IPv4/IPv6 filter/NAT/OUTPUT evidence. Old guard `aethos-530-guard.service` must be enabled and active; exact dual-family port deny and `/etc/systemd/system/aethos-hermes-runtime.service.d/90-aethos-530-hold.conf` must be effective. New approval file must not exist. Freeze other deploy/firewall writers throughout. Review Docker and Traefik, UFW (unit state alone is not CLI status), nftables/netfilter-persistent, the legacy service, and both nft/legacy xtables backends before and after handoff.
2. From the reviewed checkout, install only the new controller (`install -o root -g root -m 0644 backend/scripts/hermes_listener_guard.py /opt/aethos-hermes-runtime/hermes_listener_guard.py`) and new guard unit (`install -o root -g root -m 0644 integrations/hermes/host/systemd/aethos-hermes-port-guard.service /etc/systemd/system/aethos-hermes-port-guard.service`). **Do not install the runtime drop-in yet**: its later `ExecStartPre=` reset overrides the existing hold. Verify new/effective units with `systemd-analyze verify`, `systemctl daemon-reload`, `systemctl enable --now aethos-hermes-port-guard.service`. Read both old/new inet tables and `nft list table bridge aethos_hermes_530`. The new inet table must have unconditional dual-family TCP 8643 drop with no allow; the bridge chain must be empty. Check `iptables-nft -S INPUT` for no `aethos-hermes-530` permit, verify same socket/hold state and unchanged unrelated rules. If any check fails, leave old deny and hold intact, stop and escalate.
3. With both closed policies confirmed and both listeners down, `systemctl disable --now aethos-530-guard.service`, then verify both tables still exist and new owner active/enabled. Only then `nft delete table inet aethos_530_guard`; verify new tables and prior negative checks again. The old hold stays effective; keep old files for rollback. Do not flush/reload a shared firewall. Review boot order and test no-listener closed persistence in an approved window; runtime stays disabled. If needed reverse ownership while the new deny remains: `systemctl enable --now aethos-530-guard.service`, read both denies and restore/read the old hold before stopping/disabling the new unit. Stopping either unit is not proof its table is removed. Remove only the two new owned nft tables, and only after old deny/hold are verified; preserve all shared rules and never revive legacy Hermes.
4. Independently reserve and verify the CIDR against host/Docker/VPC/VPN, then provision the empty dedicated network only in approved scope:
   ```sh
   docker network create --driver bridge --internal --ipv6=false \
     --subnet 172.31.254.0/29 --ip-range 172.31.254.4/30 --gateway 172.31.254.1 \
     --opt com.docker.network.bridge.name=br-aethos-nous aethos-ps-hermes-api
   ```
   Verify `docker network inspect aethos-ps-hermes-api` and `ip -4 addr show dev br-aethos-nous`: correct non-isolated host gateway, no other member, IPv4-only. Keep both Aethos listeners down and no approval/permit. Never lend `.2` to a probe.
5. Review outgoing env in private: remove every old `ATLAS_HERMES_API_BASE_URL` assignment, use only `worker` profile, empty migration input, intentional runtime/fallback/tenant settings, preserve remaining config and approved credential scope. Record tested invocation for the actual Hostinger ownership mode. If local Compose with existing project and authorized manager coordination is approved, operator command shape (paths resolved above):
   ```sh
   docker compose --project-name aethos-ps --project-directory "$WORKDIR" \
     --env-file "$CUTOVER_ENV" --profile worker -f "$PINNED_MANIFEST" config --quiet
   # Only after dry-run, approved digest pulls, and explicit deployment checkpoint:
   docker compose --project-name aethos-ps --project-directory "$WORKDIR" \
     --env-file "$CUTOVER_ENV" --profile worker -f "$PINNED_MANIFEST" \
     up -d --no-build --pull never api worker frontend timesheet
   ```
   Use a sanitized parent environment (no `COMPOSE_*` override; a config exit code alone is not approval). No `down`, `--remove-orphans`, migration service or unrelated workflow. Verify public and loopback `/health/ready` equal the candidate, correct running digest/image IDs, effective new URL and API-only membership; no pending jobs, listener, permits or alternate ingress. Require redacted exact-production-build checks of broker permissions (#529): both full-health surfaces deny fully granted manager and admin missing `operational_health.read`, allow authorized admin; tenant checks and journal preparation preserve Inbox-only behavior. Use only approved synthetic/read-only scope.

## B. Separate live endpoint admission (interactive only)

1. Before replacing the hold, review the installed wrapper, `/var/lib/aethos-hermes-runtime/profile/config.yaml` and unit precedence. **Installed `listen_address()` prefers YAML to env:** the old `platforms.api_server.extra.host` is `172.16.0.1`. Using `sudoedit /var/lib/aethos-hermes-runtime/profile/config.yaml` in a separately approved edit, change only `platforms.api_server.extra.host` to `172.31.254.1`, retain `port: 8643`, ownership/mode and all other settings. Back up privately; no full YAML dump. Independently read back only the effective bind from the installed resolver under the service environment (no socket), and verify BPF socket-bind restrictions, installed no-socket bearer behavior and effective non-placeholder key equality without disclosure. Separate dedicated OAuth/model inference, broker token/context and effective ERP allowlist checks; verify the installed MCP bridge is the reviewed broker-compatible revision. Do not assume the compose release updated the host profile.
2. Require Prahari live firewall/bind/auth signoff, Vishwa final review, and Venk authorization for the exact release and actual endpoint. Check nft/iptables/Docker/Traefik, no forwarding/NAT or other ingress, same verified veth and reciprocal namespace/route, and exact registry digest to local API image ID. Verify the candidate runtime unit locally; with runtime inactive/disabled and deny read back, replace the old hold with the reviewed `90-host-guard.conf` in `/etc/systemd/system/aethos-hermes-runtime.service.d/`, then `systemctl daemon-reload`. Keep approval absent until unit/readback confirms the new fail-closed precheck, exact bind, and no old `BindsTo` dependency. Keep runtime disabled. Do not test a live start as a shortcut.
3. Install `/etc/aethos-hermes-runtime/host-guard.approved` only after independent verification. It must be a `root:root` `0600` regular file in the root-controlled directory with exactly six newline-terminated ASCII lines, no whitespace or comments: lowercase controller SHA-256, deployed 40-hex release SHA, immutable local image ID (`sha256:` plus 64 hex), full 64-hex container ID, full 64-hex network ID, and full 64-hex endpoint ID. Record the reviewed registry reference/digest and unit/drop-in hashes separately. Do not derive approval from whatever happens to be attached. `systemctl start aethos-hermes-runtime.service` only after authorization; verify exact `.1:8643` and systemd MainPID, both kernel policies, one exact compatibility permit, exact API identity, and approved negative path checks. Test missing/wrong bearer and authenticated no-fallback inference from the actual admitted API, then a separately authorized read-only ERP app turn; require real provider/tool ledger evidence rather than ready/router/fallback. No approval reuse after recreation. Stop/close before planned Docker/host maintenance, verify boot-time deny, and require fresh endpoint approval before reopening.

## Abort / exact rollback

For the existing project, rollback must use the rehearsed same-Manager path
from the read-only checkpoint. Do not substitute a Basic-only configuration,
an unmanaged Compose project, or a prior workflow run for exact restoration.

Stop/disable only the dedicated runtime, confirm no listener/jobs, revoke `host-guard.approved`, run `/usr/bin/python3 -I -B /opt/aethos-hermes-runtime/hermes_listener_guard.py close`, verify closed tables and no tagged permit. If close fails, keep it stopped and escalate; don't delete denies. Restore the approved hold as needed, coordinating old guard ownership as above. Restore exact saved app manifest(s), approved env, project/workdir/profiles and old digest overrides via the documented operator path, no builds and no migrations (using the same Compose command shape with saved rollback inputs and the four app services). Verify public/direct readiness at the baseline SHA, the three image identities, normal routes, old URL and safe app behavior; do not restore the legacy listener. This returns to the previous app state, not to proven working Hermes. Reconcile Hostinger management after either apply. Remove an unused dedicated bridge only in separate scope. Do not call a sanitized render a live rollback rehearsal.

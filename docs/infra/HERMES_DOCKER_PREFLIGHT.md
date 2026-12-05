# Hostinger: dedicated Hermes Docker preflight (#530)

This is an offline validation and design reference, not a staging or recovery
runbook. The former PR #593 host staging, activation, live probe and Basic-only
recovery instructions are retired for #530. Do not apply either Compose file or
run a live probe from this page.

## Production changes — use the guarded #530 sequence

- [Part A: closed host migration and app rollout](HERMES_530_CUTOVER.md#a-closed-to-closed-host-migration-and-app-rollout-interactive-only):
  keep the effective hard-false startup hold intact throughout Part A. Both
  Aethos listeners stay stopped and disabled, and TCP 8643 remains denied in
  both IP families. Do not install or load the runtime drop-in in Part A; its
  `ExecStartPre=` reset overrides the hard hold. Disabled alone is not a hold.
- [Part B: separate listener admission](HERMES_530_CUTOVER.md#b-separate-live-endpoint-admission-interactive-only):
  replace the hold with the reviewed runtime drop-in only in separately approved Part B,
  after independent verification of the admission gates. Part A approval is
  not Part B approval.
- [Abort and exact rollback](HERMES_530_CUTOVER.md#abort--exact-rollback):
  require rehearsed, no-migration, exact same-Manager rollback of the existing
  project using the saved ordered Compose/env inputs, profiles, workdir,
  resource identities and pinned baseline digests. If this cannot be proven,
  stop before rollout. Switching to Basic is not rollback.

## Identity contract for Sthira and Prahari

| Item | Required value |
| --- | --- |
| External Docker network | `aethos-ps-hermes-api`: user-defined Linux bridge, internal, IPv4 only |
| Linux bridge interface | `br-aethos-nous` |
| Subnet / dynamic allocation pool | `172.31.254.0/29` / `172.31.254.4/30` (excludes the API address) |
| Host gateway and listener | `172.31.254.1:8643`; bind only there, not to `docker0`, a wildcard, or the public interface |
| API static address | `172.31.254.2/32` (permit exactly this source, not the subnet) |
| API URL | `http://host.docker.internal:8643`, with an explicit `/etc/hosts` mapping to `172.31.254.1` and a proxy bypass |

`host-gateway` would resolve to the engine-wide gateway, not this dedicated link. The mapping sends traffic over the API's connected route. The normal application bridge stays in place for nginx, DB egress, and the loopback-only `127.0.0.1:8011` API binding. The dedicated bridge must use ordinary internal bridge mode, **not** `gateway_mode_ipv4=isolated` (which removes the host-facing bridge address). The network is external so it can be checked and used for preflight before an application container is attached; Compose does not create, reconcile, or remove it. Missing or incompatible external IPAM must block deployment; never substitute the shared bridge.

Before an approved host change, Sthira must verify the addresses do not overlap with Docker, host, VPC, or VPN ranges, reserve the name and IPAM above, and confirm the bridge settings, lack of other members, exact host bind and effective firewall rule order. The persistent host guard must allow TCP `8643` only on the verified veth of the approved `aethos-ps` Compose `api` service, from `172.31.254.2` to `172.31.254.1`, then deny other IPv4 and all IPv6 access to that port before any broad legacy allows. Do not use dynamic IPs, the shared subnet, or a second permit for a probe. There is no Docker or Traefik publication of `8643`. Docker/root access is privileged and must be restricted.

Only `api` receives the Hermes bearer, broker token, and context signing secret. The bearer must match the dedicated listener's `API_SERVER_KEY`/`HERMES_API_SERVER_KEY`; the broker token is separately shared with the dedicated host profile; the signing secret stays API-side. Verify all three are set without rendering or dumping an environment. The Procrastinate worker does **not** require Hermes: the runtime builder is called by the HTTP chat endpoint, while the worker's registered tasks use their own paths (including the in-process `CopilotAgent` for finance-ops). Worker provider credentials are unchanged. Neither worker nor `migrate` gets the dedicated network, hostname mapping, or Hermes secrets. Host-to-ERP tool access remains on the existing broker path; it is not proven by the inference probe.

## Offline validation (no running containers touched)

From the repo root with Docker Compose and Python installed:

```bash
for file in docker-compose.hostinger.yml docker-compose.hostinger.registry.yml; do
  env -i PATH="$PATH" HOME="$HOME" docker compose --env-file /dev/null \
    --profile worker --profile migrate -f "$file" config --quiet || exit 1
done
(cd backend && uv run --offline --group dev pytest --no-cov -q \
  tests/unit/test_hostinger_deployment_contract.py \
  tests/unit/test_hermes_preflight.py tests/unit/test_hermes_client.py \
  tests/unit/test_hermes_listener_guard.py)
```

Do not run unfiltered `docker compose config` with live env files. Contract tests check both variants; the probe tests use an ephemeral loopback HTTP fixture and fake credentials, including rejected auth, upstream errors, redirect refusal, and bad output. This is not a Docker data-path, listener, login, provider, or ERP acceptance result.

### Host guard and startup interlock design (PR #593; not installation steps)

The boot unit installs a closed `inet aethos_hermes_530` INPUT table (priority `-10`, before the conventional filter chain) and an empty `bridge aethos_hermes_530` INPUT chain. Both tables are replaced in one nft transaction. In the closed state all TCP `8643` is dropped in both IP families. An `ACCEPT` in the legacy filter chain cannot undo this table's `DROP`. Conversely, a scoped `ACCEPT` here cannot override the legacy IPv4 drop: the helper inserts a single tagged exact permit at the head of iptables-nft INPUT while the nft policy is still closed. No unrelated rule is modified.

The drop-in requires closed-table readback and fresh Docker/IPAM/host/legacy/port evidence before `ExecStart`. The exact approved container must be the sole dedicated-network member, running and not paused/restarting, with the approved release tag and immutable local image ID. Docker network and container snapshots must agree on network/endpoint IDs, address and MAC. The controller checks the PID's network namespace against Docker's sandbox, the connected route/source, and reciprocal veth indices between that namespace and the sole Linux bridge port. `ExecStartPost` verifies the exact socket and systemd main PID, and rechecks identity before and after opening. The bridge-family INPUT rules require the physical veth's ifindex, name and source MAC for listener traffic; the inet-family rules additionally require bridge ifindex/name, source `.2`, and both original and current destination `.1:8643`. There is no established-session exception. Removing the veth fences packets immediately, without waiting for a Docker event or poll. A replacement on the same bridge and IP does not inherit the permit. `ExecStopPost` restores the deny and removes only the exact tagged compatibility permit. Stopping/restarting the guard or Docker stops the listener through `BindsTo`; the guard unit does not start the listener. Before any planned API recreation or endpoint change, stop the listener, revoke the approval and verify closed readback; after an unexpected identity change, do the same before investigating. No automatic readmission. Do not reuse interface indices administratively, graft the approved veth into a different namespace, attach alternate members, or allow external firewall modifications while open. The guard does not defend against privileged host/Docker operators or replace listener authentication.

From the repository root, on a Linux test host with `CAP_SYS_ADMIN` and `CAP_NET_ADMIN`, run `python3 -I -B integrations/hermes/host/test_guard_netns.py`. The suite creates disposable network namespaces and runs the actual nft/iptables code against synthetic legacy rules. No server is started: a reset on the permitted path proves it reached local socket lookup; a timeout on denied paths proves it did not. The same-bridge replacement keeps the address, MAC and veth name but gets a new ifindex and remains denied. This does not prove the live Docker path, systemd boot, BPF enforcement, Hermes authentication, or app behavior.

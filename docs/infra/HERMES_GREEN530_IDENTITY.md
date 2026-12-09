# #530: green Hermes identity and private broker contract

This is a **review-only source contract**, not an installation or admission runbook. It does not authorize any production change. The blue `aethos-ps` project, #597/#599, existing listener hold, and shared ingress are not changed by this work.

## Green API → dedicated Hermes listener

The reviewed green-only installation must explicitly select `--green530` on **both** guard `prepare` and `activate`. No flag means the original blue identity predicate and approval format, not autodiscovery. The two modes control the **same** listener/rules; they are not concurrent admission modes. `close` remains color-independent. During any proposed green installation, keep the blue approval absent; do not generate an approval using either a blue file or the old guard hash. The shipped #597 units are not changed here; prove effective matching invocations in the independently reviewed closed installation.

Green reads only `/etc/aethos-hermes-runtime/host-guard-green530.approved`. It must be root-owned mode `0600` in the already required root-controlled directory. Its exact LF-terminated records, in order, are the SHA-256 of the exact reviewed controller bytes, the literal `aethos-ps-green530`, the registry `sha256:` digest, the 40-hex release revision, the local `sha256:` image ID, the full container ID, the network ID, and the endpoint ID. All hex is lowercase. Docker/root are trusted; the operator must independently attest registry/platform provenance. The guard requires exactly one running container with the real green project and `api` service labels, checks the approved container's non-one-off label and exact `repository:release@digest` plus local image ID, and never uses network aliases as project evidence.

The dedicated bridge/IPAM and sole member, reserved IP/MAC, PID/netns, direct route and reciprocal veth checks are unchanged. The activation path checks again across the nft transaction and closes on discrepancy. An endpoint replacement does not inherit admission: the old packet rules match the old bridge/physical veth identity, not just the IP, and the stale approval will not re-attest a new endpoint. This is **not** a Docker event monitor. Before planned recreation, close/revoke and read back deny; for unexpected drift, fence immediately and re-attest under fresh approval. Rehearse packet-level recreation and failure cleanup before any live admission.

## Dedicated Hermes MCP → green broker

The green profile must launch its reviewed `aethos_mcp_server.py` with argument `--green530`; its private configuration is:

| Input | Required value |
| --- | --- |
| `AETHOS_GREEN530_BROKER_URL` | `https://127.0.0.1:18011` exactly |
| `AETHOS_GREEN530_BROKER_CERT_SHA256` | Independently provisioned SHA-256 of the reviewed server leaf's DER bytes (64 lowercase hex) |
| `/etc/aethos-hermes-runtime/green530-broker.pem` | One self-signed non-CA server leaf, IP SAN `127.0.0.1`, no private key; installed under root control and readable by the dedicated MCP |
| `AETHOS_INTERNAL_API_URL` | Unset (even an empty inherited override is rejected) |
| `AETHOS_HERMES_TOOL_TOKEN` | Existing broker credential contract, provisioned fresh for the green API and dedicated MCP only |

The default alias is retained for legacy clients only. Supplying green settings without the green switch is an error, as is selecting green without the exact URL and matching pin. Green never uses environment proxies, never follows redirects, and accepts only server TLS authenticated by the reviewed leaf, before sending the bearer or context. This is server authentication, not a replacement for broker bearer, short-lived tenant/user context, tool allowlist, #529 permissions, or journal Inbox/HITL policy. Certificate material and profiles are not installed by this PR.

**Blocking architecture decision:** the offline Manager candidate exposes plain HTTP on `18011`; it is **not** compatible with this contract. No plaintext fallback or verification bypass. Vastu and Prahari must approve and rehearse how the pinned green API itself terminates private TLS while both web services remain functional and cannot reach the broker via public ingress. The certificate private key must belong only to that green API, not Traefik, blue, a forwarding process, the MCP, or web. Prove effective loopback publication and pinned API/container identity on the *same* path; TLS alone does not establish Docker/release provenance. Both #597 nginx images forward generic `/api/` traffic; no public broker deny is asserted here. Prove or correct the effective boundary on both hostname paths before public routing.

## Remaining release gates

1. Independent security and architecture review of this contract and TLS topology; sealed three-service images/inputs; separately authorized disposable same-Manager creation and real follow-on update, no second worker, compatibility and rollback receipts.
2. Both-host/family ingress and failback rehearsal, including stale-provider recovery or explicitly accepted outage envelope; callback and other port containment on IPv4/IPv6, nginx upstream refresh after recreation, broker public-ingress negatives and redacted credential scope/readback.
3. Separate #597 closed-rollout and admission approvals. Keep hold, absent approvals/permits, and overlapping persisted IPv4/IPv6 denies; prove strict loader raw/effective inputs and address-specific first-bind containment at `172.31.254.1:8643` **before** starting. Then attest exact listener PID/socket and green endpoint, and separately authorize fresh approval and one exact permit. No probe or replacement inherits that permit.
4. Correlate signed-in synthetic ERP/SSE with Basic fallback off, green-origin context and same-green broker/model/tool execution; prove missing/wrong bearer and non-API negatives, tenant and #529 permissions, and Inbox-only journal behavior. Obtain separate traffic-handoff approval before public acceptance.

Synthetic contract tests live in `backend/tests/unit/test_hermes_listener_guard.py` and `backend/tests/unit/test_green530_mcp_callback.py`. The latter performs an OpenSSL handshake entirely in memory and uses a recording HTTP transport; neither suite starts a listener or requires production credentials.

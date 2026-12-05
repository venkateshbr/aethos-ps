# Hostinger Production Deployment

> **Issue #530: HOLD — this page is not deployment or rollback authorization.**
> Start with the [guarded #530 cutover runbook](HERMES_530_CUTOVER.md). Do not
> dispatch a production workflow, send a deployment POST, run unmanaged
> Compose, or change the listener or firewall to work around missing evidence.

This page describes the Hostinger Docker/Traefik topology and read-only checks.
Traefik runs in host network mode with the Docker provider enabled and
`exposedByDefault=false`.

## Target URLs

- Main app: `https://aethos.ishirock.tech`
- Timesheet portal: `https://timesheet.aethos.ishirock.tech`

Both DNS A records must point to the Hostinger VPS public IP.

## Runtime Shape

The API is private. Traefik only routes to the nginx web containers:

```text
Traefik
  -> frontend:80  -> /api/* -> api:8080
  -> timesheet:80 -> /api/* -> api:8080

worker -> Supabase Postgres queue, when `DATABASE_URL` is configured
```

No public route is created directly to the API container.

## Traefik Labels

The Hostinger compose file uses the same label pattern as the existing VPS
apps.

Main app:

```yaml
labels:
  - traefik.enable=true
  - traefik.http.routers.aethos.rule=Host(`aethos.ishirock.tech`)
  - traefik.http.routers.aethos.entrypoints=websecure
  - traefik.http.routers.aethos.tls.certresolver=letsencrypt
  - traefik.http.services.aethos.loadbalancer.server.port=80
```

Timesheet portal:

```yaml
labels:
  - traefik.enable=true
  - traefik.http.routers.aethos-timesheet.rule=Host(`timesheet.aethos.ishirock.tech`)
  - traefik.http.routers.aethos-timesheet.entrypoints=websecure
  - traefik.http.routers.aethos-timesheet.tls.certresolver=letsencrypt
  - traefik.http.services.aethos-timesheet.loadbalancer.server.port=80
```

## Files

- `docker-compose.hostinger.yml`
- `scripts/deploy/hostinger-deploy.sh`
- `.github/workflows/deploy-hostinger.yml`
- `docs/infra/LANGFUSE_OBSERVABILITY.md`
- `docs/infra/PRODUCTION_DATA_RESET.md`

## Background Worker

Preserve the existing project's verified `worker` profile selection. Use the
Supabase session pooler on port `5432`, not the transaction pooler on `6543`,
because Procrastinate uses LISTEN/NOTIFY.

### Queue session budget

Supabase currently allows 15 session-pool connections. Every Uvicorn process
owns its own Procrastinate pool, and the background worker holds one additional
LISTEN/NOTIFY connection outside its pool. Hostinger therefore uses these
separate defaults:

| Process | Pool setting | Maximum sessions |
| --- | --- | ---: |
| API, two Uvicorn workers | `1` minimum / `1` maximum per process | 2 |
| Procrastinate worker | `1` minimum / `2` maximum | 2 |
| Worker LISTEN/NOTIFY | Outside the worker pool | 1 |
| **Normal maximum** | | **5** |

Two overlapping deployment generations use at most 10 application sessions.
That leaves five sessions for worker health probes, operator diagnostics, and
provider overhead. Do not raise a pool maximum without recalculating both the
normal and overlapping-deploy budgets against the provider limit.

The Compose defaults can be overridden independently without exposing the
database URL:

```text
QUEUE_API_DB_POOL_MIN_SIZE=1
QUEUE_API_DB_POOL_MAX_SIZE=1
QUEUE_API_DB_APPLICATION_NAME=aethos-ps-api
QUEUE_WORKER_DB_POOL_MIN_SIZE=1
QUEUE_WORKER_DB_POOL_MAX_SIZE=2
QUEUE_WORKER_DB_APPLICATION_NAME=aethos-ps-worker
```

`QUEUE_REQUIRED=true` is enforced by the Hostinger manifest. The API aborts
startup if its required queue connector cannot open, and Docker only marks the
API healthy when `/health/ready` returns JSON with `status=ready`. The worker
subscribes to `default`, `extraction`, `cron`, `billing`, and `fx`; do not rename
these without updating the task decorators and deployment-contract tests.

Do not use the direct Supabase host form:

```text
postgresql://postgres:<password>@db.<project-ref>.supabase.co:5432/postgres
```

For this project that host resolves to IPv6 only. The Hostinger VPS can resolve
it, but Docker bridge containers cannot reach it without enabling IPv6 for
Docker. Use the Supabase pooler form instead:

```text
postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres
```

### Diagnose session-pool exhaustion

Symptoms include `EMAXCONNSESSION`, a 30-second queue connector startup delay,
or `/health/ready` reporting the queue as unavailable.

1. Check readiness without printing environment values:

   ```bash
   curl -fsS https://aethos.ishirock.tech/health/ready \
     | python -c "import json,sys; data=json.load(sys.stdin); print(json.dumps(data, indent=2)); raise SystemExit(0 if data.get('status') == 'ready' else 1)"
   ```

2. Review container state and scrubbed queue errors through the approved
   read-only operator path. Do not point Compose at a guessed workdir.
3. An authorized database operator can group sessions by diagnostic application
   name without printing a connection string:

   ```sql
   select application_name, state, count(*) as sessions
   from pg_stat_activity
   where application_name like 'aethos-ps-%'
   group by application_name, state
   order by application_name, state;
   ```

If the application total exceeds five in a steady deployment, confirm only one
worker container and two API workers are running, inspect overridden pool-size
variables without exposing secrets. Any #530 rollback is subject to the
[guarded #530 cutover runbook](HERMES_530_CUTOVER.md).

## Optional Hermes-Powered Nous Runtime

The legacy shared-bridge installer, profile start/restart and fallback changes
are not production entry points for #530. Keep the dedicated listener stopped
and denied until the separate admission checkpoint in the
[guarded #530 cutover runbook](HERMES_530_CUTOVER.md). App readiness is not
proof of Hermes inference or authorized ERP tool use.

## Manual SSH Preflight (existing `aethos-ps` project)

On the approved VPS, use the reviewed checkout, its sibling Python helper,
and trusted shell, PATH, Docker client and local daemon. Connect through an
already-authorized SSH path with host-key verification. Docker socket access
is privileged; it is not deployment authorization.

```bash
scripts/deploy/hostinger-deploy.sh --existing-preflight aethos-ps
```

The script and its sibling Python helper check the four expected services and
consistently labelled source paths. They do not read env or manifest contents,
infer Manager ownership, start services, apply, or roll back. A normal
preflight always returns HOLD (exit 1); unsupported usage returns 2.
The former source-sync/rebuild entry point is
retired. Do not recreate a missing manager workdir or rely on historical labels
for future Manager Update.

For apply and rollback see the [guarded cutover runbook](HERMES_530_CUTOVER.md).
Recover the exact ordered source/env inputs, reconcile the same manager record,
and rehearse digest-pinned apply, rollback and a follow-on Update in a disposable
nonproduction manager project. Do not substitute a laptop `.env`, a different
path or project, or a tag-based deploy for unavailable recovery inputs.

## GitHub Action Deploy — not an entry point for #530

Do not dispatch `.github/workflows/deploy-hostinger.yml` for #530, rerun an old
release as rollback, or dispatch a credential-consuming diagnostic to test
access. A historical green run, a checkout SHA, or a named GitHub environment
does not prove independent approval, exact running digests, or preservation of
Manager inputs. Use the [guarded #530 cutover runbook](HERMES_530_CUTOVER.md).
The artifact-only candidate is evidence for review, not an apply or rollback
mechanism.

## Historical registry deploy — non-operational

The former clone-and-pull recipe used `docker-compose.hostinger.registry.yml`.
It is not a fallback. Do not make the repository temporarily public, publish a
manifest or private package to bypass auth, embed credentials in a URL, assemble
a production payload from a laptop `.env`, or recreate services by tag. The
historical raw-file URL mode dropped env interpolation. Clone success and an
HTTP 200 did not establish which inputs or image actually ran, and a readiness
failure does not prove which source mode was used.

Recover authoritative private inputs and verify the same Manager record,
immutable images, and subsequent Update behavior through the
[guarded #530 cutover runbook](HERMES_530_CUTOVER.md). If recovery is blocked,
escalate to the owner or Hostinger support; do not improvise a new project.

## Hostinger API diagnostics — authorized GET-only readback

No raw deployment POST, ad hoc credential probe, or secret-consuming workflow
is a diagnostic for #530. Follow the
[guarded #530 cutover runbook](HERMES_530_CUTOVER.md) for the read-only Manager
checkpoint. The already-authorized operator compares documented Manager
identity against independent host inventory before seeking separately
authorized source contents. Report only sanitized statuses, never credentials,
raw project contents, environment data, or unfiltered logs. Even a matching
GET does not prove apply, rollback, or the next Manager Update.

## Production Integration References

These URLs are references, not instructions to change production integrations.

Stripe webhook:

```text
https://aethos.ishirock.tech/api/v1/webhooks/stripe
```

Stripe Connect redirect:

```text
https://aethos.ishirock.tech/settings/billing/connect/return
```

Supabase auth/site URLs should allow:

```text
https://aethos.ishirock.tech
https://timesheet.aethos.ishirock.tech
```

## Smoke Checks

These public GETs report app health only:

```bash
curl -fsS https://aethos.ishirock.tech/health
curl -fsS https://aethos.ishirock.tech/health/ready \
  | python -c "import json,sys; data=json.load(sys.stdin); raise SystemExit(0 if data.get('status') == 'ready' else 1)"
curl -fsS https://aethos.ishirock.tech/api/v1/ping
curl -fsS https://timesheet.aethos.ishirock.tech/health.txt
```

For #530, verify the serving build and running image digests independently.
The signed-in, read-only synthetic ERP check comes after separate listener
admission in the [guarded #530 cutover runbook](HERMES_530_CUTOVER.md).
Production resets and migrations are outside this change.

# Hostinger read-only preflight — #530

This is an inspection, **not deployment or cutover authorization**. It is separate from `deploy-hostinger.yml`, whose Docker deployment uses POST. Do not use that workflow, manager Update, or a service/firewall change to collect this evidence.

## Authorize one reviewed run

1. Prahari independently reviews the exact code to run, including the pinned checkout, credential boundary, Hostinger endpoints and in-memory handling of the potentially secret-bearing project contents. Vishwa handles merge. The owner must verify the resulting **exact `main` commit** has the reviewed workflow and script before enabling it. Do not enable until Prahari has approved that revision. Also verify the `production` environment still requires review and limits deployment branches; never use an administrator bypass, self-approval or debug logging. `HOSTINGER_API_KEY` is the existing repository Actions secret, not a new or read-only-scoped token; the GET-only restriction here is imposed by this code, not by its credential.
2. If available, an approved VPS operator takes a fresh read-only projection of **running** containers scoped to Compose project `aethos-ps` on the pinned VM. Use `docker ps` filtered by `label=com.docker.compose.project=aethos-ps` and `--no-trunc`; query only each running container's full ID, exact `.Config.Image` reference and `com.docker.compose.project.config_files` label. Do not use full inspect dumps. Require one identical absolute Compose path on every running container (no multi-file chain). Put the UTF-8 JSON object `{"path":"/example/compose.yml","running":{"<full-64-hex-id>":"<image-ref>"}}` in **only** the `production` environment secret `HOSTINGER_PREFLIGHT_INVENTORY`, through the approved secret-entry channel, not in the dispatch, Git, shell history, issue, or chat. Cancel if the inventory has drifted. If absent or malformed, the run can report manager-only agreement but will not request contents. This private projection does not include environment values, immutable image IDs or rollback inputs.
3. Set `HOSTINGER_PREFLIGHT_REVIEWED_SHA` to the approved full commit in the `production` environment only; do not set a repository/org fallback. Leave unset before approval. Manually dispatch **Hostinger read-only preflight** from `main` and approve the waiting `production` job only after verifying the exact SHA and intended scope. No dispatch inputs. Afterward, remove the temporary reviewed SHA and inventory; do not reuse them for reruns. These are operator steps; this PR changes no environment settings or secrets.
4. Post **only the fixed status receipt** to [#530](https://github.com/venkateshbr/aethos-ps/issues/530) and link it to Sthira task `t_a08cb641`. No raw responses, headers, credentials, container identifiers, paths, image refs or digests, environment, or artifacts. Do not enable debug or export the runner environment.

## Read the receipt

- `vm` checks the numeric ID. `project` requires exactly one exact project name. A provider error is `unavailable`, not `not_found`.
- `manager_running` checks both manager views against one another with a nonempty one-to-one running ID and image-reference comparison. `host_running_and_path` separately compares both views to the operator's running snapshot and compares the manager path to the common Compose config-file label. `match` is point-in-time and does not prove path existence, independently resolve image digests, or attest stopped/migration containers. ID matching requires unique prefixes of at least 12 hex characters and agreement over all characters available to both views.
- `source` is checked only after both identity comparisons succeed. `reference_match` means the exact baseline GitHub blob reference matched; it was **not fetched** and says nothing about the applied bytes. `compose_bytes_match` means exact inline bytes matched the committed baseline SHA-256. A missing, redacted, different, or otherwise unproven value is conservatively `unavailable` because the API has no completeness signal. No project environment is compared. Non-200, redirects, bad JSON and oversized bodies fail closed without echoing provider data.
- `rollback` is always `not_verifiable_by_get`; even a successful job does not establish future Update inputs, a durable recovery package, or a runnable same-manager no-migration rollback. Keep the Part A hold and use the [separate recovery gates](https://github.com/venkateshbr/aethos-ps/issues/530#issuecomment-7297011280). Do not deploy or start a service based on this job.

Exit 0 means the running inventory/path reconciled and **one** source form was positively matched; it does not mean the rollout or rollback is approved. `not_checked` means the preceding gate prevented a GET. The final receipt is one fixed-schema JSON line; earlier gate rejection produces no receipt.

## Offline verification

```sh
python3 -IB -m unittest discover -s scripts/deploy -p test_hostinger_preflight.py -v
```

The tests use synthetic fixtures and mocked HTTPS only. Do not feed live API payloads into the test suite.

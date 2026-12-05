"""Static contracts for the Hostinger production Compose topology."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

_REPO_ROOT = Path(__file__).resolve().parents[3]
_HOSTINGER_COMPOSE = _REPO_ROOT / "docker-compose.hostinger.yml"
_PRODUCTION_COMPOSE = _REPO_ROOT / "infra" / "docker-compose.prod.yml"
_BACKEND_DOCKERFILE = _REPO_ROOT / "backend" / "Dockerfile"
_HOSTINGER_DEPLOY_WORKFLOW = _REPO_ROOT / ".github" / "workflows" / "deploy-hostinger.yml"


@pytest.mark.parametrize(
    "doc,section,target",
    [
        ("infra/HOSTINGER_DEPLOYMENT.md", "Manual SSH Preflight", "HERMES_530_CUTOVER.md"),
        ("infra/HOSTINGER_DEPLOYMENT.md", "GitHub Action Deploy", "HERMES_530_CUTOVER.md"),
        ("infra/HOSTINGER_DEPLOYMENT.md", "Hostinger API diagnostics", "HERMES_530_CUTOVER.md"),
        ("infra/HOSTINGER_DEPLOYMENT.md", "Historical registry deploy", "HERMES_530_CUTOVER.md"),
        ("infra/HERMES_RUNTIME_OPERATIONS.md", "3. Enabling Hermes", "HERMES_530_CUTOVER.md"),
        ("team/RUNBOOK.md", "Deployment", "../infra/HERMES_530_CUTOVER.md"),
    ],
)
def test_old_deployment_entry_points_route_to_guarded_runbook(
    doc: str, section: str, target: str
) -> None:
    path = _REPO_ROOT / "docs" / doc
    text = path.read_text(encoding="utf-8")
    match = re.search(rf"^## {re.escape(section)}[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match is not None
    body = match.group(1)
    assert f"]({target})" in body
    assert (path.parent / target).is_file()
    if section != "Manual SSH Preflight":
        assert "```" not in body


def test_linked_docker_preflight_cannot_bypass_cutover_gates() -> None:
    infra = _REPO_ROOT / "docs" / "infra"
    runtime_guide = (infra / "HERMES_RUNTIME_OPERATIONS.md").read_text(encoding="utf-8")
    rollout = runtime_guide.split("\n## 3. ", 1)[1].split("\n## 4. ", 1)[0]
    link = re.search(
        r"\((HERMES_DOCKER_PREFLIGHT\.md)#offline-validation-no-running-containers-touched\)",
        rollout,
    )
    assert link is not None, "The runtime guide must link to offline validation, not staging"
    preflight = (infra / link[1]).read_text(encoding="utf-8")
    assert "## Offline validation (no running containers touched)" in preflight
    for section in (
        "a-closed-to-closed-host-migration-and-app-rollout-interactive-only",
        "b-separate-live-endpoint-admission-interactive-only",
        "abort--exact-rollback",
    ):
        assert f"](HERMES_530_CUTOVER.md#{section})" in preflight
    assert "keep the effective hard-false startup hold intact throughout Part A" in preflight
    assert "only in separately approved Part B" in preflight
    assert "exact same-Manager rollback" in preflight
    assert "### Separately approved host staging and live activation" not in preflight
    assert "ATLAS_AI_RUNTIME=aethos_basic" not in preflight


def _runtime_operations_section(number: int) -> str:
    doc = _REPO_ROOT / "docs" / "infra" / "HERMES_RUNTIME_OPERATIONS.md"
    return re.split(r"\n## ", doc.read_text(encoding="utf-8").split(f"\n## {number}. ", 1)[1])[0]


def test_runtime_verification_scopes_tenant_change_to_a_local_fixture() -> None:
    verification = _runtime_operations_section(4)
    deliberate_test = next(line for line in verification.splitlines() if "**Deliberate test" in line)
    assert "disposable local fixture only" in deliberate_test
    assert "[local Hermes testing](LOCAL_HERMES_TESTING.md)" in verification
    assert "separate Part B approval" in verification
    assert "](HERMES_530_CUTOVER.md#b-separate-live-endpoint-admission-interactive-only)" in verification
    assert "`aethos-nous`" not in verification


@pytest.mark.parametrize(
    "legacy_instruction",
    ["host.docker.internal", "<docker-host-gateway>", "compare both env values", "restart both"],
)
def test_runtime_troubleshooting_retires_legacy_production_steps(legacy_instruction: str) -> None:
    assert legacy_instruction not in _runtime_operations_section(8).lower()


def test_runtime_troubleshooting_routes_to_read_only_redacted_checkpoint() -> None:
    troubleshooting = _runtime_operations_section(8)
    assert "read-only" in troubleshooting
    assert "redacted" in troubleshooting
    assert "approved incident process" in troubleshooting
    assert "](HERMES_530_CUTOVER.md#read-only-manager-checkpoint--hold-until-reconciled)" in troubleshooting
    assert "```" not in troubleshooting


def _hostinger_services() -> dict:
    compose = yaml.safe_load(_HOSTINGER_COMPOSE.read_text(encoding="utf-8"))
    return compose["services"]


def _production_services() -> dict:
    compose = yaml.safe_load(_PRODUCTION_COMPOSE.read_text(encoding="utf-8"))
    return compose["services"]


def _environment_default_int(value: str) -> int:
    match = re.fullmatch(r"\$\{[A-Z0-9_]+:-(\d+)}", value)
    assert match is not None
    return int(match.group(1))


def test_hostinger_services_have_separate_bounded_queue_pool_budgets() -> None:
    services = _hostinger_services()

    api_environment = services["api"]["environment"]
    worker_environment = services["worker"]["environment"]

    assert api_environment["QUEUE_DB_POOL_MIN_SIZE"] == "${QUEUE_API_DB_POOL_MIN_SIZE:-1}"
    assert api_environment["QUEUE_DB_POOL_MAX_SIZE"] == "${QUEUE_API_DB_POOL_MAX_SIZE:-1}"
    assert api_environment["QUEUE_DB_APPLICATION_NAME"] == (
        "${QUEUE_API_DB_APPLICATION_NAME:-aethos-ps-api}"
    )
    assert worker_environment["QUEUE_DB_POOL_MIN_SIZE"] == (
        "${QUEUE_WORKER_DB_POOL_MIN_SIZE:-1}"
    )
    assert worker_environment["QUEUE_DB_POOL_MAX_SIZE"] == (
        "${QUEUE_WORKER_DB_POOL_MAX_SIZE:-2}"
    )
    assert worker_environment["QUEUE_DB_APPLICATION_NAME"] == (
        "${QUEUE_WORKER_DB_APPLICATION_NAME:-aethos-ps-worker}"
    )


def test_hostinger_default_session_budget_preserves_deploy_headroom() -> None:
    services = _hostinger_services()
    api_environment = services["api"]["environment"]
    worker_environment = services["worker"]["environment"]
    dockerfile = _BACKEND_DOCKERFILE.read_text(encoding="utf-8")
    api_worker_match = re.search(r"--workers\s+(\d+)", dockerfile)

    assert api_worker_match is not None
    api_workers = int(api_worker_match.group(1))
    api_pool_max = _environment_default_int(api_environment["QUEUE_DB_POOL_MAX_SIZE"])
    worker_pool_max = _environment_default_int(worker_environment["QUEUE_DB_POOL_MAX_SIZE"])

    # Procrastinate's LISTEN/NOTIFY connection is outside its worker pool.
    steady_sessions = (api_workers * api_pool_max) + worker_pool_max + 1

    assert steady_sessions == 5
    assert (steady_sessions * 2) + 3 <= 15


def test_hostinger_worker_consumes_every_production_queue() -> None:
    worker_command = _hostinger_services()["worker"]["command"]
    queue_argument = re.search(r"--queues=([^\s]+)", worker_command)

    assert queue_argument is not None
    assert set(queue_argument.group(1).split(",")) == {
        "default",
        "extraction",
        "cron",
        "billing",
        "fx",
    }


def test_secondary_production_worker_uses_the_same_queue_contract() -> None:
    worker_command = _production_services()["worker"]["command"]
    queue_argument = re.search(r"--queues=([^\s]+)", worker_command)

    assert queue_argument is not None
    assert set(queue_argument.group(1).split(",")) == {
        "default",
        "extraction",
        "cron",
        "billing",
        "fx",
    }


def test_hostinger_api_requires_the_queue_for_readiness() -> None:
    api_environment = _hostinger_services()["api"]["environment"]

    assert api_environment["QUEUE_REQUIRED"] == "true"


def test_hostinger_api_exposes_the_exact_image_tag_as_build_sha() -> None:
    api_environment = _hostinger_services()["api"]["environment"]

    assert api_environment["BUILD_SHA"] == "${AETHOS_IMAGE_TAG:-unknown}"


def test_github_deploy_verifies_clean_exact_workflow_sha() -> None:
    workflow = _HOSTINGER_DEPLOY_WORKFLOW.read_text(encoding="utf-8")

    # The deploy pins to the exact commit SHA end-to-end: it checks out that SHA,
    # tags the images with it, deploys the compose blob at that SHA, and only
    # passes once the live /health/ready build_sha matches the deployed tag.
    assert "TAG: ${{ github.sha }}" in workflow
    assert "ref: ${{ github.sha }}" in workflow
    assert "/blob/$TAG/docker-compose.hostinger.registry.yml" in workflow
    assert '"$SHA" = "$TAG"' in workflow


def test_github_deploy_requires_the_confirmed_hostinger_project_name() -> None:
    workflow = _HOSTINGER_DEPLOY_WORKFLOW.read_text(encoding="utf-8")

    # Project name comes from the repo variable and is verified present before any
    # deploy call; it is never hardcoded to a specific project.
    assert "${{ vars.HOSTINGER_PROJECT_NAME }}" in workflow
    assert '[ -n "${{ vars.HOSTINGER_PROJECT_NAME }}" ]' in workflow
    assert "project-name: aethos-ps-production" not in workflow


@pytest.mark.parametrize(
    ("configured_profiles", "migrations", "expected_profiles"),
    [
        ("", "", "worker"),
        ("worker,hermes", "0105_example.sql", "worker,migrate"),
        ("hermes", "", "worker"),
        ("worker,migrate,hermes", "0105_example.sql", "worker,migrate"),
    ],
)
def test_hostinger_release_payload_drops_legacy_hermes_settings(
    tmp_path: Path,
    configured_profiles: str,
    migrations: str,
    expected_profiles: str,
) -> None:
    workflow = yaml.safe_load(_HOSTINGER_DEPLOY_WORKFLOW.read_text(encoding="utf-8"))
    steps = {step.get("name"): step for step in workflow["jobs"]["deploy"]["steps"]}
    deploy = steps["Deploy to Hostinger via repo clone (registry compose, no VPS build)"]
    # Execute just the payload preparation, never the Hostinger call.
    prepare, separator, _ = deploy["run"].partition('\nCONTENT=')
    assert separator
    assert deploy["env"]["PRODUCTION_ENV"] == "${{ secrets.AETHOS_PRODUCTION_ENV }}"
    assert deploy["env"]["CONFIGURED_PROFILES"] == "${{ vars.COMPOSE_PROFILES }}"
    result = subprocess.run(
        ["bash", "-s"],
        input=prepare + '\ncat "$ENVFILE"\n',
        env={
            "PATH": os.environ["PATH"],
            "TMPDIR": str(tmp_path),
            "TAG": "1" * 40,
            "APPLY_MIGRATIONS": migrations,
            "CONFIGURED_PROFILES": configured_profiles,
            "TRAEFIK_ENTRYPOINT": "websecure",
            "TRAEFIK_CERT_RESOLVER": "letsencrypt",
            "PRODUCTION_ENV": (
                "COMPOSE_PROFILES=worker,hermes\n"
                "ATLAS_HERMES_API_BASE_URL=http://hermes:8642\n"
                "ATLAS_HERMES_API_SERVER_KEY=synthetic-key\n"
                "ATLAS_AI_RUNTIME=hermes_agent\n"
            ),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    fields = dict(line.split("=", 1) for line in result.stdout.splitlines())
    assert "ATLAS_HERMES_API_BASE_URL" not in fields
    assert fields["ATLAS_HERMES_API_SERVER_KEY"] == "synthetic-key"
    assert fields["ATLAS_AI_RUNTIME"] == "hermes_agent"
    assert fields["COMPOSE_PROFILES"] == expected_profiles
    assert fields["APPLY_MIGRATIONS"] == migrations
    assert re.findall(r"^bp\s+(\S+)", steps["Build and push images"]["run"], re.MULTILINE) == [
        "aethos-ps-api", "aethos-ps-frontend", "aethos-ps-timesheet",
    ]


def test_hostinger_api_healthcheck_requires_ready_json_status() -> None:
    healthcheck_command = _hostinger_services()["api"]["healthcheck"]["test"][-1]

    assert "/health/ready" in healthcheck_command
    assert "json.load" in healthcheck_command
    assert "data.get('status') == 'ready'" in healthcheck_command


@pytest.mark.parametrize(
    "compose_path",
    [_HOSTINGER_COMPOSE, _REPO_ROOT / "docker-compose.hostinger.registry.yml"],
    ids=["build", "registry"],
)
def test_hostinger_pins_hermes_route_to_dedicated_api_identity(compose_path: Path) -> None:
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = compose["services"]
    api = services["api"]
    api_environment = api["environment"]

    assert api_environment["ATLAS_HERMES_API_BASE_URL"] == "http://host.docker.internal:8643"
    assert api_environment["NO_PROXY"].startswith("host.docker.internal,")
    assert api_environment["no_proxy"].startswith("host.docker.internal,")
    assert api["ports"] == ["127.0.0.1:8011:8080"]
    assert api["extra_hosts"] == ["host.docker.internal:172.31.254.1"]
    assert set(api["networks"]) == {"aethos-internal", "hermes-api"}
    assert api["networks"]["hermes-api"]["ipv4_address"] == "172.31.254.2"
    assert compose["networks"]["hermes-api"] == {
        "external": True,
        "name": "aethos-ps-hermes-api",
    }
    for name, service in services.items():
        if name != "api":
            assert "hermes-api" not in service.get("networks", {})
            assert not any(
                host.startswith("host.docker.internal:") for host in service.get("extra_hosts", [])
            )
    assert "hermes" not in services
    assert "hermes-data" not in compose.get("volumes", {})


@pytest.mark.parametrize(
    "compose_path",
    [_HOSTINGER_COMPOSE, _REPO_ROOT / "docker-compose.hostinger.registry.yml"],
    ids=["build", "registry"],
)
def test_compose_env_file_cannot_override_dedicated_hermes_route(
    compose_path: Path, tmp_path: Path,
) -> None:
    if shutil.which("docker") is None or subprocess.run(
        ["docker", "compose", "version"], capture_output=True, check=False,
    ).returncode != 0:
        pytest.skip("Docker Compose CLI is not installed")
    env_file = tmp_path / "fixture.env"
    env_file.write_text("ATLAS_HERMES_API_BASE_URL=http://hermes:8642\n", encoding="utf-8")
    result = subprocess.run(
        ["docker", "compose", "--env-file", str(env_file), "-f", str(compose_path),
         "config", "--format", "json"],
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=True,
    )
    api = json.loads(result.stdout)["services"]["api"]
    assert api["environment"]["ATLAS_HERMES_API_BASE_URL"] == "http://host.docker.internal:8643"


@pytest.mark.parametrize(
    "compose_path",
    [_HOSTINGER_COMPOSE, _REPO_ROOT / "docker-compose.hostinger.registry.yml"],
    ids=["build", "registry"],
)
def test_hostinger_hermes_configuration_is_api_only(compose_path: Path) -> None:
    services = yaml.safe_load(compose_path.read_text(encoding="utf-8"))["services"]
    secret_keys = {
        "ATLAS_HERMES_API_SERVER_KEY",
        "AETHOS_HERMES_TOOL_TOKEN",
        "ATLAS_CONTEXT_SIGNING_SECRET",
    }
    for name in secret_keys:
        assert services["api"]["environment"][name] == "${" + name + ":-}"

    api_only = secret_keys | {
        "ATLAS_AI_RUNTIME",
        "ATLAS_HERMES_API_BASE_URL",
        "ATLAS_HERMES_FALLBACK_TO_BASIC",
        "ATLAS_HERMES_TIMEOUT_SECONDS",
        "ATLAS_HIDE_TOOL_EVENTS",
    }
    for name, service in services.items():
        if name != "api":
            assert api_only.isdisjoint(service.get("environment", {}))
            assert "host.docker.internal:host-gateway" not in service.get("extra_hosts", [])


def test_shared_hermes_profile_installer_keeps_api_gateway_private() -> None:
    script = (
        _REPO_ROOT / "scripts" / "deploy" / "install-aethos-hermes-profile.sh"
    ).read_text(encoding="utf-8")

    assert "AETHOS_HERMES_PROFILE=${AETHOS_HERMES_PROFILE:-aethos-nous}" in script
    assert "API_SERVER_PORT=${API_SERVER_PORT:-8643}" in script
    assert "AETHOS_HOST_GATEWAY_NETWORK=${AETHOS_HOST_GATEWAY_NETWORK:-bridge}" in script
    assert "docker network inspect \"$AETHOS_HOST_GATEWAY_NETWORK\"" in script
    assert "API_SERVER_HOST=${API_SERVER_HOST:-$DEFAULT_API_SERVER_HOST}" in script
    assert (
        "AETHOS_INTERNAL_API_URL=${AETHOS_INTERNAL_API_URL:-http://127.0.0.1:8011}"
        in script
    )
    assert "aethos_mcp_server.py" in script
    assert "/opt/aethos/aethos_mcp_server.py" in script
    assert "API_SERVER_HOST=${API_SERVER_HOST:-0.0.0.0}" not in script
    assert "DEFAULT_API_SERVER_HOST=\"0.0.0.0\"" not in script


def test_shared_hermes_profile_uses_gpt_55() -> None:
    profile_config = (
        _REPO_ROOT / "integrations" / "hermes" / "aethos-atlas-profile" / "config.yaml"
    ).read_text(encoding="utf-8")

    assert "default: openai/gpt-5.5" in profile_config
    assert "default: anthropic/claude-haiku-4.5" not in profile_config


def test_shared_hermes_profile_installer_generates_managed_service() -> None:
    script = (
        _REPO_ROOT / "scripts" / "deploy" / "install-aethos-hermes-profile.sh"
    ).read_text(encoding="utf-8")

    assert "systemd/$AETHOS_HERMES_SERVICE_NAME.service" in script
    assert "systemd/$AETHOS_HERMES_SERVICE_NAME-firewall.service" in script
    assert "Description=Aethos Nous Hermes profile API server" in script
    assert "Description=Aethos Nous Hermes firewall guardrails" in script
    assert "EnvironmentFile=$PROFILE_DIR/aethos-nous.env" in script
    assert "ExecStart=$PROFILE_DIR/run-aethos-nous.sh" in script
    assert "ExecStart=$PROFILE_DIR/firewall-aethos-nous.sh" in script
    assert "Restart=on-failure" in script
    assert "NoNewPrivileges=true" in script
    assert "ProtectSystem=full" in script
    assert "ProtectHome=read-only" in script


def test_shared_hermes_profile_installer_generates_firewall_and_smoke_checks() -> None:
    script = (
        _REPO_ROOT / "scripts" / "deploy" / "install-aethos-hermes-profile.sh"
    ).read_text(encoding="utf-8")

    assert "smoke-aethos-nous.sh" in script
    assert "firewall-aethos-nous.sh" in script
    assert "host.docker.internal:$API_SERVER_PORT/health" in script
    assert "ss -ltnp" in script
    assert "0\\.0\\.0\\.0:$API_SERVER_PORT" in script
    assert "ufw deny" in script
    assert "ufw allow in on docker0" in script
    assert "AETHOS_PUBLIC_HOST" in script
    assert "iptables -C INPUT -i br+" in script
    assert "iptables -A INPUT -p tcp --dport" in script


def test_shared_hermes_profile_installer_uses_distinct_aethos_secrets() -> None:
    script = (
        _REPO_ROOT / "scripts" / "deploy" / "install-aethos-hermes-profile.sh"
    ).read_text(encoding="utf-8")

    assert "AETHOS_HERMES_TOOL_TOKEN" in script
    assert "API_SERVER_KEY" in script
    assert "HERMES_API_SERVER_KEY" in script
    assert "EXISTING_PROFILE_ENV=\"$PROFILE_DIR/aethos-nous.env\"" in script
    assert "source \"$EXISTING_PROFILE_ENV\"" in script
    assert "Fill secrets in the host process manager; do not commit this file." in script

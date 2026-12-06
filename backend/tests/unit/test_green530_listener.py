"""Offline acceptance contract for the two green API surfaces."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main

BROKER = "/api/v1/atlas-tools"
BODY = {"context_ref": "synthetic-context", "tool_name": "list_engagements"}


def test_green_web_keeps_app_routes_but_does_not_register_broker() -> None:
    web = main.create_web_app()
    legacy_paths = set(main.app.openapi()["paths"])
    assert set(web.openapi()["paths"]) == legacy_paths - {f"{BROKER}/execute"}
    assert "/health" in web.openapi()["paths"]
    assert any(path.startswith("/api/v1/chat/") for path in web.openapi()["paths"])
    with TestClient(web) as client:
        assert client.get("/health").status_code == 200
        for path in (BROKER, f"{BROKER}/execute", f"{BROKER}/execute/"):
            response = client.post(path, json=BODY, headers={"Authorization": "Bearer synthetic"})
            assert response.status_code == 404
            assert "location" not in response.headers


def test_private_app_exposes_only_existing_broker_and_rejects_adjacent_callers() -> None:
    from app.api.v1.endpoints import atlas_tools
    from app.green530 import create_broker_app

    broker = create_broker_app()
    paths = broker.openapi()["paths"]
    assert list(paths) == [f"{BROKER}/execute"]
    assert set(paths[f"{BROKER}/execute"]) == {"post"}
    with pytest.MonkeyPatch.context() as patch, TestClient(broker) as client:
        patch.setattr(atlas_tools.settings, "aethos_hermes_tool_token", "synthetic-valid-bearer")
        for headers in ({}, {"Authorization": "Bearer synthetic-wrong-bearer"}):
            response = client.post(f"{BROKER}/execute", json=BODY, headers=headers)
            assert response.status_code == 401
        for path in (BROKER, f"{BROKER}/execute/", "/health", "/docs", "/openapi.json"):
            response = client.post(path, json=BODY, follow_redirects=False)
            assert response.status_code == 404
            assert "location" not in response.headers


@pytest.mark.parametrize("dockerfile", ["Dockerfile.prod", "Dockerfile.timesheet.prod"])
def test_both_web_image_targets_ship_green_deny(dockerfile: str) -> None:
    frontend = Path(__file__).resolve().parents[3] / "frontend"
    text = (frontend / dockerfile).read_text()
    assert "FROM runtime AS green530" in text
    assert "COPY nginx.green530-deny.conf /etc/nginx/aethos/green530.conf" in text
    assert text.rstrip().endswith("FROM runtime AS legacy")
    assert "include /etc/nginx/aethos/*.conf;" in (frontend / "nginx.conf").read_text()

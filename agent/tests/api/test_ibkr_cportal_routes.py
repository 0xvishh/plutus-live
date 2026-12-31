"""Tests for the read-only IBKR Client Portal Gateway status route.

``check_cportal_status`` is stubbed everywhere: the real one makes HTTPS calls
through an SSH tunnel to a gateway that only exists on the operator's host.

Auth setup mirrors tests/api/test_ibkr_local_routes.py.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import api_server
from src.trading.connectors.ibkr import cportal as ibkr_cportal

ROUTE = "/live/connectors/ibkr/cportal"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.delenv("API_AUTH_KEY", raising=False)
    monkeypatch.setattr(api_server, "_API_KEY", "")
    return TestClient(api_server.app)


def stub_status(monkeypatch: pytest.MonkeyPatch, report: dict[str, Any]) -> None:
    monkeypatch.setattr(ibkr_cportal, "check_cportal_status", lambda *a, **k: report)


def test_route_is_registered_read_only():
    methods = {
        method
        for route in api_server.app.routes
        if getattr(route, "path", None) == ROUTE
        for method in getattr(route, "methods", set())
    }
    # There is nothing to configure, so there must be nothing to write.
    assert "GET" in methods
    assert not ({"PUT", "POST", "PATCH", "DELETE"} & methods)


def test_requires_bearer_token_when_key_configured(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("API_AUTH_KEY", "secret")
    monkeypatch.setattr(api_server, "_API_KEY", "secret")
    stub_status(monkeypatch, {"status": "ok", "reachable": True, "authenticated": True})

    assert TestClient(api_server.app).get(ROUTE).status_code == 401


def test_reports_reachable_and_authenticated(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    stub_status(monkeypatch, {"status": "ok", "reachable": True, "authenticated": True, "accounts": 1})

    body = client.get(ROUTE).json()

    assert body == {"reachable": True, "authenticated": True, "message": None}


def test_carries_the_relogin_hint_when_the_session_expired(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    stub_status(
        monkeypatch,
        {
            "status": "error",
            "reachable": True,
            "authenticated": False,
            "error": ibkr_cportal._RELOGIN_HINT,
        },
    )

    body = client.get(ROUTE).json()

    assert body["reachable"] is True
    assert body["authenticated"] is False
    assert "re-login" in body["message"]


def test_never_leaks_account_ids_cookies_or_the_raw_report(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    stub_status(
        monkeypatch,
        {
            "status": "ok",
            "reachable": True,
            "authenticated": True,
            "accounts": 2,
            "config": {"base_url": "https://127.0.0.1:5001/v1/api"},
            "cookies": {"session": "abc123"},
            "account_ids": ["U1234567"],
        },
    )

    response = client.get(ROUTE)

    assert set(response.json()) == {"reachable", "authenticated", "message"}
    assert "U1234567" not in response.text
    assert "abc123" not in response.text


def test_unreachable_gateway_is_a_200_with_a_reason_not_a_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    stub_status(
        monkeypatch,
        {"status": "error", "reachable": False, "authenticated": False, "error": "connection refused"},
    )

    response = client.get(ROUTE)

    assert response.status_code == 200
    assert response.json() == {
        "reachable": False,
        "authenticated": False,
        "message": "connection refused",
    }


def test_a_corrupt_config_file_does_not_brick_the_status_call(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    def boom(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise ValueError("invalid IBKR Client Portal config")

    monkeypatch.setattr(ibkr_cportal, "check_cportal_status", boom)

    response = client.get(ROUTE)

    assert response.status_code == 200
    assert response.json()["reachable"] is False
    assert "invalid IBKR Client Portal config" in response.json()["message"]

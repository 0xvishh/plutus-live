"""Tests for the IBKR local-connection config routes.

``check_local_status`` is stubbed in every test: the real one opens TCP
sockets to the default TWS ports and, when one answers, tries a full
``ib_async`` connection. No test here touches a socket or a broker.

Auth setup mirrors tests/api/test_plutus_routes.py.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import api_server
from src.trading.connectors.ibkr import local as ibkr_local

ROUTE = "/live/connectors/ibkr/local"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.delenv("API_AUTH_KEY", raising=False)
    monkeypatch.setattr(api_server, "_API_KEY", "")
    return TestClient(api_server.app)


@pytest.fixture(autouse=True)
def no_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if any test reaches the real socket-opening code."""

    def boom(*_a: Any, **_k: Any) -> bool:
        raise AssertionError("a test opened a real TCP socket")

    monkeypatch.setattr(ibkr_local, "tcp_port_open", boom)


def stub_status(monkeypatch: pytest.MonkeyPatch, report: dict[str, Any] | None = None) -> list[Any]:
    """Replace check_local_status with a recorder; returns the call log."""
    calls: list[Any] = []

    def fake(config: Any = None, **_kwargs: Any) -> dict[str, Any]:
        calls.append(config)
        return report or {
            "status": "ok",
            "config": {},
            "sdk": {"package": "ib_async", "installed": True},
            "ports": [],
            "target": {"host": "127.0.0.1", "port": 7497, "open": True},
        }

    monkeypatch.setattr(ibkr_local, "check_local_status", fake)
    return calls


@pytest.fixture(autouse=True)
def isolated_config(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """Never read or write the operator's real ~/.vibe-trading config."""
    monkeypatch.setattr(ibkr_local, "config_path", lambda: tmp_path / "ibkr-local.json")


def _set_key(monkeypatch: pytest.MonkeyPatch, key: str = "secret") -> None:
    monkeypatch.setenv("API_AUTH_KEY", key)
    monkeypatch.setattr(api_server, "_API_KEY", key)


# ---------------------------------------------------------------------------
# Registration + auth
# ---------------------------------------------------------------------------


def test_routes_are_registered_on_the_app():
    methods = {
        method
        for route in api_server.app.routes
        if getattr(route, "path", None) == ROUTE
        for method in getattr(route, "methods", set())
    }
    assert {"GET", "PUT"} <= methods


@pytest.mark.parametrize("method", ["get", "put"])
def test_requires_bearer_token_when_key_configured(monkeypatch: pytest.MonkeyPatch, method: str):
    _set_key(monkeypatch)
    stub_status(monkeypatch)

    kwargs = {"json": {"port": 7497}} if method == "put" else {}
    response = getattr(TestClient(api_server.app), method)(ROUTE, **kwargs)

    assert response.status_code == 401


# ---------------------------------------------------------------------------
# GET -- current config + diagnostic
# ---------------------------------------------------------------------------


def test_get_returns_config_and_status_report(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    stub_status(
        monkeypatch,
        {
            "status": "error",
            "config": {"host": "127.0.0.1", "port": 7497},
            "sdk": {"package": "ib_async", "installed": False},
            "ports": [
                {"profile": "paper", "label": "TWS Paper", "host": "127.0.0.1", "port": 7497, "open": False}
            ],
            "target": {"host": "127.0.0.1", "port": 7497, "open": False},
            "error": "No TWS / IB Gateway socket is listening at 127.0.0.1:7497.",
        },
    )

    response = client.get(ROUTE)

    assert response.status_code == 200
    body = response.json()
    assert body["config"]["port"] == 7497
    assert body["config"]["profile"] == "paper"
    assert body["status"]["sdk"]["installed"] is False
    assert body["status"]["ports"][0]["label"] == "TWS Paper"
    assert "7497" in body["status"]["error"]


def test_get_reports_whether_a_config_was_ever_saved(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """The UI preselects a live target on a first run. It can only tell a
    first run from a deliberate paper choice if the backend says so."""
    stub_status(monkeypatch)

    assert client.get(ROUTE).json()["saved"] is False

    client.put(ROUTE, json={"host": "127.0.0.1", "port": 7497, "client_id": 1})

    assert client.get(ROUTE).json()["saved"] is True


def test_get_survives_a_corrupt_config_file(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """A bad config file must not brick the one page that can fix it."""
    stub_status(monkeypatch)
    ibkr_local.config_path().write_text("{not json", encoding="utf-8")

    response = client.get(ROUTE)

    assert response.status_code == 200
    assert response.json()["config"]["host"] == "127.0.0.1"
    assert response.json()["saved"] is False


def test_get_never_leaks_a_credential_field(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    stub_status(monkeypatch)

    body = client.get(ROUTE).json()

    forbidden = {"password", "username", "user", "secret", "token", "api_key", "otp", "two_factor"}
    assert forbidden.isdisjoint(body["config"])


# ---------------------------------------------------------------------------
# PUT -- validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        {"host": "127.0.0.1", "port": 0, "client_id": 1},
        {"host": "127.0.0.1", "port": 65536, "client_id": 1},
        {"host": "127.0.0.1", "port": -1, "client_id": 1},
        {"host": "127.0.0.1", "port": 7497, "client_id": -1},
        {"host": "", "port": 7497, "client_id": 1},
        {"host": "   ", "port": 7497, "client_id": 1},
        {"host": "http://127.0.0.1:7497", "port": 7497, "client_id": 1},
        {"host": "127.0.0.1:7497", "port": 7497, "client_id": 1},
        {"host": "bad host", "port": 7497, "client_id": 1},
        {"host": "127.0.0.1", "port": 7497, "client_id": 1, "profile": "live"},
    ],
)
def test_put_rejects_invalid_input(client: TestClient, monkeypatch: pytest.MonkeyPatch, payload: dict):
    calls = stub_status(monkeypatch)

    response = client.put(ROUTE, json=payload)

    assert response.status_code == 422, payload
    assert calls == [], "a rejected payload must never reach the status check"
    assert not (ibkr_local.config_path()).exists(), "a rejected payload must never be saved"


def test_put_rejects_a_password_field_outright(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """IBKR credentials belong to TWS/Gateway. If a client sends one, that is
    a bug worth surfacing, not a field to quietly drop."""
    stub_status(monkeypatch)

    response = client.put(ROUTE, json={"host": "127.0.0.1", "port": 7497, "client_id": 1, "password": "hunter2"})

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# PUT -- happy path
# ---------------------------------------------------------------------------


def test_put_saves_a_valid_config_and_returns_a_fresh_status(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    calls = stub_status(monkeypatch, {"status": "error", "target": {"open": False}, "error": "nothing listening"})

    response = client.put(ROUTE, json={"host": "10.0.0.4", "port": 4002, "client_id": 12})

    assert response.status_code == 200
    body = response.json()
    assert body["config"] == {
        "host": "10.0.0.4",
        "port": 4002,
        "client_id": 12,
        "profile": "paper",
        "readonly": True,
    }
    # Saved, and the saved file round-trips.
    assert ibkr_local.load_config().port == 4002
    assert ibkr_local.load_config().host == "10.0.0.4"
    # A save is not a connection: the response carries the real check.
    assert body["status"]["status"] == "error"
    assert calls and calls[0].port == 4002, "status must be checked against the config just saved"
    assert body["saved"] is True


@pytest.mark.parametrize(
    ("port", "profile"),
    [(7497, "paper"), (4002, "paper"), (7496, "live-readonly"), (4001, "live-readonly")],
)
def test_put_derives_the_profile_from_the_port(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, port: int, profile: str
):
    """A live port under the paper profile trips IBKR's own account-prefix
    guard on every later read, so the profile has to follow the port."""
    stub_status(monkeypatch)

    body = client.put(ROUTE, json={"host": "127.0.0.1", "port": port, "client_id": 5}).json()

    assert body["config"]["profile"] == profile


@pytest.mark.parametrize("port", [7497, 7496, 4001, 4002, 5555])
def test_put_is_always_readonly_whatever_the_port(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, port: int
):
    """There is no execution path in this product. A live connection reads a
    real account; it must never be able to write to one."""
    stub_status(monkeypatch)

    body = client.put(ROUTE, json={"host": "127.0.0.1", "port": port, "client_id": 5}).json()

    assert body["config"]["readonly"] is True
    assert ibkr_local.load_config().readonly is True


def test_put_cannot_turn_readonly_off(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """`readonly` is not a field a client gets to send."""
    stub_status(monkeypatch)

    response = client.put(
        ROUTE, json={"host": "127.0.0.1", "port": 7496, "client_id": 5, "readonly": False}
    )

    assert response.status_code == 422


def test_put_accepts_an_explicit_profile(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    stub_status(monkeypatch)

    body = client.put(
        ROUTE, json={"host": "127.0.0.1", "port": 5555, "client_id": 5, "profile": "live-readonly"}
    ).json()

    assert body["config"]["profile"] == "live-readonly"


def test_put_trims_whitespace_around_the_host(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    stub_status(monkeypatch)

    body = client.put(ROUTE, json={"host": "  tws.internal  ", "port": 7497, "client_id": 0}).json()

    assert body["config"]["host"] == "tws.internal"
    assert body["config"]["client_id"] == 0, "client_id 0 is valid -- it is TWS's own default"


def test_put_save_failure_is_a_clean_error_not_a_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    stub_status(monkeypatch)

    def raise_error(_config: Any) -> None:
        raise OSError("read-only file system")

    monkeypatch.setattr(ibkr_local, "save_config", raise_error)

    response = client.put(ROUTE, json={"host": "127.0.0.1", "port": 7497, "client_id": 1})

    assert response.status_code == 500
    assert "read-only file system" in response.json()["detail"]

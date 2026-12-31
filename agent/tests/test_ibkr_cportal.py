"""Unit tests for the read-only IBKR Client Portal Web API connector.

Every test stubs ``cportal._request``; nothing here touches the network or the
real Client Portal Gateway.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from src.trading import profiles, service
from src.trading.connectors.ibkr import cportal

pytestmark = pytest.mark.unit


AUTHED = {"authenticated": True, "connected": True, "competing": False}
ACCOUNTS = [{"id": "U1234567", "accountId": "U1234567", "type": "INDIVIDUAL"}]


class _Gateway:
    """Records the call order and replays canned responses by path."""

    def __init__(self, *, auth=None, unauthorized=False, accounts=None, pages=None, summary=None):
        self.auth = None if unauthorized else (auth or AUTHED)
        self.accounts = ACCOUNTS if accounts is None else accounts
        self.pages = pages or {0: []}
        self.summary = summary or {}
        self.calls: list[str] = []

    def __call__(self, config, method, path):
        self.calls.append(path)
        if path == "/tickle":
            return 200, {"session": "x"}
        if path == "/iserver/auth/status":
            if self.auth is None:
                return 401, None
            return 200, dict(self.auth)
        if path == "/portfolio/accounts":
            return 200, list(self.accounts)
        if path.endswith("/summary"):
            return 200, dict(self.summary)
        match = re.search(r"/positions/(\d+)$", path)
        if match:
            return 200, list(self.pages.get(int(match.group(1)), []))
        raise AssertionError(f"unexpected path: {path}")


def _position(idx: int) -> dict:
    return {
        "acctId": "U1234567",
        "conid": 1000 + idx,
        "ticker": f"SYM{idx}",
        "contractDesc": f"SYM{idx} STOCK",
        "position": 10.0,
        "avgCost": 5.0,
        "mktPrice": 6.0,
        "mktValue": 60.0,
        "currency": "USD",
        "assetClass": "STK",
        "unrealizedPnl": 10.0,
    }


# --- profile wiring -------------------------------------------------------


def test_cportal_profile_registered_live_readonly() -> None:
    profile = profiles.profile_by_id("ibkr-live-cportal-readonly")
    assert profile.connector == "ibkr"
    assert profile.transport == "broker_sdk"
    assert profile.environment == "live"
    assert profile.readonly is True
    assert profile.config["profile"] == "live-readonly"
    assert "orders.place" not in profile.capabilities
    assert "orders.place.requires_mandate" not in profile.capabilities


def test_service_refuses_orders_on_cportal_profile() -> None:
    result = service.place_order("AAPL", "ibkr-live-cportal-readonly", side="buy", quantity=1)
    assert result["status"] != "ok"


def test_default_base_url_is_the_agent_side_tunnel() -> None:
    cfg = cportal.build_config({"profile": "live-readonly"}, {})
    assert cfg.base_url == "https://127.0.0.1:5001/v1/api" == cportal.DEFAULT_BASE_URL
    assert cfg.timeout <= 10.0


def test_base_url_env_override(monkeypatch) -> None:
    monkeypatch.setenv("IBKR_CPORTAL_BASE_URL", "https://127.0.0.1:6001/v1/api")
    assert cportal.default_base_url() == "https://127.0.0.1:6001/v1/api"


# --- TLS pinning ----------------------------------------------------------


def test_tls_verification_relaxed_only_for_loopback() -> None:
    assert cportal._verify_for("https://127.0.0.1:5001/v1/api") is False
    assert cportal._verify_for("https://localhost:5001/v1/api") is False
    assert cportal._verify_for("https://api.ibkr.com/v1/api") is True
    assert cportal._verify_for("https://127.0.0.1.evil.com/v1/api") is True


# --- session expiry is normal ---------------------------------------------


def test_unauthenticated_returns_error_envelope_not_an_exception(monkeypatch) -> None:
    gateway = _Gateway(auth={"authenticated": False, "connected": True, "competing": False})
    monkeypatch.setattr(cportal, "_request", gateway)

    account = cportal.get_account()
    positions = cportal.get_positions()

    for payload in (account, positions):
        assert payload["status"] == "error"
        assert "re-login" in payload["error"].lower() or "log in" in payload["error"].lower()
    assert positions["positions"] == []
    # No portfolio call is attempted once the session is known to be dead.
    assert not any("/portfolio" in path for path in gateway.calls)


def test_http_401_on_auth_status_is_treated_as_unauthenticated(monkeypatch) -> None:
    gateway = _Gateway(unauthorized=True)
    monkeypatch.setattr(cportal, "_request", gateway)

    report = cportal.check_cportal_status()
    assert report["status"] == "error"
    assert report["reachable"] is True
    assert report["authenticated"] is False


def test_status_report_counts_accounts_without_naming_them(monkeypatch) -> None:
    gateway = _Gateway(accounts=[{"id": "U1234567"}, {"id": "U7654321"}])
    monkeypatch.setattr(cportal, "_request", gateway)

    report = cportal.check_cportal_status()
    assert report["status"] == "ok"
    assert report["authenticated"] is True
    assert report["accounts"] == 2
    assert "U1234567" not in repr(report)


# --- portfolio reads ------------------------------------------------------


def test_accounts_is_called_before_summary_and_positions(monkeypatch) -> None:
    gateway = _Gateway(pages={0: [_position(0)]}, summary={"totalcashvalue": {"amount": 12.5, "currency": "USD"}})
    monkeypatch.setattr(cportal, "_request", gateway)

    cportal.get_account()
    account_calls = list(gateway.calls)
    assert account_calls.index("/portfolio/accounts") < next(
        i for i, path in enumerate(account_calls) if path.endswith("/summary")
    )

    gateway.calls.clear()
    cportal.get_positions()
    assert gateway.calls.index("/portfolio/accounts") < next(
        i for i, path in enumerate(gateway.calls) if "/positions/" in path
    )


def test_positions_paginate_until_a_short_page(monkeypatch) -> None:
    full = [_position(i) for i in range(cportal.POSITIONS_PAGE_SIZE)]
    gateway = _Gateway(pages={0: full, 1: [_position(99)]})
    monkeypatch.setattr(cportal, "_request", gateway)

    result = cportal.get_positions()

    assert result["status"] == "ok"
    assert len(result["positions"]) == cportal.POSITIONS_PAGE_SIZE + 1
    assert [path for path in gateway.calls if "/positions/" in path] == [
        "/portfolio/U1234567/positions/0",
        "/portfolio/U1234567/positions/1",
    ]


def test_positions_shape_matches_the_portfolio_consumer(monkeypatch) -> None:
    gateway = _Gateway(pages={0: [_position(0)]})
    monkeypatch.setattr(cportal, "_request", gateway)

    row = cportal.get_positions()["positions"][0]

    assert row["symbol"] == "SYM0"
    assert row["position"] == 10.0
    assert row["avg_cost"] == 5.0
    # Account numbers are never echoed back.
    assert "account" not in row
    assert "U1234567" not in repr(row)


def test_account_summary_exposes_cash_in_the_ibkr_tag_shape(monkeypatch) -> None:
    gateway = _Gateway(
        summary={
            "totalcashvalue": {"amount": 1234.5, "currency": "USD"},
            "netliquidation": {"amount": 4321.0, "currency": "USD"},
        }
    )
    monkeypatch.setattr(cportal, "_request", gateway)

    from src.plutus_ext.portfolio import _cash_from_account

    summary = cportal.get_account()["summary"]
    assert _cash_from_account(summary) == 1234.5


def test_no_accounts_is_a_clean_error(monkeypatch) -> None:
    gateway = _Gateway(accounts=[])
    monkeypatch.setattr(cportal, "_request", gateway)

    result = cportal.get_positions()
    assert result["status"] == "error"
    assert result["positions"] == []


# --- the read-only guard --------------------------------------------------


def test_module_references_no_order_capable_endpoint() -> None:
    source = Path(cportal.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value.lower()
            if text.startswith("/") or "/v1/api" in text:
                assert "order" not in text, f"order-capable path literal: {node.value}"
                assert "reply" not in text, f"order-reply path literal: {node.value}"
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            assert not re.search(
                r"(place|submit|modify|cancel|replace|preview)_?order", node.name.lower()
            ), f"order-capable helper: {node.name}"

    assert "/iserver/reply" not in source

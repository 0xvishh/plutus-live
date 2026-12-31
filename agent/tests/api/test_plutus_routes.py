"""Tests for the read-only Plutus research routes.

Mirrors tests/test_auth_precedence.py for the auth-key setup and
tests/test_qveris_routes.py for the route-test shape. Tools are monkeypatched
at their execute() boundary -- these tests exercise the HTTP glue (auth,
JSON-string-to-dict parsing, empty-state handling), not the tools themselves
(already covered under tests/plutus_ext/). No real broker or network call.
"""

from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

import api_server
from src.api import plutus_routes
from src.plutus_ext import memory


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.delenv("API_AUTH_KEY", raising=False)
    monkeypatch.setattr(api_server, "_API_KEY", "")
    return TestClient(api_server.app)


def _set_key(monkeypatch: pytest.MonkeyPatch, key: str = "secret") -> None:
    monkeypatch.setenv("API_AUTH_KEY", key)
    monkeypatch.setattr(api_server, "_API_KEY", key)


# ---------------------------------------------------------------------------
# Router registration -- a route file nobody includes 404s in production even
# though every import-only test would still pass.
# ---------------------------------------------------------------------------


def _all_route_paths() -> set[str]:
    """Flatten api_server.app.routes, including routes nested inside a
    FastAPI-internal ``_IncludedRouter`` wrapper (what ``app.include_router``
    produces on this FastAPI version instead of exposing ``APIRoute``s
    directly on ``app.routes``)."""
    paths: set[str] = set()
    for route in api_server.app.routes:
        path = getattr(route, "path", None)
        if path is not None:
            paths.add(path)
            continue
        inner_router = getattr(route, "original_router", None)
        for inner_route in getattr(inner_router, "routes", []):
            inner_path = getattr(inner_route, "path", None)
            if inner_path is not None:
                paths.add(inner_path)
    return paths


def test_router_is_registered_on_the_app():
    paths = _all_route_paths()
    assert "/plutus/portfolio" in paths
    assert "/plutus/sector-exposure" in paths
    assert "/plutus/memory/hit-rate" in paths
    assert "/plutus/memory/avoid-list" in paths
    assert "/plutus/memory/calibration" in paths


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/plutus/portfolio",
        "/plutus/sector-exposure?candidate_tickers=AAPL",
        "/plutus/memory/hit-rate?setup_type=ut_bot_long&horizon_days=5",
        "/plutus/memory/avoid-list?horizon_days=5",
        "/plutus/memory/calibration?horizon_days=5",
    ],
)
def test_requires_bearer_token_when_key_configured(
    monkeypatch: pytest.MonkeyPatch, path: str
):
    _set_key(monkeypatch)
    client = TestClient(api_server.app)

    response = client.get(path)

    assert response.status_code == 401


# ---------------------------------------------------------------------------
# /plutus/portfolio
# ---------------------------------------------------------------------------


def test_portfolio_returns_200_with_parsed_positions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        plutus_routes.PortfolioContextTool,
        "execute",
        lambda self, profile_id=None: json.dumps(
            {
                "ok": True,
                "account": [{"key": "NetLiquidation", "value": "10000"}],
                "positions": [
                    {
                        "symbol": "AAPL",
                        "avg_cost": 100.0,
                        "position": 10,
                        "current_price": 92.0,
                        "unrealized_pct": -8.0,
                        "averaging_down": {
                            "new_avg_cost": 96.0,
                            "breakeven_move_pct_needed": 4.35,
                            "note": "if an equal number of shares were added",
                        },
                    }
                ],
            }
        ),
    )

    response = client.get("/plutus/portfolio")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["positions"][0]["symbol"] == "AAPL"
    assert body["positions"][0]["unrealized_pct"] == -8.0
    assert isinstance(body["positions"], list)  # parsed, not a JSON string


def test_portfolio_forwards_profile_id_query_param(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    seen: dict[str, object] = {}

    def fake_execute(self, profile_id=None):
        seen["profile_id"] = profile_id
        return json.dumps({"ok": True, "account": [], "positions": []})

    monkeypatch.setattr(plutus_routes.PortfolioContextTool, "execute", fake_execute)

    response = client.get("/plutus/portfolio?profile_id=alpaca-paper")

    assert response.status_code == 200
    assert seen["profile_id"] == "alpaca-paper"


def test_portfolio_no_broker_connected_is_a_clean_200_not_a_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        plutus_routes.PortfolioContextTool,
        "execute",
        lambda self, profile_id=None: json.dumps(
            {
                "ok": False,
                "account": {"status": "error", "error": "no session"},
                "positions": {"status": "error", "error": "no session"},
            }
        ),
    )

    response = client.get("/plutus/portfolio")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["positions"] == []
    assert body["error"]


def test_portfolio_raised_exception_is_a_clean_200_not_a_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    def raise_error(self, profile_id=None):
        raise ValueError("unknown trading connector profile: nope")

    monkeypatch.setattr(plutus_routes.PortfolioContextTool, "execute", raise_error)

    response = client.get("/plutus/portfolio")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert "nope" in body["error"]


# ---------------------------------------------------------------------------
# /plutus/sector-exposure
# ---------------------------------------------------------------------------


def test_sector_exposure_returns_200_with_grouped_sectors(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    def fake_execute(self, candidate_tickers, held_tickers=None):
        assert candidate_tickers == ["AAPL", "XOM"]
        assert held_tickers == ["MSFT"]
        return json.dumps(
            {
                "ok": True,
                "by_sector": {
                    "Information Technology": {"candidates": ["AAPL"], "held_count": 1},
                    "Energy": {"candidates": ["XOM"], "held_count": 0},
                },
                "unclassified": [],
            }
        )

    monkeypatch.setattr(plutus_routes.SectorExposureTool, "execute", fake_execute)

    response = client.get(
        "/plutus/sector-exposure",
        params=[
            ("candidate_tickers", "AAPL"),
            ("candidate_tickers", "XOM"),
            ("held_tickers", "MSFT"),
        ],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["by_sector"]["Energy"]["candidates"] == ["XOM"]
    assert body["unclassified"] == []


def test_sector_exposure_with_no_candidates_is_a_clean_empty_response(
    client: TestClient,
):
    response = client.get("/plutus/sector-exposure")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["by_sector"] == {}
    assert body["unclassified"] == []


# ---------------------------------------------------------------------------
# /plutus/memory/*
# ---------------------------------------------------------------------------


def test_memory_hit_rate_returns_200(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    def fake_execute(self, mode, horizon_days, **kwargs):
        assert mode == "hit_rate"
        assert horizon_days == 5
        assert kwargs["setup_type"] == "ut_bot_long"
        return json.dumps({"ok": True, "sample_count": 3, "hit_rate": 0.6667})

    monkeypatch.setattr(plutus_routes.PlutusMemoryTool, "execute", fake_execute)

    response = client.get(
        "/plutus/memory/hit-rate?setup_type=ut_bot_long&horizon_days=5"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["sample_count"] == 3
    assert body["hit_rate"] == 0.6667


def test_memory_hit_rate_missing_setup_type_is_a_clean_error_not_a_500(
    client: TestClient,
):
    response = client.get("/plutus/memory/hit-rate?horizon_days=5")

    assert response.status_code == 422


def test_memory_avoid_list_returns_200(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        plutus_routes.PlutusMemoryTool,
        "execute",
        lambda self, mode, horizon_days, **kwargs: json.dumps(
            {
                "ok": True,
                "avoid_list": [
                    {"ticker": "TSLA", "setup_type": "ut_bot_short", "sample_count": 6, "hit_rate": 0.2}
                ],
            }
        ),
    )

    response = client.get("/plutus/memory/avoid-list?horizon_days=5")

    assert response.status_code == 200
    body = response.json()
    assert body["avoid_list"][0]["ticker"] == "TSLA"


def test_memory_calibration_returns_200(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        plutus_routes.PlutusMemoryTool,
        "execute",
        lambda self, mode, horizon_days, **kwargs: json.dumps(
            {
                "ok": True,
                "calibration_curve": [
                    {"conviction_range": [0.0, 0.2], "sample_count": 0, "realized_win_rate": None}
                ],
            }
        ),
    )

    response = client.get("/plutus/memory/calibration?horizon_days=5")

    assert response.status_code == 200
    body = response.json()
    assert body["calibration_curve"][0]["sample_count"] == 0


def test_memory_endpoints_on_a_fresh_db_return_empty_but_valid_shape(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path
):
    """No mocking of execute() here -- exercises the real PlutusMemoryTool
    against a brand-new sqlite path (schema is created on connect(), so this
    must not error even though no signal has ever been recorded)."""
    from src.plutus_ext import memory as memory_mod

    monkeypatch.setattr(
        memory_mod, "_default_db_path", lambda: tmp_path / "fresh_plutus_memory.db"
    )

    hit_rate = client.get(
        "/plutus/memory/hit-rate?setup_type=ut_bot_long&horizon_days=5"
    )
    avoid = client.get("/plutus/memory/avoid-list?horizon_days=5")
    calibration = client.get("/plutus/memory/calibration?horizon_days=5")

    assert hit_rate.status_code == 200
    assert hit_rate.json() == {
        "ok": True,
        "sample_count": 0,
        "hit_rate": None,
        # An empty journal is an absence of evidence, not a verdict -- the
        # caveat says so rather than leaving a bare null to be read as "no edge".
        "caveat": (
            "no outcomes have been journaled for this setup yet -- this is an "
            "absence of evidence, not evidence that the setup has no edge"
        ),
        "error": None,
    }

    assert avoid.status_code == 200
    assert avoid.json() == {"ok": True, "avoid_list": [], "error": None}

    assert calibration.status_code == 200
    body = calibration.json()
    assert body["ok"] is True
    assert len(body["calibration_curve"]) == 5  # default bins
    assert all(entry["sample_count"] == 0 for entry in body["calibration_curve"])


# ---------------------------------------------------------------------------
# /plutus/portfolio/history
#
# The equity curve's read side. Every test here points the memory DB at a
# tmp_path file so the real ~/.vibe-trading DB is never touched.
# ---------------------------------------------------------------------------


@pytest.fixture()
def memory_db(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """Redirect the Plutus memory DB to a throwaway file and hand back a
    connection to it."""
    db_path = tmp_path / "plutus_memory.db"
    monkeypatch.setattr(memory, "_default_db_path", lambda: db_path)
    conn = memory.connect(db_path)
    yield conn
    conn.close()


def test_history_on_a_fresh_db_is_an_empty_ok_not_an_error(client: TestClient, memory_db):
    response = client.get("/plutus/portfolio/history")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True, "no history yet is a valid state, not a failure"
    assert body["snapshots"] == []
    assert body["error"] is None


def test_history_returns_recorded_snapshots_oldest_first(client: TestClient, memory_db):
    memory.record_portfolio_snapshot(
        memory_db, market_value=10_000.0, unrealized_pnl=100.0, position_count=2,
        cash=500.0, now="2026-08-19T16:00:00+00:00",
    )
    memory.record_portfolio_snapshot(
        memory_db, market_value=10_500.0, unrealized_pnl=600.0, position_count=2,
        cash=500.0, now="2026-08-20T16:00:00+00:00",
    )

    response = client.get("/plutus/portfolio/history")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert [s["snapshot_date"] for s in body["snapshots"]] == ["2026-08-19", "2026-08-20"]
    assert body["snapshots"][1]["market_value"] == 10_500.0


def test_history_days_param_is_forwarded(client: TestClient, memory_db, monkeypatch: pytest.MonkeyPatch):
    seen: dict[str, object] = {}

    def fake_history(conn, *, days=None):
        seen["days"] = days
        return []

    monkeypatch.setattr(plutus_routes.memory, "portfolio_history", fake_history)

    response = client.get("/plutus/portfolio/history?days=30")

    assert response.status_code == 200
    assert seen["days"] == 30


def test_history_db_failure_is_a_clean_200_not_a_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    def raise_error(*_args, **_kwargs):
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(plutus_routes.memory, "connect", raise_error)

    response = client.get("/plutus/portfolio/history")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["snapshots"] == []
    assert body["error"]


def test_history_requires_bearer_token_when_key_configured(monkeypatch: pytest.MonkeyPatch):
    _set_key(monkeypatch)

    assert TestClient(api_server.app).get("/plutus/portfolio/history").status_code == 401


def test_history_route_is_registered():
    assert "/plutus/portfolio/history" in _all_route_paths()


# ---------------------------------------------------------------------------
# Recording side effect on GET /plutus/portfolio
#
# There is no generic daily-task scheduler in this codebase (see the note on
# _record_snapshot in plutus_routes.py), so the read itself is what fills the
# curve. These pin that it records a good read and stays silent otherwise.
# ---------------------------------------------------------------------------


def test_portfolio_read_records_a_snapshot(
    client: TestClient, memory_db, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        plutus_routes.PortfolioContextTool,
        "execute",
        lambda self, profile_id=None: json.dumps(
            {
                "ok": True,
                "account": None,
                "positions": [
                    {"symbol": "AAPL", "avg_cost": 100.0, "position": 10, "current_price": 110.0}
                ],
            }
        ),
    )

    assert client.get("/plutus/portfolio").status_code == 200

    rows = memory.portfolio_history(memory_db)
    assert len(rows) == 1
    assert rows[0]["market_value"] == 1100.0
    assert rows[0]["unrealized_pnl"] == 100.0


def test_portfolio_read_records_nothing_when_the_broker_read_failed(
    client: TestClient, memory_db, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        plutus_routes.PortfolioContextTool,
        "execute",
        lambda self, profile_id=None: json.dumps(
            {"ok": False, "account": {"status": "error", "error": "no session"}, "positions": []}
        ),
    )

    assert client.get("/plutus/portfolio").status_code == 200

    assert memory.portfolio_history(memory_db) == [], "a failed read must never enter the curve"


def test_portfolio_read_still_succeeds_when_recording_blows_up(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """Recording is a side effect of a read-only route. If the DB is
    unwritable the operator still gets their positions."""
    monkeypatch.setattr(
        plutus_routes.PortfolioContextTool,
        "execute",
        lambda self, profile_id=None: json.dumps({"ok": True, "account": None, "positions": []}),
    )
    monkeypatch.setattr(
        plutus_routes.memory,
        "connect",
        lambda *_a, **_k: (_ for _ in ()).throw(sqlite3.OperationalError("read-only database")),
    )

    response = client.get("/plutus/portfolio")

    assert response.status_code == 200
    assert response.json()["ok"] is True

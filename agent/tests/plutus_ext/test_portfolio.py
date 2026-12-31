"""Tests for PortfolioContextTool -- facts only, never a buy/sell/hold
directive. Broker reads are mocked; this tests the glue and the
unrealized-P&L arithmetic, not the IBKR connector itself (already tested
elsewhere)."""
from __future__ import annotations

import json

import pytest

from src.plutus_ext import portfolio as portfolio_mod
from src.plutus_ext.portfolio import PortfolioContextTool, snapshot_from_payload


def test_reports_unrealized_pct_from_avg_cost_and_quote(monkeypatch):
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod,
        "get_positions",
        lambda profile_id: {
            "status": "ok",
            "positions": [{"symbol": "AAPL", "avg_cost": 100.0, "position": 10}],
        },
    )
    monkeypatch.setattr(
        portfolio_mod,
        "get_quote",
        lambda symbol, profile_id: {"status": "ok", "quote": {"last": 92.0, "close": 91.0}},
    )

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    assert result["ok"] is True
    row = result["positions"][0]
    assert row["current_price"] == 92.0
    assert row["unrealized_pct"] == -8.0


def test_falls_back_to_close_when_no_last_price(monkeypatch):
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod,
        "get_positions",
        lambda profile_id: {"status": "ok", "positions": [{"symbol": "TSLA", "avg_cost": 200.0, "position": 5}]},
    )
    monkeypatch.setattr(
        portfolio_mod,
        "get_quote",
        lambda symbol, profile_id: {"status": "ok", "quote": {"last": None, "close": 220.0}},
    )

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    row = result["positions"][0]
    assert row["current_price"] == 220.0
    assert row["unrealized_pct"] == 10.0


def test_surfaces_error_without_fabricating_data(monkeypatch):
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "error", "error": "no session"})
    monkeypatch.setattr(portfolio_mod, "get_positions", lambda profile_id: {"status": "error"})

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    assert result["ok"] is False


def test_averaging_down_scenario_present_on_a_losing_position(monkeypatch):
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod,
        "get_positions",
        lambda profile_id: {
            "status": "ok",
            "positions": [{"symbol": "AAPL", "avg_cost": 100.0, "position": 10}],
        },
    )
    monkeypatch.setattr(
        portfolio_mod,
        "get_quote",
        lambda symbol, profile_id: {"status": "ok", "quote": {"last": 92.0, "close": 91.0}},
    )

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    row = result["positions"][0]
    # Hand-computed: new_avg_cost = (100.0 + 92.0) / 2 = 96.0
    # breakeven_move_pct_needed = (96.0 - 92.0) / 92.0 * 100 = 4.3478...%
    assert row["averaging_down"]["new_avg_cost"] == 96.0
    assert row["averaging_down"]["breakeven_move_pct_needed"] == pytest.approx(4.35, abs=0.01)
    # The note is factual context, not advice addressed to the reader -- pin the
    # second-person phrasing out so it cannot silently regress.
    assert "you" not in row["averaging_down"]["note"].lower()


def test_averaging_down_absent_on_a_winning_position(monkeypatch):
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod,
        "get_positions",
        lambda profile_id: {
            "status": "ok",
            "positions": [{"symbol": "MSFT", "avg_cost": 100.0, "position": 10}],
        },
    )
    monkeypatch.setattr(
        portfolio_mod,
        "get_quote",
        lambda symbol, profile_id: {"status": "ok", "quote": {"last": 110.0, "close": 109.0}},
    )

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    row = result["positions"][0]
    assert row["averaging_down"] is None


def test_uses_average_cost_key_when_avg_cost_absent(monkeypatch):
    """Alpaca/Tiger/OKX/Dhan/Shoonya connectors emit 'average_cost', not
    'avg_cost' (only IBKR does). Broker-agnostic must not silently return
    None P&L on every non-IBKR broker."""
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod,
        "get_positions",
        lambda profile_id: {
            "status": "ok",
            "positions": [{"symbol": "AAPL", "average_cost": 100.0, "position": 10}],
        },
    )
    monkeypatch.setattr(
        portfolio_mod,
        "get_quote",
        lambda symbol, profile_id: {"status": "ok", "quote": {"last": 110.0, "close": 109.0}},
    )

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    row = result["positions"][0]
    assert row["unrealized_pct"] == 10.0


def test_short_position_below_avg_cost_is_a_gain_not_a_loss(monkeypatch):
    """IBKR's 'position' is negative for shorts. A short entered at 100, now
    at 92, is UP 8% (price fell) -- not down 8% as a naive long-style
    formula would report."""
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod,
        "get_positions",
        lambda profile_id: {
            "status": "ok",
            "positions": [{"symbol": "AAPL", "avg_cost": 100.0, "position": -10}],
        },
    )
    monkeypatch.setattr(
        portfolio_mod,
        "get_quote",
        lambda symbol, profile_id: {"status": "ok", "quote": {"last": 92.0, "close": 91.0}},
    )

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    row = result["positions"][0]
    assert row["unrealized_pct"] == 8.0
    assert row["averaging_down"] is None


def test_short_position_above_avg_cost_is_a_loss_but_no_averaging_down(monkeypatch):
    """A losing short (price rose above avg_cost) must report a negative
    unrealized_pct, but averaging_down stays None -- 'adding shares at the
    current price' means something different for a short and is out of this
    task's scope."""
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod,
        "get_positions",
        lambda profile_id: {
            "status": "ok",
            "positions": [{"symbol": "AAPL", "avg_cost": 100.0, "position": -10}],
        },
    )
    monkeypatch.setattr(
        portfolio_mod,
        "get_quote",
        lambda symbol, profile_id: {"status": "ok", "quote": {"last": 108.0, "close": 107.0}},
    )

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    row = result["positions"][0]
    assert row["unrealized_pct"] == -8.0
    assert row["averaging_down"] is None


def _patch_broker(monkeypatch, position: dict, quote: dict) -> dict:
    """Run the tool against one mocked position + quote, return its row."""
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod, "get_positions", lambda profile_id: {"status": "ok", "positions": [position]}
    )
    monkeypatch.setattr(
        portfolio_mod, "get_quote", lambda symbol, profile_id: {"status": "ok", "quote": quote}
    )
    return json.loads(PortfolioContextTool().execute())["positions"][0]


# The payload shapes below are copied from the connectors' own _position_to_dict
# emitters, NOT hand-mixed: only IBKR emits ("avg_cost", "position"). Everything
# else emits "average_cost" plus "quantity", and several emit the quantity as a
# STRING. A hybrid payload would pass while real brokers still broke, which is
# exactly how the sign bug survived a prior fix.
#
# futu ("qty") and MT5 ("volume") are not covered here: both are unsigned, with
# direction in a separate field, so _QUANTITY_KEYS deliberately omits them --
# see the comment above _QUANTITY_KEYS in portfolio.py.


def test_alpaca_shaped_winning_short_reports_a_gain(monkeypatch):
    """alpaca/sdk.py:849-859 -- keys "quantity" (from the SDK's `qty`, a string
    like "-10") and "average_cost". Reading only IBKR's "position" would make
    quantity 0, direction long, and report this winning short as an 8% loss."""
    row = _patch_broker(
        monkeypatch,
        {"symbol": "AAPL", "average_cost": 100.0, "quantity": "-10", "side": "short"},
        {"last": 92.0, "close": 91.0},
    )

    assert row["unrealized_pct"] == 8.0
    assert row["averaging_down"] is None


def test_okx_shaped_winning_short_reports_a_gain(monkeypatch):
    """okx/sdk.py:684-693 -- "quantity" comes from OKX's `pos` field, which the
    REST API returns as a string, and "average_cost" from `avgPx`."""
    row = _patch_broker(
        monkeypatch,
        {"symbol": "BTC-USDT-SWAP", "average_cost": 100.0, "quantity": "-2.5", "side": "short"},
        {"last": 75.0, "close": 74.0},
    )

    assert row["unrealized_pct"] == 25.0
    assert row["averaging_down"] is None


def test_shoonya_shaped_losing_long_still_gets_averaging_down(monkeypatch):
    """shoonya/sdk.py:253-264 -- "quantity" is an int, "average_cost" a float.
    A real long must keep its averaging-down scenario after the sign fix."""
    row = _patch_broker(
        monkeypatch,
        {"symbol": "INFY-EQ", "average_cost": 100.0, "quantity": 10},
        {"last": 92.0, "close": 91.0},
    )

    assert row["unrealized_pct"] == -8.0
    assert row["averaging_down"]["new_avg_cost"] == 96.0


def test_unparseable_quantity_degrades_to_long_rather_than_crashing(monkeypatch):
    row = _patch_broker(
        monkeypatch,
        {"symbol": "AAPL", "average_cost": 100.0, "quantity": "n/a"},
        {"last": 92.0, "close": 91.0},
    )

    assert row["unrealized_pct"] == -8.0


# ---------------------------------------------------------------------------
# snapshot_from_payload -- turns one PortfolioContextTool result into the
# numbers the equity curve stores. The critical case is the negative one:
# a failed broker read must produce NOTHING, never a row of zeros.
# ---------------------------------------------------------------------------


def test_snapshot_from_payload_returns_none_for_a_failed_broker_read():
    # portfolio.py returns this shape when the connector raises. Recording
    # zeros here would put a permanent false crash into the equity curve.
    assert snapshot_from_payload({"ok": False, "account": None, "positions": [], "error": "boom"}) is None


def test_snapshot_from_payload_returns_none_for_a_non_dict():
    assert snapshot_from_payload(None) is None
    assert snapshot_from_payload("not a payload") is None


def test_snapshot_from_payload_sums_market_value_and_signed_pnl():
    snapshot = snapshot_from_payload(
        {
            "ok": True,
            "account": None,
            "positions": [
                # long: 10 x 110, cost 100 -> +100
                {"symbol": "AAPL", "position": 10, "avg_cost": 100.0, "current_price": 110.0},
                # short: 5 x 90, cost 100 -> (90-100) * -5 = +50 (a short gains as price falls)
                {"symbol": "SPY", "position": -5, "avg_cost": 100.0, "current_price": 90.0},
            ],
        }
    )

    assert snapshot["market_value"] == 10 * 110.0 + 5 * 90.0
    assert snapshot["unrealized_pnl"] == 100.0 + 50.0
    assert snapshot["position_count"] == 2
    assert snapshot["cash"] is None


def test_snapshot_from_payload_skips_positions_with_no_quote():
    # A missing quote is not a zero-value holding. It is excluded from the
    # total rather than dragging the curve down with a phantom drop.
    snapshot = snapshot_from_payload(
        {
            "ok": True,
            "positions": [
                {"symbol": "AAPL", "position": 10, "avg_cost": 100.0, "current_price": 110.0},
                {"symbol": "ILLIQ", "position": 4, "avg_cost": 50.0, "current_price": None},
            ],
        }
    )

    assert snapshot["market_value"] == 1100.0
    assert snapshot["position_count"] == 2, "the holding still exists, it just has no price"


def test_snapshot_from_payload_reads_cash_from_an_ibkr_style_summary_list():
    snapshot = snapshot_from_payload(
        {
            "ok": True,
            "account": [
                {"account": "DU1", "tag": "NetLiquidation", "value": "12000", "currency": "USD"},
                {"account": "DU1", "tag": "TotalCashValue", "value": "3500.25", "currency": "USD"},
            ],
            "positions": [],
        }
    )

    assert snapshot["cash"] == 3500.25


def test_snapshot_from_payload_reads_cash_from_a_flat_dict_summary():
    snapshot = snapshot_from_payload({"ok": True, "account": {"cash": "1234.5"}, "positions": []})

    assert snapshot["cash"] == 1234.5


def test_snapshot_from_payload_of_a_flat_account_is_a_real_zero_snapshot():
    # Connected-but-flat is a true data point (value really is 0), unlike a
    # failed read. It must record, so a return-to-cash shows on the curve.
    snapshot = snapshot_from_payload({"ok": True, "account": None, "positions": []})

    assert snapshot == {"market_value": 0.0, "unrealized_pnl": 0.0, "position_count": 0, "cash": None}

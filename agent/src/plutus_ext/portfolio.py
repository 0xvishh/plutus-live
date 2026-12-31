"""Portfolio/holdings awareness -- factual context only, never a directive.

Reuses src.trading.service's broker-agnostic reads; no new broker-read code.
"""

from __future__ import annotations

import json
from typing import Any

from src.agent.tools import BaseTool
from src.trading.service import get_account, get_positions, get_quote


# Signed share/contract count, per connector. Only IBKR emits "position"
# (connectors/ibkr/local.py:305); every other broker_sdk connector normalizes to
# "quantity" (alpaca/sdk.py:853, okx/sdk.py:688, tiger/sdk.py:674, dhan/sdk.py:259,
# shoonya/sdk.py:257, longbridge/sdk.py:816, trading212/sdk.py:539, binance/sdk.py:302).
# Values may be strings (Alpaca "-10", OKX avgPx-style decimal strings), hence
# the float() coercion.
#
# Deliberately excluded: MT5's "volume" (mt5/reads.py:148) and futu's "qty"
# (futu/sdk.py:863) are both UNSIGNED -- direction lives in a separate field
# (MT5's `side`, futu's `position_side`) rather than in the number's sign.
# Reading either through this list would silently invert short positions.
# eToro's "units" (etoro/sdk.py) has the same unsigned-quantity-plus-
# separate-`is_buy`-field shape and must get the same treatment if it is ever
# added here. A future connector should be checked against this same
# question -- does its quantity field carry sign, or is direction elsewhere?
# -- before its key joins this tuple.
_QUANTITY_KEYS = ("position", "quantity")


def _signed_quantity(pos: dict[str, Any]) -> float:
    for key in _QUANTITY_KEYS:
        raw = pos.get(key)
        if raw is None:
            continue
        try:
            return float(raw)
        except (TypeError, ValueError):
            continue
    return 0.0


class PortfolioContextTool(BaseTool):
    name = "portfolio_context"
    description = (
        "Read current account summary, positions, and unrealized P&L for a "
        "broker profile. Returns facts only (e.g. 'position X is down 8% "
        "from cost basis') -- never a buy/sell/hold recommendation."
    )
    parameters = {
        "type": "object",
        "properties": {"profile_id": {"type": "string"}},
        "required": [],
    }
    is_readonly = True

    def execute(self, profile_id: str | None = None, **_kwargs: Any) -> str:
        # **_kwargs absorbs framework-supplied arguments (run_dir, etc.).
        # Every built-in tool takes **kwargs for this reason; without it the
        # loop's call raises TypeError before the tool body ever runs.
        #
        # "No broker connected" is the normal state for this deployment, not a
        # failure: the connector raises IBKRConnectionError when TWS is not
        # listening. Returning it as a fact keeps the agent's turn alive so it
        # can say "no holdings, skipping those sections" — which is exactly
        # what the Signal Scan playbook asks for. Letting it propagate killed
        # the whole run instead. The HTTP route already degrades this way; the
        # tool now matches.
        try:
            account = get_account(profile_id)
            positions = get_positions(profile_id)
        except Exception as exc:  # noqa: BLE001 - any connector failure is reportable data
            return json.dumps(
                {
                    "ok": False,
                    "account": None,
                    "positions": [],
                    "error": f"{type(exc).__name__}: {exc}",
                },
                ensure_ascii=False,
            )
        if account.get("status") != "ok" or positions.get("status") != "ok":
            return json.dumps({"ok": False, "account": account, "positions": positions}, ensure_ascii=False)

        rows: list[dict[str, Any]] = []
        for pos in positions.get("positions", []):
            symbol = pos.get("symbol")
            avg_cost = pos.get("avg_cost") or pos.get("average_cost")
            quantity = _signed_quantity(pos)
            direction = 1 if quantity >= 0 else -1
            price = None
            if symbol:
                quote = get_quote(symbol, profile_id)
                if quote.get("status") == "ok":
                    q = quote.get("quote", {})
                    price = q.get("last") or q.get("close")
            unrealized_pct = None
            if avg_cost and price:
                unrealized_pct = round((price - avg_cost) / avg_cost * 100 * direction, 2)

            averaging_down = None
            if unrealized_pct is not None and unrealized_pct < 0 and quantity >= 0:
                new_avg_cost = round((avg_cost + price) / 2, 2)
                breakeven_move_pct_needed = round((new_avg_cost - price) / price * 100, 2)
                averaging_down = {
                    "new_avg_cost": new_avg_cost,
                    "breakeven_move_pct_needed": breakeven_move_pct_needed,
                    "note": (
                        "if an equal number of shares were added (doubling this "
                        "position) at the current price"
                    ),
                }

            rows.append(
                {**pos, "current_price": price, "unrealized_pct": unrealized_pct, "averaging_down": averaging_down}
            )

        return json.dumps(
            {"ok": True, "account": account.get("summary"), "positions": rows}, ensure_ascii=False
        )


# ---------------------------------------------------------------------------
# Snapshot derivation -- the equity curve's write side.
#
# Everything below reads an already-produced PortfolioContextTool payload. No
# new broker call, no back-fill: the only history that ever exists is what a
# successful live read produced on the day it ran.
# ---------------------------------------------------------------------------

# IBKR's account summary is a list of {tag, value, currency} rows
# (connectors/ibkr/local.py:728); this is the tag carrying settled cash.
_IBKR_CASH_TAG = "TotalCashValue"


def _as_float(raw: Any) -> float | None:
    """Coerce a broker's number-or-numeric-string to float, or None."""
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value == value and value not in (float("inf"), float("-inf")) else None


def _cash_from_account(account: Any) -> float | None:
    """Best-effort cash, or None.

    Account-summary shape is per-connector and there is no normalized field:
    IBKR emits a tag/value list, some SDK connectors a flat dict, and several
    emit no summary at all (PortfolioContextTool reads ``account["summary"]``,
    which is simply absent for e.g. Alpaca -- so ``account`` arrives as None).
    Cash is therefore nullable by design; a missing value is recorded as NULL
    rather than guessed at or defaulted to zero.
    """
    if isinstance(account, dict):
        return _as_float(account.get("cash") or account.get("TotalCashValue"))
    if isinstance(account, list):
        for row in account:
            if isinstance(row, dict) and row.get("tag") == _IBKR_CASH_TAG:
                return _as_float(row.get("value"))
    return None


def snapshot_from_payload(payload: Any) -> dict[str, Any] | None:
    """Derive one portfolio snapshot from a PortfolioContextTool result.

    Returns None -- record nothing -- when the read did not succeed. A broker
    that is unreachable is not a portfolio worth zero; writing a zero row for
    it would leave a permanent phantom crash in the equity curve. A connected
    but *flat* account is different: that zero is real and does get recorded.
    """
    if not isinstance(payload, dict) or not payload.get("ok", False):
        return None

    positions = payload.get("positions") or []
    market_value = 0.0
    unrealized_pnl = 0.0
    for pos in positions:
        if not isinstance(pos, dict):
            continue
        quantity = _signed_quantity(pos)
        price = _as_float(pos.get("current_price"))
        if price is None or quantity == 0:
            # No quote means no valuation for this holding. It is left out of
            # the total rather than counted as zero, which would show up as a
            # drop the account never took. It still counts in position_count.
            continue
        market_value += abs(quantity) * price
        cost = _as_float(pos.get("avg_cost")) or _as_float(pos.get("average_cost"))
        if cost is not None:
            # Sign-aware, matching unrealized_pct above: a short gains as
            # price falls.
            unrealized_pnl += (price - cost) * quantity

    return {
        "market_value": round(market_value, 6),
        "unrealized_pnl": round(unrealized_pnl, 6),
        "position_count": len(positions),
        "cash": _cash_from_account(payload.get("account")),
    }

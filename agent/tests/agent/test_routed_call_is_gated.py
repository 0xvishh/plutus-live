"""A dispatcher must not launder a call past the gate that stands in front of it.

Hiding a tool's schema from the model was only ever meant to save tokens. But
every grounding check in loop.py reads tc.name/tc.arguments directly, and a
routed call presents as run_tool with {"name": X, "arguments": {...}} -- so
the symbol scan found nothing at the top level, authorize_tool_call returned
allowed=True unconditionally, and the identity lock never ran. Two independent
audits found this within minutes of each other.

Proven live at the time: get_market_data(symbol="AAPL.US") with no prior
search_symbol was correctly refused when called directly, and ALLOWED when
routed. ~84 of 102 tools were reachable that way.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from src.agent.grounding import GroundingLedger
from src.agent.loop import _effective_tool_call


class _Call:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


def _ledger() -> GroundingLedger:
    return GroundingLedger(run_dir=Path(tempfile.mkdtemp()), user_message="what is AAPL doing")


def _authorize(ledger, call):
    name, arguments = _effective_tool_call(call)
    return ledger.authorize_tool_call(
        name, arguments, batch_authorized_symbols=set(),
        call_id="c1", batch_identity_status="not_required",
    )


def test_a_routed_call_is_refused_exactly_like_a_direct_one():
    ledger = _ledger()
    direct = _authorize(ledger, _Call("get_market_data", {"symbol": "AAPL.US"}))
    routed = _authorize(ledger, _Call("run_tool", {"name": "get_market_data",
                                                   "arguments": {"symbol": "AAPL.US"}}))
    assert direct.allowed is False
    assert routed.allowed is direct.allowed, "run_tool laundered the call past the identity gate"


@pytest.mark.parametrize("tool", ["technical_indicators", "trading_quote", "trading_history"])
def test_symbol_taking_tools_stay_gated_when_routed(tool):
    """The blast radius was every symbol-taking tool outside the advertised set."""
    assert _authorize(_ledger(), _Call("run_tool", {"name": tool, "arguments": {"symbol": "AAPL.US"}})).allowed is False


def test_evidence_is_filed_under_the_tool_that_actually_ran():
    """Filed under the dispatcher, get_market_data's dedicated OHLC ingester
    never matches and every price lands attributed to no symbol."""
    name, arguments = _effective_tool_call(
        _Call("run_tool", {"name": "get_market_data", "arguments": {"codes": ["AAPL.US"]}})
    )
    assert name == "get_market_data"
    assert arguments == {"codes": ["AAPL.US"]}


def test_a_malformed_dispatch_keeps_its_own_identity():
    """No inner name is not a free pass -- the call is still checked, as
    itself, and run_tool then refuses it for having no target."""
    name, _ = _effective_tool_call(_Call("run_tool", {"arguments": {"symbol": "AAPL.US"}}))
    assert name == "run_tool"

    from src.tools import build_registry

    result = json.loads(build_registry().get("run_tool").execute(name="", arguments={}))
    assert result["ok"] is False


def test_an_ordinary_call_is_unchanged():
    assert _effective_tool_call(_Call("vish_signal", {"tickers": ["NVDA"]})) == (
        "vish_signal", {"tickers": ["NVDA"]},
    )

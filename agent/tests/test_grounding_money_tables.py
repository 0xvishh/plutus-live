"""A report written entirely in tables used to be price-checked not at all.

_validate_price_tables only inspects tables whose headers it recognises as
OHLC. A signal scan's table is headed "Ticker | GICS Sector | Price (USD) |
ATR Stop Level", which matches none of them, so the table was skipped -- and
the prose loop skips every line containing a pipe. Between the two, nothing
looked at any number in the report.

What shipped through that gap, on 2026-08-20: NVDA quoted at $174.97 with a
trailing stop of $181.85, on a day yfinance, stooq, finnhub and the auto
loader all put the close at $216.79. Both figures were invented, and nothing
contradicted them because nothing checked them.

These tests use that exact table.
"""

from __future__ import annotations

import json

import pytest

from src.agent.grounding import GroundingLedger

# What the tools actually returned that day.
_OBSERVED_CLOSE = 216.79

_MARKET_DATA_RESULT = json.dumps(
    {
        "NVDA.US": [
            {"trade_date": "2026-08-19T00:00:00", "open": 219.0, "high": 220.4, "low": 214.1, "close": 217.56},
            {"trade_date": "2026-08-20T00:00:00", "open": 217.1, "high": 218.9, "low": 215.2, "close": _OBSERVED_CLOSE},
        ],
        "_provenance": {"source": "yahoo", "currency": "USD", "volume_unit": "shares"},
    }
)

_FABRICATED_TABLE = """## Signal Surface

| Ticker | GICS Sector | Price (USD) | Raw State | ATR Stop Level | Bars in State |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **NVDA.US** | Information Tech | $174.97 | `SHORT` | $181.85 | 2 |
"""

_HONEST_TABLE = f"""## Signal Surface

| Ticker | GICS Sector | Price (USD) | Raw State | Bars in State |
| :--- | :--- | :--- | :--- | :--- |
| **NVDA.US** | Information Tech | ${_OBSERVED_CLOSE} | `SHORT` | 2 |

Source: yahoo. Currency: USD. Canonical symbol NVDA.US.
"""


def _ledger_with_market_evidence(tmp_path) -> GroundingLedger:
    ledger = GroundingLedger(run_dir=tmp_path, user_message="scan NVDA")
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={"codes": ["NVDA.US"], "start_date": "2026-08-19", "end_date": "2026-08-20"},
        result=_MARKET_DATA_RESULT,
        call_id="call_1",
        success=True,
    )
    return ledger


def test_an_invented_price_inside_a_table_is_caught(tmp_path):
    """The regression. $174.97 against an observed $216.79."""
    ledger = _ledger_with_market_evidence(tmp_path)
    result = ledger.validate_final_answer(_FABRICATED_TABLE)
    flagged = " ".join(json.dumps(issue) for issue in result.issues)
    assert result.issues, "the fabricated table passed the gate"
    assert "174.97" in flagged, f"the invented price was not the thing flagged: {flagged}"


def test_an_invented_stop_level_is_caught_too(tmp_path):
    """The stop is the number a real-money reader acts on -- it must be
    checked as hard as the price, and it sits under a header the OHLC
    validator has never heard of."""
    ledger = _ledger_with_market_evidence(tmp_path)
    result = ledger.validate_final_answer(_FABRICATED_TABLE)
    assert "181.85" in " ".join(json.dumps(issue) for issue in result.issues)


def test_an_observed_price_in_the_same_shape_of_table_passes(tmp_path):
    """The check has to let the truth through, or it just teaches the model to
    stop putting numbers in tables."""
    ledger = _ledger_with_market_evidence(tmp_path)
    result = ledger.validate_final_answer(_HONEST_TABLE)
    codes = [issue.get("code") for issue in result.issues]
    assert "numeric_claim_conflict" not in codes, codes
    assert "numeric_claim_unavailable" not in codes, codes


@pytest.mark.parametrize(
    "cell,header",
    [
        ("2", "Bars in State"),      # a bar count is not money
        ("43.10", "RSI (14)"),        # an indicator reading is not money
        ("2026-08-20", "Fresh Flip Date"),  # a date is not money
        ("3.93%", "Dist. to Stop"),   # a percentage is not money
        ("10", "ATR Period"),         # a parameter is not money
    ],
)
def test_non_money_cells_are_not_flagged(tmp_path, cell, header):
    """The prose path accumulated four rounds of false positives because it
    denylisted number shapes one at a time. This check is positive -- a cell
    needs a currency marker or a price-named header -- so these fall out for
    free rather than each needing a mask."""
    ledger = _ledger_with_market_evidence(tmp_path)
    table = (
        f"| Ticker | {header} |\n"
        "| :--- | :--- |\n"
        f"| **NVDA.US** | {cell} |\n"
    )
    result = ledger.validate_final_answer(table)
    flagged = " ".join(json.dumps(issue) for issue in result.issues)
    assert cell.rstrip("%") not in flagged, f"{header}={cell} was wrongly flagged: {flagged}"


def test_a_table_with_no_evidence_at_all_is_left_to_the_provenance_check(tmp_path):
    """With nothing observed there is nothing to compare against, and flagging
    every cell would fire on answers that never claimed a market price."""
    ledger = GroundingLedger(run_dir=tmp_path, user_message="explain a concept")
    result = ledger.validate_final_answer(
        "| Item | Fee |\n| :--- | :--- |\n| Example | $25.00 |\n"
    )
    codes = [issue.get("code") for issue in result.issues]
    assert "numeric_claim_conflict" not in codes, codes

"""Every way a tool names the instrument its numbers belong to.

The gate compares a claim against evidence FOR THAT SYMBOL. Evidence filed
under no symbol matches nothing, so a true figure gets rejected -- and three
redrafts later the answer is the safe fallback, which is what the user sees.
A gate that blocks true numbers trains the model to stop reporting numbers.

Three shapes reach the ledger, and all three were mis-filed at some point:
  * per-item ticker field   vish_signal  {"signals": [{"ticker": ...}]}
  * top-level symbol field  technical_indicators  {"symbol": ..., ...}
  * symbol as the KEY       get_market_data  {"AAPL.US": [...]}
"""

from __future__ import annotations

import json

from src.agent.grounding import GroundingLedger


def _ledger(tmp_path, *, message="check my positions"):
    return GroundingLedger(run_dir=tmp_path, user_message=message)


def test_symbol_as_a_mapping_key_is_attributed(tmp_path):
    """get_market_data keys BY symbol; the rows carry no ticker of their own."""
    ledger = _ledger(tmp_path)
    ledger.ingest_tool_result(
        tool_name="some_multi_symbol_tool",
        arguments={"codes": ["AAPL.US", "MSFT.US"]},
        result=json.dumps({
            "AAPL.US": [{"close": 316.89}],
            "MSFT.US": [{"close": 482.17}],
            "_provenance": {"source": "yahoo"},
        }),
        call_id="c1",
        success=True,
    )
    closes = {r.symbol: r.value for r in ledger._comparable_price_records()}
    assert closes["AAPL.US"] == 316.89
    assert closes["MSFT.US"] == 482.17


def test_indicator_levels_are_comparable_evidence(tmp_path):
    """A 200-day SMA is quoted in the instrument's currency and is exactly the
    level an answer cites. Unmapped, a real SMA read as a conflict."""
    ledger = _ledger(tmp_path)
    ledger.ingest_tool_result(
        tool_name="technical_indicators",
        arguments={"symbol": "NVDA.US"},
        result=json.dumps({
            "symbol": "NVDA.US",
            "latest_close": 216.93,
            "indicators": {"sma_20": 212.787, "sma_200": 195.248, "rsi_14": 53.5},
        }),
        call_id="c1",
        success=True,
    )
    values = {r.value for r in ledger._comparable_price_records() if r.symbol == "NVDA.US"}
    assert 212.787 in values and 195.248 in values
    # RSI is 0-100, not a price. Admitting it would let a fabricated price
    # match a coincidental oscillator reading.
    assert 53.5 not in values

    result = ledger.validate_final_answer(
        "| Ticker | 200-day SMA |\n| :--- | :--- |\n| NVDA.US | $195.25 |\n"
    )
    assert [i for i in result.issues if i.get("code", "").startswith("numeric")] == []


def test_a_number_the_user_supplied_is_not_a_fabrication(tmp_path):
    """"I hold NVDA at an average cost of $250" was rejected as a price claim
    conflicting with observed evidence. Of course it conflicts -- it is a cost
    basis, not a quote. Blocking it makes every position question
    unanswerable, which is what happened live."""
    ledger = _ledger(tmp_path, message="I hold NVDA at an average cost of $250 and TSLA at $300.")
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={"codes": ["NVDA.US"]},
        result=json.dumps({
            "NVDA.US": [{"trade_date": "2026-08-20T00:00:00", "open": 217.1, "high": 218.9,
                         "low": 215.2, "close": 216.79}],
            "_provenance": {"source": "yahoo", "currency": "USD"},
        }),
        call_id="c1",
        success=True,
    )
    result = ledger.validate_final_answer(
        "| Ticker | Cost Basis | Close |\n| :--- | :--- | :--- |\n"
        "| NVDA.US | $250.00 | $216.79 |\n"
        "Source: yahoo. Currency: USD."
    )
    codes = [i.get("code") for i in result.issues]
    assert "numeric_claim_conflict" not in codes, result.issues


def test_a_number_the_user_never_mentioned_is_still_checked(tmp_path):
    """The user-supplied exemption must not become a blanket amnesty."""
    ledger = _ledger(tmp_path, message="I hold NVDA at an average cost of $250.")
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={"codes": ["NVDA.US"]},
        result=json.dumps({
            "NVDA.US": [{"trade_date": "2026-08-20T00:00:00", "open": 217.1, "high": 218.9,
                         "low": 215.2, "close": 216.79}],
            "_provenance": {"source": "yahoo", "currency": "USD"},
        }),
        call_id="c1",
        success=True,
    )
    result = ledger.validate_final_answer(
        "| Ticker | Close |\n| :--- | :--- |\n| NVDA.US | $174.97 |\n"
    )
    assert result.issues, "an invented close passed under the user-supplied exemption"


def test_the_fail_closed_answer_reports_what_was_actually_verified(tmp_path):
    """A scan whose evidence came from vish_signal held 194 verified rows and
    still fell through to "I could not pin down which instrument this is" --
    a statement about identity, when the rejection was unsupported numbers,
    and untrue given what had been observed. safe_fallback read a narrower
    record set than the validator it backstops."""
    ledger = _ledger(tmp_path)
    ledger.ingest_tool_result(
        tool_name="vish_signal",
        arguments={"tickers": ["NVDA.US"]},
        result=json.dumps({"signals": [
            {"ticker": "NVDA.US", "close": 217.68, "trailing_stop": 223.65}
        ]}),
        call_id="c1",
        success=True,
    )
    fallback = ledger.safe_fallback()
    assert "NVDA.US" in fallback
    assert "could not pin down which instrument" not in fallback
    assert "217.68" in fallback or "223.65" in fallback

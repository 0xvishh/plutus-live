"""A multi-symbol tool's numbers must attach to their own instrument.

vish_signal is called once with a list of tickers and returns one block per
ticker. The generic ingester only attached a symbol when the CALL named
exactly one, so with four tickers every per-ticker figure landed with
symbol=None -- and the final-answer gate, asked whether NVDA's trailing stop
of 223.65 was supported, found no NVDA evidence and rejected it.

The whole answer then collapsed to the safe fallback: "I could not confirm
the remaining figures against that evidence, so I have left them out." The
figures were real, straight out of the tool. A gate that blocks true numbers
is worse than no gate -- it trains the model to stop reporting them.
"""

from __future__ import annotations

import json

from src.agent.grounding import GroundingLedger

_SIGNAL_RESULT = json.dumps(
    {
        "signals": [
            {
                "ticker": "NVDA.US",
                "candles": "heikin_ashi",
                "state": "short",
                "close": 217.65,
                "trailing_stop": 223.6508,
                "bars_in_state": 1,
            },
            {
                "ticker": "TSLA.US",
                "candles": "heikin_ashi",
                "state": "long",
                "close": 343.69,
                "trailing_stop": 332.0024,
                "bars_in_state": 9,
            },
        ],
        "unresolved": {},
    }
)


def _ledger(tmp_path) -> GroundingLedger:
    ledger = GroundingLedger(run_dir=tmp_path, user_message="run the strategy on NVDA and TSLA")
    ledger.ingest_tool_result(
        tool_name="vish_signal",
        arguments={"tickers": ["NVDA.US", "TSLA.US"]},
        result=_SIGNAL_RESULT,
        call_id="call_1",
        success=True,
    )
    return ledger


def test_each_signal_block_is_attributed_to_its_own_ticker(tmp_path):
    records = _ledger(tmp_path)._comparable_price_records()
    by_symbol = {record.symbol for record in records}
    assert "NVDA.US" in by_symbol
    assert "TSLA.US" in by_symbol
    stops = {r.symbol: r.value for r in records if r.field.endswith("trailing_stop")}
    assert stops["NVDA.US"] == 223.6508
    assert stops["TSLA.US"] == 332.0024


def test_a_real_trailing_stop_is_not_rejected(tmp_path):
    """The regression: true tool output, blocked."""
    answer = (
        "| Ticker | State | Trailing Stop |\n"
        "| :--- | :--- | :--- |\n"
        "| NVDA.US | short | $223.65 |\n"
        "| TSLA.US | long | $332.00 |\n"
    )
    result = _ledger(tmp_path).validate_final_answer(answer)
    codes = [issue.get("code") for issue in result.issues]
    assert "numeric_claim_unavailable" not in codes, result.issues
    assert "numeric_claim_conflict" not in codes, result.issues


def test_an_invented_stop_is_still_rejected(tmp_path):
    """Attribution must not become a blanket amnesty: a number the tool never
    produced still has to fail."""
    answer = (
        "| Ticker | State | Trailing Stop |\n"
        "| :--- | :--- | :--- |\n"
        "| NVDA.US | short | $181.85 |\n"
    )
    result = _ledger(tmp_path).validate_final_answer(answer)
    assert result.issues, "an invented stop passed"
    assert "181.85" in " ".join(json.dumps(i) for i in result.issues)


def test_one_tickers_number_does_not_vouch_for_another(tmp_path):
    """TSLA's stop quoted under NVDA is wrong even though both are observed."""
    answer = (
        "| Ticker | State | Trailing Stop |\n"
        "| :--- | :--- | :--- |\n"
        "| NVDA.US | short | $332.00 |\n"
    )
    result = _ledger(tmp_path).validate_final_answer(answer)
    assert result.issues, "a cross-attributed value passed"

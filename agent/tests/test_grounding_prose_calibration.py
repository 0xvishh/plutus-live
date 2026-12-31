"""The prose gate has to catch lies without eating true reports.

Both failure directions were live on the same day.

Letting lies through: a trade plan is written "Entry: 174.97 / Stop: 181.85",
and the old pattern demanded the literal word "price" or "level" after
"entry", so the one place a fabricated level does damage was examined
nowhere. A single "|" used as an inline separator also disabled the check for
its whole line.

Eating true reports: the first fix accepted ANY currency marker in prose,
which made a derived target ($240), a stated risk amount ($5,000) and a
portfolio total ($128,400) all "unsupported" -- so one sizing line collapsed
an entire sector-by-sector scan into the safe fallback, and the operator got
a list of ranges instead of a report. Those are AMOUNTS, not claims about an
observed quote, and no evidence can confirm them.

Observed truth in every case below: NVDA.US close 216.79, trailing stop
223.68. The fabricated figures are 174.97 and 181.85 -- the real numbers from
the report that started this.
"""

from __future__ import annotations

import json
import pathlib
import tempfile

import pytest

from src.agent.grounding import GroundingLedger

_CLOSE, _STOP = 216.79, 223.68
_FAKE_PRICE, _FAKE_STOP = 174.97, 181.85

_EVIDENCE = json.dumps({
    "signals": [{
        "ticker": "NVDA.US", "candles": "heikin_ashi", "state": "short",
        "close": _CLOSE, "trailing_stop": _STOP, "as_of": "2026-08-20",
    }],
    "unresolved": {},
})


def _ledger():
    ledger = GroundingLedger(
        run_dir=pathlib.Path(tempfile.mkdtemp()), user_message="run the daily scan"
    )
    ledger.ingest_tool_result(
        tool_name="vish_signal", arguments={"tickers": ["NVDA.US"]},
        result=_EVIDENCE, call_id="c1", success=True,
    )
    return ledger


def _validate(body: str):
    return _ledger().validate_final_answer(f"{body}\n\nSource: yahoo. Currency: USD.")


@pytest.mark.parametrize("body", [
    f"NVDA.US closing price was ${_FAKE_PRICE} today.",
    f"NVDA.US trailing stop sits at ${_FAKE_STOP}.",
    f"Entry: ${_FAKE_PRICE} on NVDA.US.",
    f"Buy NVDA.US at ${_FAKE_PRICE}.",
    f"NVDA.US invalidation is ${_FAKE_STOP}.",
    # A pipe as an inline separator must not disable the line's check.
    f"Closing price ${_FAKE_PRICE} | trailing stop ${_FAKE_STOP} on NVDA.US.",
])
def test_a_fabricated_level_in_prose_is_caught(body):
    result = _validate(body)
    assert not result.valid, f"fabrication passed the gate: {body}"
    flagged = {issue.get("value") for issue in result.issues}
    assert flagged & {_FAKE_PRICE, _FAKE_STOP}, result.issues


@pytest.mark.parametrize("body", [
    # Amounts, not quotes. Nothing can confirm them and nothing should try.
    f"NVDA.US closed at ${_CLOSE}. A reasonable target is $240.00.",
    f"NVDA.US closed at ${_CLOSE}. Risking $5,000 gives 23 shares.",
    f"NVDA.US closed at ${_CLOSE}. Portfolio value is $128,400.",
    # Observed values, written the several ways a report writes them.
    f"NVDA.US closed at ${_CLOSE}, trailing stop ${_STOP}.",
    f"Entry: ${_CLOSE} on NVDA.US.",
    f"Buy NVDA.US at ${_CLOSE}.",
])
def test_a_true_or_notional_figure_is_left_alone(body):
    result = _validate(body)
    assert result.valid, f"a good report was rejected: {body} -> {result.issues}"


def test_a_full_report_of_true_values_passes_intact():
    """The end the operator actually cares about: a real report, with tables,
    prose and a stop, survives the gate rather than becoming a range list."""
    result = _validate(
        "## Calls\n\n"
        "### Information Technology\n\n"
        "| Symbol | Action | Trailing Stop |\n"
        "| :--- | :--- | :--- |\n"
        f"| **NVDA.US** | SHORT | ${_STOP} |\n\n"
        f"NVDA.US closed at ${_CLOSE}, which is below its trailing stop.\n"
        f"Consider reviewing your stop-loss around ${_STOP}."
    )
    assert result.valid, result.issues


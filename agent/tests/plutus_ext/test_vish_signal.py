"""The distinction this tool exists to make: a flip bar is not a continuation.

The scan used to report the strategy's direction from MACD/SMA/RSI, because
nothing could run the strategy. Those are continuous conditions -- always
readable, never "fresh" -- so every call came out looking like a new signal
regardless of when the trend actually turned. These tests pin the two facts
the narration could not produce: `signal` is non-null ONLY on the bar that
flipped, and `state` is what the strategy carries between flips.

Synthetic candles, no network: the point is the run bookkeeping, not the
trailing-stop arithmetic (hand-verified in test_ut_bot_core.py).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.plutus_ext.ut_bot_core import ut_bot_signal
from src.plutus_ext.vish_signal import VishSignalTool, _describe_run

ATR_PERIOD = 3


def _candles(closes: list[float]) -> pd.DataFrame:
    """A frame whose highs/lows hug the close, so the stop tracks price closely."""
    index = pd.date_range("2026-01-01", periods=len(closes), freq="D")
    return pd.DataFrame(
        {
            "open": closes,
            "high": [c + 1.0 for c in closes],
            "low": [c - 1.0 for c in closes],
            "close": closes,
        },
        index=index,
    )


# A sustained fall, then a sustained rise: enough to flip short and back long.
_TREND = [100, 98, 96, 94, 92, 90, 88, 86, 84, 82, 84, 88, 93, 99, 106, 114]


def _scored(closes: list[float] = _TREND) -> pd.DataFrame:
    return ut_bot_signal(_candles(closes), key_value=1.0, atr_period=ATR_PERIOD)


def test_signal_is_non_null_only_on_the_bar_that_flipped():
    scored = _scored()
    flip_bars = scored[scored["signal"].notna()]
    assert not flip_bars.empty, "fixture never flips; it cannot test flips"

    # Every flip bar changes the carried position; no flip bar repeats the
    # position of the bar before it. That is what makes it a flip.
    for timestamp in flip_bars.index:
        position = scored.index.get_loc(timestamp)
        if position == 0:
            continue
        assert scored["position"].iloc[position] != scored["position"].iloc[position - 1]


def test_state_carries_between_flips_but_is_not_reported_as_fresh():
    scored = _scored()
    flip_bars = scored[scored["signal"].notna()]
    last_flip = flip_bars.index[-1]
    assert last_flip != scored.index[-1], "fixture flips on the final bar; pick another"

    described = _describe_run(scored)
    assert described["is_fresh_flip"] is False
    assert described["signal"] is None
    assert described["state"] in {"long", "short"}
    assert described["run_started"] == str(last_flip.date())


def test_bars_in_state_counts_the_flip_bar_itself():
    """A same-day flip is 1 bar of history, not 0 -- an off-by-one here would
    make a brand-new signal read as if it had already been running."""
    scored = _scored()
    described = _describe_run(scored)
    flip_index = scored.index.get_loc(pd.Timestamp(described["run_started"]))
    assert described["bars_in_state"] == len(scored) - flip_index


def test_a_flip_on_the_final_bar_reports_fresh():
    scored = _scored()
    flip_bars = scored[scored["signal"].notna()]
    # Truncate the series at its last flip so that flip IS the final bar.
    truncated = scored.loc[: flip_bars.index[-1]]
    described = _describe_run(truncated)
    assert described["is_fresh_flip"] is True
    assert described["signal"] in {"buy", "sell"}
    assert described["bars_in_state"] == 1


def test_an_unresolvable_ticker_is_reported_not_raised(monkeypatch):
    """A dead symbol must land in `unresolved` -- a scan that crashes on one
    bad ticker reports nothing about the other fifteen."""
    import src.plutus_ext.vish_signal as module

    monkeypatch.setattr(
        module, "fetch_market_data", lambda **_: pytest.fail("should not be reached")
    )
    monkeypatch.setattr(
        module, "_load_candles", lambda *a, **k: (_ for _ in ()).throw(ValueError("no candles"))
    )
    import json

    result = json.loads(VishSignalTool().execute(tickers=["NOPE.US"], end_date="2026-08-20"))
    assert result["signals"] == []
    assert "no candles" in result["unresolved"]["NOPE.US"]


def test_tool_is_discoverable_by_the_registry():
    """src/tools/ is pkgutil-scanned; without the shim the tool does not exist
    to the agent -- which is the failure that started all of this."""
    from src.agent.tools import BaseTool

    import src.tools  # noqa: F401  (triggers the scan)

    names = {cls.name for cls in BaseTool.__subclasses__() if getattr(cls, "name", None)}
    assert "vish_signal" in names


def test_heikin_ashi_is_the_default_and_raw_is_opt_in(monkeypatch):
    """The operator reads this strategy off a Heikin-Ashi chart, so a caller
    that says nothing must get Heikin-Ashi -- not raw, and not both."""
    import src.plutus_ext.vish_signal as module

    seen: list[str] = []
    real = module.to_heikin_ashi

    def spy(frame):
        seen.append("smoothed")
        return real(frame)

    monkeypatch.setattr(module, "_load_candles", lambda *a, **k: _candles(_TREND))
    monkeypatch.setattr(module, "to_heikin_ashi", spy)

    default = module.evaluate("X.US", start_date="2026-01-01", end_date="2026-01-16")
    assert default["candles"] == "heikin_ashi"
    assert seen == ["smoothed"]

    raw = module.evaluate("X.US", start_date="2026-01-01", end_date="2026-01-16", candles="raw")
    assert raw["candles"] == "raw"
    assert seen == ["smoothed"], "raw must not run the Heikin-Ashi transform"


def test_an_unknown_candle_type_is_rejected_not_silently_defaulted():
    import src.plutus_ext.vish_signal as module

    with pytest.raises(ValueError, match="heikin_ashi"):
        module.evaluate("X.US", start_date="2026-01-01", end_date="2026-01-16", candles="renko")


def test_a_bare_ticker_falls_back_to_the_us_listing(monkeypatch):
    """The model writes NVDA; the loader keys on NVDA.US. Unsuffixed, "auto"
    routes down the A-share fallback chain, every provider misses, and a name
    with a perfectly good quote comes back as "no candles returned" -- which
    reached a live answer as "Not retrieved" for both the state and the stop."""
    import src.plutus_ext.vish_signal as module

    asked: list[str] = []

    def fake_fetch(*, codes, **_kwargs):
        asked.append(codes[0])
        if codes[0] != "NVDA.US":
            return {}
        frame = _candles(_TREND).reset_index(names="trade_date")
        return {"NVDA.US": frame.to_dict("records")}

    monkeypatch.setattr(module, "fetch_market_data", fake_fetch)
    result = module.evaluate("NVDA", start_date="2026-01-01", end_date="2026-01-16")
    assert asked == ["NVDA", "NVDA.US"], asked
    assert result["state"] in {"long", "short", "flat"}


def test_an_already_suffixed_ticker_is_not_guessed_at(monkeypatch):
    """A code that names its venue is taken at its word -- appending .US to a
    Hong Kong or crypto code would fetch a different instrument."""
    import src.plutus_ext.vish_signal as module

    assert module._candidate_codes("700.HK") == ["700.HK"]
    assert module._candidate_codes("600519.SH") == ["600519.SH"]


def test_a_hyphenated_class_share_still_gets_the_us_fallback():
    """A hyphen is not a venue marker. Treating it as one lost BRK-B -- and
    BF-B, BRK-A and every other class share with it -- to a crypto-pair
    heuristic. The as-written spelling is tried first either way, so a pair
    that resolves on its own never reaches the suffixed variant."""
    import src.plutus_ext.vish_signal as module

    assert module._candidate_codes("BRK-B") == ["BRK-B", "BRK-B.US"]
    assert module._candidate_codes("BTC-USDT")[0] == "BTC-USDT"
    # A dot is a venue marker only when what follows it IS a venue.
    assert module._candidate_codes("BRK.B") == ["BRK.B", "BRK.B.US"]
    assert module._candidate_codes("AAPL.US") == ["AAPL.US"]


def test_a_string_of_tickers_is_not_iterated_character_by_character():
    """"NVDA.US" used to become seven lookups -- N, V, D, A, ., U, S -- each
    failing, and the failure reading like a data outage."""
    import json

    import src.plutus_ext.vish_signal as module

    seen: list[list[str]] = []
    original = module._load_candles

    def spy(ticker, *a, **k):
        seen.append(ticker)
        raise ValueError("stop here")

    module._load_candles = spy
    try:
        json.loads(VishSignalTool().execute(tickers="NVDA.US", end_date="2026-08-20"))
    finally:
        module._load_candles = original
    assert seen == ["NVDA.US"], seen


def test_both_spellings_of_a_class_share_map_to_one_yahoo_ticker():
    """BRK.B and BRK-B are one instrument. When only one spelling resolved,
    the other fell through to a different provider and came back with a
    different price and the OPPOSITE signal -- BF.B short at 27.995 against
    BF-B long at 28.24. Two answers for one stock is worse than no answer."""
    from backtest.loaders.yahoo_client import map_symbol
    from backtest.loaders.yfinance_loader import _to_yfinance_symbol

    for mapper in (map_symbol, _to_yfinance_symbol):
        assert mapper("BRK.B.US") == mapper("BRK-B.US") == "BRK-B"
        assert mapper("BF.B.US") == mapper("BF-B.US") == "BF-B"
        # Plain tickers and other venues are untouched.
        assert mapper("AAPL.US") == "AAPL"
        assert mapper("TD.TO") == "TD.TO"


def test_us_routing_accepts_a_hyphenated_ticker():
    """The routing pattern was letters-only, so every class share fell past
    the US rule to the tushare default -- i.e. to China-market loaders."""
    from src.market_data import detect_source

    assert detect_source("BRK-B.US") == "yahoo"
    assert detect_source("BF-B.US") == "yahoo"
    assert detect_source("AAPL.US") == "yahoo"
    assert detect_source("700.HK") == "tencent"
    assert detect_source("BTC-USDT") == "okx"


# ---------------------------------------------------------------------------
# The forming-bar problem. This is the one that produced opposite signals
# minutes apart, both reported as settled.
# ---------------------------------------------------------------------------


def test_a_bar_from_todays_open_session_is_still_forming():
    now = pd.Timestamp("2026-08-20 11:30", tz="America/New_York")
    from src.plutus_ext.vish_signal import _bar_is_still_forming

    assert _bar_is_still_forming(pd.Timestamp("2026-08-20"), now) is True


def test_a_bar_is_settled_after_the_close_and_on_any_earlier_day():
    from src.plutus_ext.vish_signal import _bar_is_still_forming

    after_close = pd.Timestamp("2026-08-20 16:30", tz="America/New_York")
    during = pd.Timestamp("2026-08-20 11:30", tz="America/New_York")
    assert _bar_is_still_forming(pd.Timestamp("2026-08-20"), after_close) is False
    assert _bar_is_still_forming(pd.Timestamp("2026-08-19"), during) is False


def test_the_reported_state_ignores_the_forming_bar(monkeypatch):
    """NVDA's live bar drifted 216.47 -> 217.82 across one session while its
    trailing stop sat at 217.71. Runs minutes apart reported "SHORT, fresh flip
    today" and "LONG since Aug 3" -- both faithfully, both as settled. The
    state must come from the last COMPLETED session."""
    import src.plutus_ext.vish_signal as module

    # A clean uptrend, then a final bar that dives through the stop.
    closes = _TREND + [70.0]
    frame = _candles(closes)
    monkeypatch.setattr(module, "_load_candles", lambda *a, **k: frame)
    monkeypatch.setattr(module, "_bar_is_still_forming", lambda *a, **k: True)

    result = module.evaluate("X.US", start_date="2026-01-01", end_date="2026-01-17",
                             candles="raw", atr_period=ATR_PERIOD)
    settled_without_last = ut_bot_signal(frame.iloc[:-1], key_value=1.0, atr_period=ATR_PERIOD)
    expected = {1: "long", -1: "short", 0: "flat"}[int(settled_without_last.iloc[-1]["position"])]

    assert result["bar_still_forming"] is True
    assert result["state"] == expected, "the forming bar decided the reported state"


def test_an_unconfirmed_crossover_is_reported_but_never_as_the_state(monkeypatch):
    """Today's quote is information, not a decision. It has to be visible --
    hiding it would be its own dishonesty -- but labelled."""
    import src.plutus_ext.vish_signal as module

    frame = _candles(_TREND + [70.0])
    monkeypatch.setattr(module, "_load_candles", lambda *a, **k: frame)
    monkeypatch.setattr(module, "_bar_is_still_forming", lambda *a, **k: True)

    result = module.evaluate("X.US", start_date="2026-01-01", end_date="2026-01-17",
                             candles="raw", atr_period=ATR_PERIOD)
    intraday = result["intraday"]
    assert intraday["would_flip"] is True
    assert intraday["state_if_session_closed_now"] != result["state"]
    assert "UNCONFIRMED" in intraday["note"]


def test_a_settled_bar_carries_no_intraday_block(monkeypatch):
    """After the close there is nothing provisional to caveat."""
    import src.plutus_ext.vish_signal as module

    monkeypatch.setattr(module, "_load_candles", lambda *a, **k: _candles(_TREND))
    monkeypatch.setattr(module, "_bar_is_still_forming", lambda *a, **k: False)

    result = module.evaluate("X.US", start_date="2026-01-01", end_date="2026-01-16",
                             candles="raw", atr_period=ATR_PERIOD)
    assert result["bar_still_forming"] is False
    assert "intraday" not in result


def test_headline_states_the_side_without_requiring_inference():
    """JPM came back LONG -- a 53-bar run -- with a settled close just under
    its stop, and the model reported SHORT: it reasoned "price below stop"
    instead of reading `state`. Price on the wrong side of the stop mid-run is
    normal and is not a flip. The sentence says so outright."""
    from src.plutus_ext.vish_signal import _headline

    settled = {
        "state": "long", "run_started": "2026-06-04", "bars_in_state": 53,
        "close": 359.74, "trailing_stop": 360.64, "is_fresh_flip": False,
    }
    line = _headline("JPM", settled, forming=True)
    assert line.startswith("JPM: LONG since 2026-06-04 (53 bars)")
    assert "NOT a flip" in line
    assert "continuation" in line


def test_headline_calls_a_fresh_flip_a_fresh_flip():
    from src.plutus_ext.vish_signal import _headline

    line = _headline("X.US", {
        "state": "short", "run_started": "2026-08-20", "bars_in_state": 1,
        "close": 90.0, "trailing_stop": 95.0, "is_fresh_flip": True,
    }, forming=False)
    assert "FRESH FLIP" in line
    assert "still open" not in line, "a settled bar needs no open-session caveat"


def test_headline_does_not_warn_when_price_sits_the_expected_side():
    from src.plutus_ext.vish_signal import _headline

    line = _headline("X.US", {
        "state": "long", "run_started": "2026-08-01", "bars_in_state": 9,
        "close": 110.0, "trailing_stop": 100.0, "is_fresh_flip": False,
    }, forming=False)
    assert "NOT a flip" not in line


def test_real_prices_travel_beside_the_heikin_ashi_ones(monkeypatch):
    """The strategy runs on Heikin-Ashi, so its close and stop are a smoothed
    (o+h+l+c)/4 average that never traded -- measured 1.16% from AAPL's real
    close and up to 2.91% on NVDA. Reporting only those hands the operator a
    level to act on that no exchange will print."""
    import src.plutus_ext.vish_signal as module

    monkeypatch.setattr(module, "_load_candles", lambda *a, **k: _candles(_TREND))
    result = module.evaluate("X.US", start_date="2026-01-01", end_date="2026-01-16")
    assert "real_close" in result
    assert "price_basis" in result and "Heikin-Ashi" in result["price_basis"]
    assert result["real_close"] == _TREND[-1], "real_close is not the actual close"


def test_a_stale_feed_is_flagged_in_the_headline(monkeypatch):
    """The forming check only ever fired for TODAY's open session, so a feed
    frozen five sessions back was reported as a settled call -- and in the
    reproduction it said LONG when the live answer was SHORT."""
    import pandas as pd

    import src.plutus_ext.vish_signal as module

    stale = module._staleness(
        pd.Timestamp("2026-08-13"), now=pd.Timestamp("2026-08-20 09:00", tz="America/New_York")
    )
    assert stale and stale["sessions_behind"] == 5
    assert "STALE DATA" in stale["warning"]


def test_a_weekend_gap_is_not_mistaken_for_a_stale_feed(monkeypatch):
    import pandas as pd

    import src.plutus_ext.vish_signal as module

    assert module._staleness(
        pd.Timestamp("2026-08-14"), now=pd.Timestamp("2026-08-17 09:00", tz="America/New_York")
    ) is None


def test_a_nan_bar_is_dropped_rather_than_flipping_the_stop(monkeypatch):
    """Every comparison against NaN is False, so control fell to the
    short-side branch and the stop crossed to the wrong side of the market
    permanently -- no signal emitted, no error raised."""
    import numpy as np

    import src.plutus_ext.vish_signal as module

    frame = _candles(_TREND)
    frame.iloc[5, frame.columns.get_loc("close")] = np.nan
    monkeypatch.setattr(module, "_load_candles", module._load_candles)

    rows = frame.reset_index(names="trade_date").to_dict("records")
    monkeypatch.setattr(module, "fetch_market_data", lambda **_: {"X.US": rows})
    cleaned = module._load_candles("X.US", "2026-01-01", "2026-01-16")
    assert len(cleaned) == len(frame) - 1
    assert cleaned.notna().all().all()


def test_a_feed_with_no_usable_bars_raises_instead_of_reporting_flat(monkeypatch):
    """A leading NaN propagates through the Heikin-Ashi recursion forever, so
    the ticker came back all-NaN, was reported "flat" with a NaN stop, and
    left `unresolved` EMPTY -- an invisible failure that also emitted bare NaN
    into the JSON payload."""
    import numpy as np

    import src.plutus_ext.vish_signal as module

    frame = _candles(_TREND)
    frame.loc[:, :] = np.nan
    rows = frame.reset_index(names="trade_date").to_dict("records")
    monkeypatch.setattr(module, "fetch_market_data", lambda **_: {"X.US": rows})
    with pytest.raises(ValueError, match="no usable bars"):
        module._load_candles("X.US", "2026-01-01", "2026-01-16")


def test_descending_candles_are_sorted_before_scoring(monkeypatch):
    """Nothing guaranteed order. A descending feed produced a confident,
    self-contradicting answer whose run_started was LATER than its as_of."""
    import src.plutus_ext.vish_signal as module

    frame = _candles(_TREND).iloc[::-1]
    rows = frame.reset_index(names="trade_date").to_dict("records")
    monkeypatch.setattr(module, "fetch_market_data", lambda **_: {"X.US": rows})
    cleaned = module._load_candles("X.US", "2026-01-01", "2026-01-16")
    assert cleaned.index.is_monotonic_increasing
    assert cleaned["close"].iloc[-1] == _TREND[-1]


# --- Support / resistance context ------------------------------------------
#
# These levels are the one thing in the payload the strategy itself cannot
# see, so they are also the easiest to get subtly wrong: `support_resistance`
# ranks clusters by pivot COUNT, not by price, and returns "support" and
# "resistance" as two separate lists whose members can sit on either side of
# today's spot. Side has to be decided against spot.


def _zigzag(n: int = 140, low: float = 100.0, high: float = 140.0) -> pd.DataFrame:
    """Oscillating closes, so peak/valley detection has real pivots to find."""
    import math

    closes = [low + (high - low) * (0.5 + 0.5 * math.sin(i / 7.0)) for i in range(n)]
    return _candles(closes)


def test_levels_pick_the_nearest_pivot_on_each_side_of_spot():
    from src.plutus_ext.vish_signal import _nearby_levels

    frame = _zigzag()
    spot = float(frame["close"].iloc[-1])
    levels = _nearby_levels(frame, spot)
    assert levels is not None
    if "support" in levels:
        assert levels["support"] < spot, "support must sit below spot"
        assert levels["to_support_pct"] >= 0
    if "resistance" in levels:
        assert levels["resistance"] > spot, "resistance must sit above spot"
        assert levels["to_resistance_pct"] >= 0


def test_a_level_on_the_wrong_side_of_spot_is_reclassified_not_mislabelled():
    """A "support" cluster above spot is a broken level, not support.

    `support_resistance` labels a cluster by whether it formed at a valley or
    a peak, which says nothing about where price is now. Reading the labels
    literally would report support ABOVE the close -- and an operator reading
    "support 240" under a close of 210 is being handed a floor that is really
    a ceiling.
    """
    from src.plutus_ext.vish_signal import _nearby_levels

    frame = _zigzag()
    # Price collapses far below every pivot the window formed, so every level
    # -- valleys included -- now sits overhead.
    frame.loc[frame.index[-1], ["open", "high", "low", "close"]] = 50.0
    levels = _nearby_levels(frame, 50.0)
    if levels is not None:
        assert "support" not in levels, "nothing sits below spot, so there is no support"
        assert levels["resistance"] > 50.0


def test_levels_are_absent_rather_than_invented_on_a_short_window():
    from src.plutus_ext.vish_signal import _nearby_levels

    assert _nearby_levels(_candles([100.0] * 10), 100.0) is None


def test_levels_are_computed_on_real_closes_not_heikin_ashi(monkeypatch):
    """The Heikin-Ashi series never traded, so a level from it is unusable.

    Asserted as wiring rather than as a numeric difference: on a smooth
    series the smoothing moves the pivots too little to shift a clustered
    level at all, so "the two disagree" is a property of the input's noise,
    not of the code. What must always hold is which frame is handed over.
    """
    import src.plutus_ext.vish_signal as module

    raw = _zigzag()
    received: list[pd.DataFrame] = []

    def spy(frame, real_close):
        received.append(frame)
        return {"support": 1.0}

    monkeypatch.setattr(module, "_load_candles", lambda *a, **k: raw)
    monkeypatch.setattr(module, "_nearby_levels", spy)
    module.evaluate("X.US", start_date="2026-01-01", end_date="2026-08-01")

    assert len(received) == 1
    # The Heikin-Ashi close is (o+h+l+c)/4 and differs from the raw close on
    # essentially every bar, so equality here is a positive identification of
    # the raw frame rather than an absence of evidence.
    pd.testing.assert_series_equal(received[0]["close"], raw["close"])


def test_a_level_that_rounds_onto_the_close_is_dropped_not_reported_as_zero():
    """Rounding runs after the side test, so a level a hair below spot can
    round onto it. Observed live: APA came back "support 44.39" against a
    close of 44.39 — 0.00% away, which is the close wearing a level's name."""
    from src.plutus_ext.vish_signal import _nearby_levels

    frame = _zigzag()
    spot = float(frame["close"].iloc[-1])
    levels = _nearby_levels(frame, spot)
    if levels is None:
        return
    assert levels.get("to_support_pct", 1) != 0.0
    assert levels.get("to_resistance_pct", 1) != 0.0
    if "support" in levels:
        assert levels["support"] < spot
    if "resistance" in levels:
        assert levels["resistance"] > spot


# --- ATR method ------------------------------------------------------------
#
# The strategy names itself after a charted preset, so its volatility input
# has to be the one the chart computes: Pine's `ta.atr()` is Wilder's RMA,
# not a rolling mean. These pin the definition rather than a golden number.


def test_atr_default_is_wilder_rma_not_a_rolling_mean():
    from src.plutus_ext.ut_bot_core import compute_atr, compute_true_range

    frame = _zigzag()
    period = 10
    wilder = compute_atr(frame, period)
    sma = compute_atr(frame, period, method="sma")

    tr = compute_true_range(frame).to_numpy()
    # Seed bar is identical by construction: RMA is seeded with the SMA.
    assert wilder.iloc[period - 1] == pytest.approx(float(np.nanmean(tr[:period])))
    assert sma.iloc[period - 1] == pytest.approx(wilder.iloc[period - 1])

    # Every later bar follows the recurrence (prev*(n-1) + tr) / n.
    for i in range(period, len(frame)):
        expected = (wilder.iloc[i - 1] * (period - 1) + tr[i]) / period
        assert wilder.iloc[i] == pytest.approx(expected)

    # And the two methods genuinely differ once past the seed, so a silent
    # revert to the rolling mean cannot pass this test.
    assert not np.allclose(
        wilder.iloc[period:].to_numpy(), sma.iloc[period:].to_numpy(), equal_nan=True
    )


def test_atr_rejects_an_unknown_method_rather_than_defaulting():
    from src.plutus_ext.ut_bot_core import compute_atr

    with pytest.raises(ValueError, match="wilder"):
        compute_atr(_zigzag(), 10, method="ema")


def test_atr_is_all_nan_when_there_are_fewer_bars_than_the_period():
    from src.plutus_ext.ut_bot_core import compute_atr

    short = _candles([100.0, 101.0, 102.0])
    assert compute_atr(short, 10).isna().all()


def test_levels_read_resistance_from_highs_and_support_from_lows():
    """A level is where price was REJECTED, and the rejection is the wick.

    Reading both sides off the close understates every extreme and drags the
    levels toward spot — NVDA's close-derived "support" sat 0.11% under the
    close on 2026-08-20, which is the close wearing a level's name.
    """
    from src.plutus_ext.vish_signal import _nearby_levels

    frame = _zigzag()
    # Widen the wicks well past the closes. If either side were still computed
    # from closes, the returned levels could not reach into this territory.
    frame["high"] = frame["close"] + 8.0
    frame["low"] = frame["close"] - 8.0
    spot = float(frame["close"].iloc[-1])
    levels = _nearby_levels(frame, spot)
    assert levels is not None
    if "resistance" in levels:
        assert levels["resistance"] > spot
        assert levels["resistance"] > float(frame["close"].max()) - 8.0
    if "support" in levels:
        assert levels["support"] < spot


def test_a_run_with_no_crossover_reports_its_carried_side_not_flat():
    """`position` only leaves 0 on a crossover and the stop seeds long-side,
    so a name that never dips to its stop reported "flat" for a trend it had
    carried the whole window."""
    import numpy as np

    from src.plutus_ext.vish_signal import _describe_run

    n = 140
    up = pd.DataFrame(
        {c: np.linspace(100, 220, n) + (2 if c == "high" else (-2 if c == "low" else 0))
         for c in ("open", "high", "low", "close")},
        index=pd.bdate_range("2026-01-01", periods=n),
    )
    scored = ut_bot_signal(up, key_value=1.0, atr_period=10)
    assert scored["signal"].notna().sum() == 0, "fixture must produce no crossover"
    assert int(scored.iloc[-1]["position"]) == 0

    described = _describe_run(scored, up)
    assert described["state"] == "long", "price above its stop is a long, not flat"
    assert described["no_crossover_in_window"] is True
    # No crossover means no date to attribute an entry to.
    assert described["run_started"] is None
    assert described["is_fresh_flip"] is False

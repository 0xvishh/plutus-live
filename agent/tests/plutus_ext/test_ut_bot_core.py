"""Hand-verified regression tests for the ported UT Bot ATR trailing-stop
signal. Ported verbatim from ~/Desktop/plutus/tests/screener/test_ut_bot.py --
every value here was hand-traced and adversarially reviewed twice; do not
"fix" a failing assertion without re-deriving the trace in the comment below."""
from __future__ import annotations

import pandas as pd
import pytest

from src.plutus_ext.ut_bot_core import ut_bot_signal


def _make_df(closes):
    # H=L=C keeps True Range = |close - prev_close|, which makes the
    # trailing-stop path fully hand-computable for the test below.
    return pd.DataFrame(
        {"open": closes, "high": closes, "low": closes, "close": closes, "volume": [1000] * len(closes)}
    )


def test_ut_bot_signal_fires_buy_then_sell_on_known_series():
    # Hand-computed with key_value=1.0, atr_period=1 (so ATR == that bar's
    # True Range exactly, no rolling window to reason about):
    #   close = [100, 101, 103, 106, 102, 95]
    #   TR    = [  0,   1,   2,   3,   4,  7]   (TR[0] = high[0]-low[0] = 0)
    #   nLoss = TR (key_value=1)
    #   stop[0] = close[0] - nLoss[0] = 100
    #   stop[1]: close[1]=101 > stop[0]=100, but close[0]=100 is NOT > stop[0]=100
    #            -> falls to "close > stop" branch: stop[1] = 101 - 1 = 100
    #   stop[2]: close[2]=103 > stop[1]=100 AND close[1]=101 > stop[1]=100
    #            -> stop[2] = max(100, 103-2) = 101
    #   stop[3]: close[3]=106 > stop[2]=101 AND close[2]=103 > stop[2]=101
    #            -> stop[3] = max(101, 106-3) = 103
    #   stop[4]: close[4]=102 not > stop[3]=103; close[4] < stop[3] but
    #            close[3]=106 is NOT < stop[3]=103 -> falls to else branch
    #            -> stop[4] = 102 + 4 = 106
    #   stop[5]: close[5]=95 < stop[4]=106 AND close[4]=102 < stop[4]=106
    #            -> stop[5] = min(106, 95+7) = 102
    # trailing_stop = [100, 100, 101, 103, 106, 102]
    # crossover buy at i=1 (100<=100 then 101>100), sell at i=4 (106>=103 then 102<106)
    closes = [100, 101, 103, 106, 102, 95]
    df = _make_df(closes)

    result = ut_bot_signal(df, key_value=1.0, atr_period=1)

    assert result["trailing_stop"].tolist() == [100.0, 100.0, 101.0, 103.0, 106.0, 102.0]
    assert result["signal"].tolist() == [None, "buy", None, None, "sell", None]
    assert result["position"].tolist() == [0, 1, 1, 1, -1, -1]


def test_ut_bot_signal_raises_on_insufficient_data():
    df = _make_df([100, 101])
    with pytest.raises(ValueError):
        ut_bot_signal(df, atr_period=10)


def test_ut_bot_signal_preserves_values_on_a_datetime_index():
    # Regression test for a real bug: an earlier version assigned the signal
    # column via pd.Series(signal, dtype=object) with no explicit index,
    # which silently upcast every value to NaN when the target DataFrame had
    # a real DatetimeIndex. A RangeIndex-only test suite cannot catch this
    # class of bug, since broken and working code produce identical output
    # when the index already happens to be a RangeIndex -- this test uses a
    # real DatetimeIndex specifically to close that gap.
    dates = pd.bdate_range("2026-01-01", periods=6)
    closes = [100, 101, 103, 106, 102, 95]
    df = pd.DataFrame(
        {"open": closes, "high": closes, "low": closes, "close": closes, "volume": [1000] * 6},
        index=dates,
    )

    result = ut_bot_signal(df, key_value=1.0, atr_period=1)

    assert result["trailing_stop"].tolist() == [100.0, 100.0, 101.0, 103.0, 106.0, 102.0]
    assert result["signal"].tolist() == [None, "buy", None, None, "sell", None]
    assert result["position"].tolist() == [0, 1, 1, 1, -1, -1]

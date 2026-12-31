"""UT Bot ATR trailing-stop signal computed on Heikin-Ashi-smoothed candles.

Same trailing-stop algorithm as plutus_ut_bot (src.factors.zoo.plutus.ut_bot),
hand-verified at agent/tests/plutus_ext/test_ut_bot_core.py, but fed
Heikin-Ashi-transformed OHLC (agent/src/plutus_ext/heikin_ashi.py, hand-verified
at agent/tests/plutus_ext/test_heikin_ashi.py) instead of raw price data --
reduces whipsaws, matches a Heikin-Ashi charting style. Inlined here (not
imported) to satisfy the Alpha Zoo purity contract, same as plutus_ut_bot.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

ALPHA_ID = "plutus_ut_bot_heikin_ashi"

__alpha_meta__ = {
    "id": "plutus_ut_bot_heikin_ashi",
    "nickname": "Vish's Strategy on Heikin Ashi",
    "theme": ["momentum"],
    "formula_latex": r"\text{position}_t = \text{ATR trailing-stop crossover on Heikin-Ashi OHLC}",
    "columns_required": ["open", "high", "low", "close"],
    "extras_required": [],
    "requires_sector": False,
    "universe": ["equity_us"],
    "frequency": ["1D"],
    "decay_horizon": 10,
    "min_warmup_bars": 10,
    "notes": (
        "key_value=2.0, atr_period=10 (defaults, same as plutus_ut_bot). Input "
        "OHLC is Heikin-Ashi-transformed before the trailing-stop algorithm "
        "runs. +1 long / -1 short / 0 flat once warmed up; NaN before the "
        "10-bar ATR window is satisfied."
    ),
}


def compute(panel: dict) -> pd.DataFrame:
    """Apply Heikin-Ashi UT Bot per-ticker across the wide panel."""

    def to_heikin_ashi_inner(df: pd.DataFrame) -> pd.DataFrame:
        open_arr = df["open"].to_numpy()
        high_arr = df["high"].to_numpy()
        low_arr = df["low"].to_numpy()
        close_arr = df["close"].to_numpy()
        n = len(df)

        ha_close = (open_arr + high_arr + low_arr + close_arr) / 4.0
        ha_open = np.empty(n)
        ha_open[0] = (open_arr[0] + close_arr[0]) / 2.0
        for i in range(1, n):
            ha_open[i] = (ha_open[i - 1] + ha_close[i - 1]) / 2.0

        ha_high = np.maximum(high_arr, np.maximum(ha_open, ha_close))
        ha_low = np.minimum(low_arr, np.minimum(ha_open, ha_close))

        return pd.DataFrame({"high": ha_high, "low": ha_low, "close": ha_close}, index=df.index)

    def compute_true_range(df: pd.DataFrame) -> pd.Series:
        high, low, close_col = df["high"], df["low"], df["close"]
        prev_close = close_col.shift(1)
        tr = pd.concat(
            [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
        ).max(axis=1)
        return tr

    def compute_atr(df: pd.DataFrame, period: int) -> pd.Series:
        tr = compute_true_range(df)
        return tr.rolling(window=period, min_periods=period).mean()

    def ut_bot_signal_inner(df: pd.DataFrame, key_value: float = 2.0, atr_period: int = 10) -> pd.DataFrame:
        if len(df) < atr_period:
            raise ValueError(f"need at least {atr_period} bars, got {len(df)}")

        atr = compute_atr(df, atr_period)
        n_loss = (key_value * atr).to_numpy()
        close_arr = df["close"].to_numpy()

        trailing_stop = np.full(len(df), np.nan)
        first_valid = atr_period - 1
        trailing_stop[first_valid] = close_arr[first_valid] - n_loss[first_valid]

        for i in range(first_valid + 1, len(df)):
            prev_stop = trailing_stop[i - 1]
            prev_close = close_arr[i - 1]
            cur_close = close_arr[i]
            cur_loss = n_loss[i]
            if cur_close > prev_stop and prev_close > prev_stop:
                trailing_stop[i] = max(prev_stop, cur_close - cur_loss)
            elif cur_close < prev_stop and prev_close < prev_stop:
                trailing_stop[i] = min(prev_stop, cur_close + cur_loss)
            elif cur_close > prev_stop:
                trailing_stop[i] = cur_close - cur_loss
            else:
                trailing_stop[i] = cur_close + cur_loss

        signal = np.full(len(df), None, dtype=object)
        for i in range(first_valid + 1, len(df)):
            prev_close, cur_close = close_arr[i - 1], close_arr[i]
            prev_stop, cur_stop = trailing_stop[i - 1], trailing_stop[i]
            if prev_close <= prev_stop and cur_close > cur_stop:
                signal[i] = "buy"
            elif prev_close >= prev_stop and cur_close < cur_stop:
                signal[i] = "sell"

        position = np.zeros(len(df), dtype=int)
        for i in range(first_valid + 1, len(df)):
            if signal[i] == "buy":
                position[i] = 1
            elif signal[i] == "sell":
                position[i] = -1
            else:
                position[i] = position[i - 1]

        out = df.copy()
        out["atr"] = atr
        out["trailing_stop"] = trailing_stop
        out["signal"] = pd.Series(signal, index=df.index, dtype=object)
        out["position"] = position
        return out

    key_value = 2.0
    atr_period = 10

    open_, high, low, close = panel["open"], panel["high"], panel["low"], panel["close"]
    out = pd.DataFrame(np.nan, index=close.index, columns=close.columns, dtype=float)
    for ticker in close.columns:
        ticker_df = pd.DataFrame(
            {
                "open": open_[ticker],
                "high": high[ticker],
                "low": low[ticker],
                "close": close[ticker],
            },
            index=close.index,
        )
        ha_df = to_heikin_ashi_inner(ticker_df)
        try:
            result = ut_bot_signal_inner(ha_df, key_value=key_value, atr_period=atr_period)
        except ValueError:
            continue  # too few bars for this ticker -- stays NaN
        warm = result["atr"].notna()
        out.loc[warm, ticker] = result.loc[warm, "position"].astype(float)
    return out

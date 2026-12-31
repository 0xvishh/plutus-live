"""UT Bot ATR trailing-stop signal, registered as an Alpha Zoo factor.

Wraps ut_bot_signal logic (hand-verified in src.plutus_ext.ut_bot_core) per-ticker
across a wide panel. Inlined here to satisfy the Alpha Zoo purity contract.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

ALPHA_ID = "plutus_ut_bot"

__alpha_meta__ = {
    "id": "plutus_ut_bot",
    "nickname": "Vish's Strategy (ATR Trailing Stop)",
    "theme": ["momentum"],
    "formula_latex": r"\text{position}_t = \text{sign of the last close/trailing-stop crossover}",
    "columns_required": ["high", "low", "close"],
    "extras_required": [],
    "requires_sector": False,
    "universe": ["equity_us"],
    "frequency": ["1D"],
    "decay_horizon": 10,
    "min_warmup_bars": 10,
    "notes": (
        "key_value=2.0, atr_period=10 (defaults). +1 long / -1 short / 0 flat "
        "once warmed up; NaN before the 10-bar ATR window is satisfied."
    ),
}


def compute(panel: dict) -> pd.DataFrame:
    """Apply UT Bot per-ticker across the wide panel.

    Returns position (-1.0/0.0/1.0), NaN for rows before that ticker's ATR
    warmup completes (registry NaN-in-warmup convention).
    """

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

    high, low, close = panel["high"], panel["low"], panel["close"]
    out = pd.DataFrame(np.nan, index=close.index, columns=close.columns, dtype=float)
    for ticker in close.columns:
        ticker_df = pd.DataFrame(
            {"high": high[ticker], "low": low[ticker], "close": close[ticker]},
            index=close.index,
        )
        try:
            result = ut_bot_signal_inner(ticker_df, key_value=key_value, atr_period=atr_period)
        except ValueError:
            continue  # too few bars for this ticker -- stays NaN
        warm = result["atr"].notna()
        out.loc[warm, ticker] = result.loc[warm, "position"].astype(float)
    return out

"""Heikin Ashi candle transform -- smooths OHLC to reduce noise/whipsaws.

Standard formula: each HA candle is derived from the current raw bar and the
PREVIOUS HA candle, so this is intentionally sequential/causal (ha_open[i]
depends on ha_open[i-1]), not something a single vectorized expression can
produce -- the loop below IS the correct implementation, not a missed
optimization.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def to_heikin_ashi(df: pd.DataFrame) -> pd.DataFrame:
    """Convert a raw OHLC DataFrame (open/high/low/close columns) to Heikin Ashi.

    Returns a new DataFrame with the same index and ha_open/ha_high/ha_low/
    ha_close columns. Raises ValueError on an empty frame.
    """
    if len(df) == 0:
        raise ValueError("need at least 1 bar")

    open_ = df["open"].to_numpy()
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    n = len(df)

    ha_close = (open_ + high + low + close) / 4.0
    ha_open = np.empty(n)
    ha_open[0] = (open_[0] + close[0]) / 2.0
    for i in range(1, n):
        ha_open[i] = (ha_open[i - 1] + ha_close[i - 1]) / 2.0

    ha_high = np.maximum(high, np.maximum(ha_open, ha_close))
    ha_low = np.minimum(low, np.minimum(ha_open, ha_close))

    return pd.DataFrame(
        {"ha_open": ha_open, "ha_high": ha_high, "ha_low": ha_low, "ha_close": ha_close},
        index=df.index,
    )

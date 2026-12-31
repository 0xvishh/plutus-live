import numpy as np
import pandas as pd


def compute_true_range(df: pd.DataFrame) -> pd.Series:
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)
    return tr


def compute_atr(df: pd.DataFrame, period: int, method: str = "wilder") -> pd.Series:
    """Average true range.

    ``method="wilder"`` is Wilder's RMA, which is what Pine's ``ta.atr()``
    computes and therefore what the charted UT Bot draws. This used to be a
    simple rolling mean, and the difference is not cosmetic: both start from
    the same seed (the SMA of the first ``period`` true ranges) and then
    diverge on every later bar, because RMA keeps the whole history at a
    decaying weight while an SMA drops each value off the back of the window.

    Measured across 30 large caps on 2026-08-20, the SMA version put the
    trailing stop a mean of 0.58% (max 4.36%) away from the charted one,
    disagreed on the run's start date for 3 names, and disagreed on the
    DIRECTION outright for MSFT — the repo read long since 07-30 where the
    chart read short since 08-18. An indicator that names itself after a
    chart preset has to reproduce that chart.

    ``method="sma"`` keeps the old behaviour for reconciling against anything
    computed before this change.

    Args:
        df: Frame carrying high/low/close.
        period: ATR lookback in bars.
        method: ``"wilder"`` (default, matches TradingView) or ``"sma"``.

    Returns:
        ATR series aligned to ``df.index``, NaN until the seed bar.
    """
    tr = compute_true_range(df)
    if method == "sma":
        return tr.rolling(window=period, min_periods=period).mean()
    if method != "wilder":
        raise ValueError(f"method must be 'wilder' or 'sma', got {method!r}")

    values = tr.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) < period:
        return pd.Series(out, index=df.index)
    # Seed exactly as Pine's RMA does: SMA of the first `period` true ranges,
    # placed on bar `period - 1`, so the first ATR bar matches the SMA version
    # and only later bars diverge.
    out[period - 1] = np.nanmean(values[:period])
    for i in range(period, len(values)):
        out[i] = (out[i - 1] * (period - 1) + values[i]) / period
    return pd.Series(out, index=df.index)


def ut_bot_signal(df: pd.DataFrame, key_value: float = 2.0, atr_period: int = 10) -> pd.DataFrame:
    if len(df) < atr_period:
        raise ValueError(f"need at least {atr_period} bars, got {len(df)}")

    atr = compute_atr(df, atr_period)
    n_loss = (key_value * atr).to_numpy()
    close = df["close"].to_numpy()

    trailing_stop = np.full(len(df), np.nan)
    first_valid = atr_period - 1
    trailing_stop[first_valid] = close[first_valid] - n_loss[first_valid]

    for i in range(first_valid + 1, len(df)):
        prev_stop = trailing_stop[i - 1]
        prev_close = close[i - 1]
        cur_close = close[i]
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
        prev_close, cur_close = close[i - 1], close[i]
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

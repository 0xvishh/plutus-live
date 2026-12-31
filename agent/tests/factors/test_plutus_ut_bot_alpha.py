"""Tests for the plutus_ut_bot Alpha Zoo entry -- a thin per-ticker wrapper
around the already-hand-verified ut_bot_signal core (test_ut_bot_core.py).
This file verifies the GLUE (panel iteration, warmup masking, shape), not
the algorithm's arithmetic -- it cross-checks the wrapper's output against a
direct call to the same core function rather than re-deriving hand-traced
numbers."""
from __future__ import annotations

import pandas as pd

from src.factors.registry import AlphaMeta
from src.factors.zoo.plutus.ut_bot import __alpha_meta__, compute
from src.plutus_ext.ut_bot_core import ut_bot_signal


def _wide_panel(tickers_closes: dict[str, list[float]]) -> dict[str, pd.DataFrame]:
    n = len(next(iter(tickers_closes.values())))
    index = pd.bdate_range("2026-01-01", periods=n)
    close = pd.DataFrame(tickers_closes, index=index)
    return {"high": close.copy(), "low": close.copy(), "close": close}


def test_alpha_meta_validates_against_registry_schema():
    AlphaMeta.model_validate(__alpha_meta__)


def test_compute_matches_core_signal_after_warmup():
    closes = [100, 101, 103, 106, 102, 95, 97, 99, 108, 90, 92, 96, 101, 105, 99]
    panel = _wide_panel({"AAA": closes, "BBB": [c + 5 for c in closes]})

    out = compute(panel)

    assert list(out.columns) == ["AAA", "BBB"]
    assert out.index.equals(panel["close"].index)
    for ticker in ("AAA", "BBB"):
        ticker_df = pd.DataFrame(
            {
                "high": panel["high"][ticker],
                "low": panel["low"][ticker],
                "close": panel["close"][ticker],
            },
            index=panel["close"].index,
        )
        expected = ut_bot_signal(ticker_df, key_value=2.0, atr_period=10)
        warm = expected["atr"].notna()
        assert out.loc[warm, ticker].tolist() == expected.loc[warm, "position"].astype(float).tolist()
        assert out.loc[~warm, ticker].isna().all()


def test_compute_skips_ticker_with_too_few_bars():
    panel = _wide_panel({"SHORT": [100, 101, 99]})
    out = compute(panel)
    assert out["SHORT"].isna().all()

"""Tests for the plutus_ut_bot_heikin_ashi Alpha Zoo entry -- verifies the
GLUE (HA transform + per-ticker UT Bot application), cross-checked against
directly calling the already-hand-verified to_heikin_ashi + ut_bot_signal
core functions -- not re-deriving hand-traced numbers."""
from __future__ import annotations

import pandas as pd

from src.factors.registry import AlphaMeta
from src.factors.zoo.plutus.ut_bot_heikin_ashi import __alpha_meta__, compute
from src.plutus_ext.heikin_ashi import to_heikin_ashi
from src.plutus_ext.ut_bot_core import ut_bot_signal


def _wide_panel(tickers_ohlc: dict[str, dict[str, list[float]]]) -> dict[str, pd.DataFrame]:
    n = len(next(iter(tickers_ohlc.values()))["close"])
    index = pd.bdate_range("2026-01-01", periods=n)
    return {
        field: pd.DataFrame({ticker: ohlc[field] for ticker, ohlc in tickers_ohlc.items()}, index=index)
        for field in ("open", "high", "low", "close")
    }


def test_alpha_meta_validates_against_registry_schema():
    AlphaMeta.model_validate(__alpha_meta__)


def test_compute_matches_ha_plus_core_signal_after_warmup():
    opens = [100, 102, 106, 104, 108, 105, 103, 107, 111, 109, 106, 110, 113, 108, 112]
    highs = [105, 108, 107, 110, 112, 109, 106, 111, 114, 112, 109, 113, 116, 111, 115]
    lows = [98, 101, 103, 103, 105, 102, 100, 104, 108, 106, 103, 107, 110, 105, 109]
    closes = [102, 106, 104, 109, 106, 103, 107, 108, 110, 107, 110, 112, 108, 110, 113]

    panel = _wide_panel(
        {
            "AAA": {"open": opens, "high": highs, "low": lows, "close": closes},
            "BBB": {
                "open": [v + 5 for v in opens],
                "high": [v + 5 for v in highs],
                "low": [v + 5 for v in lows],
                "close": [v + 5 for v in closes],
            },
        }
    )

    out = compute(panel)

    assert list(out.columns) == ["AAA", "BBB"]
    assert out.index.equals(panel["close"].index)
    for ticker in ("AAA", "BBB"):
        ticker_df = pd.DataFrame(
            {
                "open": panel["open"][ticker],
                "high": panel["high"][ticker],
                "low": panel["low"][ticker],
                "close": panel["close"][ticker],
            },
            index=panel["close"].index,
        )
        ha_df = to_heikin_ashi(ticker_df)
        ha_input = pd.DataFrame(
            {"high": ha_df["ha_high"], "low": ha_df["ha_low"], "close": ha_df["ha_close"]},
            index=ticker_df.index,
        )
        expected = ut_bot_signal(ha_input, key_value=2.0, atr_period=10)
        warm = expected["atr"].notna()
        assert out.loc[warm, ticker].tolist() == expected.loc[warm, "position"].astype(float).tolist()
        assert out.loc[~warm, ticker].isna().all()


def test_compute_skips_ticker_with_too_few_bars():
    panel = _wide_panel(
        {
            "SHORT": {
                "open": [100, 101, 99],
                "high": [101, 102, 100],
                "low": [99, 100, 98],
                "close": [100, 101, 99],
            }
        }
    )
    out = compute(panel)
    assert out["SHORT"].isna().all()

"""Windows, sample sizes, and years are not price claims.

Captured from the live grounding ledger on a failing run:

    numeric_claim_conflict | Price claim 20   conflicts with observed OHLC 189.8-236.54
    numeric_claim_conflict | Price claim 2026 conflicts with observed OHLC 189.8-236.54

20 is the lookback in "20-day realized volatility"; 2026 is the year. Both
were compared against the OHLC range, both "conflicted", and the gate
rejected three consecutive drafts and shipped the fail-closed fallback. The
user asked for volatility and got a refusal.
"""
from __future__ import annotations

import pytest

from src.agent.grounding import GroundingLedger

extract = GroundingLedger._numbers_without_dates_or_percent


@pytest.mark.parametrize(
    "text,expected",
    [
        ("the 20-day realized volatility closed at 302.83", [302.83]),
        ("annualized over 252 trading days; close 236.54", [236.54]),
        ("21 sessions of data, closing price 189.8", [189.8]),
        ("N = 20 observations, df = 19, close price 189.8", [189.8]),
        ("in 2026 the closing price hit 344.57", [344.57]),
        ("as of 2026-08-20 the close price was 316.46", [316.46]),
    ],
    ids=["window", "annualization", "sessions", "sample-size", "bare-year", "iso-date"],
)
def test_non_price_numbers_are_not_extracted(text, expected):
    assert extract(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("closing price 317.30", [317.30]),
        ("close 12.5 and open 13.75", [12.5, 13.75]),
        ("the high was 344.57 and the low 289.20", [344.57, 289.20]),
    ],
    ids=["single", "pair", "high-low"],
)
def test_real_prices_are_still_extracted(text, expected):
    """The masks must not become a hole that lets a wrong price through."""
    assert extract(text) == expected


# ---------------------------------------------------------------------------
# Captured verbatim from the production grounding ledger. Each of these was
# rejected as a price conflicting with an OHLC range of 189.8-236.54; none is
# a price. The gate ate three drafts and shipped the fail-closed fallback, so
# asking for a chart returned a refusal.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        # "SMA 20" is a lookback; the two dollar figures are the real prices.
        ("- **SMA 20** ($212.79) < **Price** ($216.95)", [212.79, 216.95]),
        # LaTeX subscripts carrying periods: no prices in this sentence at all.
        (
            r"The stacked configuration ($\text{Price} > \text{SMA}_{20} > "
            r"\text{SMA}_{50} > \text{SMA}_{200}$) confirms an established trend",
            [],
        ),
        # A LaTeX-escaped percent — the bare-number scan only skipped a literal "%".
        (
            r"The current price ($216.95$) sits in the upper half of the "
            r"envelope ($\text{Band \%} \approx 59\%$)",
            [216.95],
        ),
        ("ATR(10) trailing stop at 220.15", [220.15]),
        ("RSI 14 reading with close 189.8", [189.8]),
    ],
    ids=["sma-period", "latex-subscripts", "latex-percent", "atr-parens", "rsi-period"],
)
def test_indicator_periods_are_not_price_claims(text, expected):
    assert extract(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        # A chart's own caption. Attempt 1 of a live run contained the chart
        # the user asked for and was rejected on this sentence: 60 is a session
        # count, 27 and 20 are dates. The rewrite dropped the chart.
        (
            "Here is the daily closing price chart for **NVIDIA Corporation "
            "(NVDA.US)** covering the last 60 trading sessions from May 27 to "
            "August 20",
            [],
        ),
        ("covering 60 sessions and 20 candles", []),
        ("on 27 May the close was 216.95", [216.95]),
    ],
    ids=["chart-caption", "sessions-candles", "month-day-with-price"],
)
def test_session_counts_and_month_day_dates_are_not_prices(text, expected):
    assert extract(text) == expected

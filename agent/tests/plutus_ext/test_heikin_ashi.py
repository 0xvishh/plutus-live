"""Hand-verified tests for the Heikin Ashi candle transform."""
from __future__ import annotations

import pandas as pd
import pytest

from src.plutus_ext.heikin_ashi import to_heikin_ashi


def test_to_heikin_ashi_matches_hand_computed_series():
    # Hand-computed (standard HA formula: ha_close = avg(o,h,l,c);
    # ha_open[0] = avg(o[0],c[0]); ha_open[i] = avg(ha_open[i-1], ha_close[i-1]);
    # ha_high = max(h, ha_open, ha_close); ha_low = min(l, ha_open, ha_close)):
    #   Bar0: o=100,h=105,l=98,c=102  -> ha_close=(100+105+98+102)/4=101.25
    #                                     ha_open=(100+102)/2=101.0
    #                                     ha_high=max(105,101.0,101.25)=105
    #                                     ha_low=min(98,101.0,101.25)=98
    #   Bar1: o=102,h=108,l=101,c=106 -> ha_close=(102+108+101+106)/4=104.25
    #                                     ha_open=(101.0+101.25)/2=101.125
    #                                     ha_high=max(108,101.125,104.25)=108
    #                                     ha_low=min(101,101.125,104.25)=101
    #   Bar2: o=106,h=107,l=103,c=104 -> ha_close=(106+107+103+104)/4=105.0
    #                                     ha_open=(101.125+104.25)/2=102.6875
    #                                     ha_high=max(107,102.6875,105.0)=107
    #                                     ha_low=min(103,102.6875,105.0)=102.6875
    #   Bar3: o=104,h=110,l=103,c=109 -> ha_close=(104+110+103+109)/4=106.5
    #                                     ha_open=(102.6875+105.0)/2=103.84375
    #                                     ha_high=max(110,103.84375,106.5)=110
    #                                     ha_low=min(103,103.84375,106.5)=103
    df = pd.DataFrame({
        "open": [100, 102, 106, 104],
        "high": [105, 108, 107, 110],
        "low": [98, 101, 103, 103],
        "close": [102, 106, 104, 109],
    })

    result = to_heikin_ashi(df)

    assert result["ha_close"].tolist() == [101.25, 104.25, 105.0, 106.5]
    assert result["ha_open"].tolist() == [101.0, 101.125, 102.6875, 103.84375]
    assert result["ha_high"].tolist() == [105.0, 108.0, 107.0, 110.0]
    assert result["ha_low"].tolist() == [98.0, 101.0, 102.6875, 103.0]


def test_to_heikin_ashi_raises_on_empty_frame():
    df = pd.DataFrame({"open": [], "high": [], "low": [], "close": []})
    with pytest.raises(ValueError):
        to_heikin_ashi(df)


def test_to_heikin_ashi_preserves_index():
    dates = pd.bdate_range("2026-01-01", periods=2)
    df = pd.DataFrame(
        {"open": [100, 101], "high": [102, 103], "low": [99, 100], "close": [101, 102]}, index=dates
    )
    result = to_heikin_ashi(df)
    assert result.index.equals(dates)

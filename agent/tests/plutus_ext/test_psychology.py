"""Tests for the trading-psychology bias check. Confirmation bias is
deliberately NOT checked here -- it's a narrative-matching judgment call
handled qualitatively by the trading-psychology SKILL.md, not a numeric rule."""
from __future__ import annotations

from src.plutus_ext.psychology import check_bias


def test_clean_when_nothing_flagged():
    result = check_bias(recent_move_pct=2.0, consecutive_wins=1)
    assert result == {"verdict": "clean", "flags": []}


def test_fomo_downgrades_on_large_recent_move():
    result = check_bias(recent_move_pct=22.0)
    assert result["verdict"] == "downgraded"
    assert any(f.startswith("fomo") for f in result["flags"])


def test_revenge_trading_vetoes_oversized_post_loss_trade():
    result = check_bias(last_trade_was_loss=True, proposed_size_usd=2000, typical_size_usd=1000)
    assert result["verdict"] == "vetoed"
    assert any(f.startswith("revenge_trading") for f in result["flags"])


def test_overconfidence_downgrades_on_win_streak():
    result = check_bias(consecutive_wins=6)
    assert result["verdict"] == "downgraded"
    assert any(f.startswith("overconfidence") for f in result["flags"])


def test_loss_aversion_vetoes_broken_thesis_hold():
    result = check_bias(is_existing_position=True, thesis_still_valid=False, unrealized_pct=-20.0)
    assert result["verdict"] == "vetoed"
    assert any(f.startswith("loss_aversion") for f in result["flags"])


def test_valid_thesis_does_not_trigger_loss_aversion_even_at_a_loss():
    result = check_bias(is_existing_position=True, thesis_still_valid=True, unrealized_pct=-20.0)
    assert result == {"verdict": "clean", "flags": []}

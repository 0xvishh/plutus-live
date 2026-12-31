"""Tests for the memory/learning system -- every expected value here is
hand-computed, not just "doesn't crash"."""
from __future__ import annotations

import pytest

from src.plutus_ext.memory import (
    avoid_list,
    calibration_curve,
    connect,
    historical_hit_rate,
    mark_to_market,
    portfolio_history,
    record_portfolio_snapshot,
    record_signal,
)


@pytest.fixture()
def conn():
    return connect(":memory:")


def test_mark_to_market_computes_direction_aware_return(conn):
    jid_long = record_signal(
        conn, ticker="AAPL", setup_type="ut_bot_long", signal_direction=1,
        conviction=0.7, price_at_signal=100.0, signal_date="2026-08-01",
    )
    ret_long = mark_to_market(conn, journal_id=jid_long, horizon_days=5, price_at_horizon=108.0)
    assert ret_long == 8.0  # (108-100)/100*100*1

    jid_short = record_signal(
        conn, ticker="TSLA", setup_type="ut_bot_short", signal_direction=-1,
        conviction=0.6, price_at_signal=200.0, signal_date="2026-08-01",
    )
    ret_short = mark_to_market(conn, journal_id=jid_short, horizon_days=5, price_at_horizon=190.0)
    assert ret_short == 5.0  # (190-200)/200*100*-1 -- a short profits when price falls


def test_historical_hit_rate_counts_positive_returns(conn):
    for i, outcome in enumerate([110, 95, 105]):  # 2 of 3 positive vs price_at_signal=100
        jid = record_signal(
            conn, ticker=f"T{i}", setup_type="breakout", signal_direction=1,
            conviction=0.5, price_at_signal=100, signal_date="2026-08-01",
        )
        mark_to_market(conn, journal_id=jid, horizon_days=5, price_at_horizon=outcome)

    result = historical_hit_rate(conn, setup_type="breakout", horizon_days=5)
    assert result["sample_count"] == 3
    assert result["hit_rate"] == pytest.approx(2 / 3, abs=1e-4)
    # 3 samples is not a rate -- the caveat must ride along with the number.
    assert "3" in result["caveat"]


def test_historical_hit_rate_empty_when_no_matching_samples(conn):
    result = historical_hit_rate(conn, setup_type="never_seen", horizon_days=5)
    assert result["sample_count"] == 0
    assert result["hit_rate"] is None
    assert "absence of evidence" in result["caveat"]


def test_avoid_list_flags_low_hit_rate_ticker_at_min_samples(conn):
    # 5 samples means 5 SESSION DATES: one call per ticker per setup per day,
    # so a sample of 5 is five separate days the setup actually fired.
    for day, outcome in enumerate([95, 96, 94, 97, 93], start=1):
        jid = record_signal(
            conn, ticker="BAD", setup_type="fade", signal_direction=1,
            conviction=0.5, price_at_signal=100,
            signal_date=f"2026-08-{day:02d}",
        )
        mark_to_market(conn, journal_id=jid, horizon_days=5, price_at_horizon=outcome)

    flagged = avoid_list(conn, horizon_days=5, min_samples=5, max_hit_rate=0.35)
    assert flagged == [{"ticker": "BAD", "setup_type": "fade", "sample_count": 5, "hit_rate": 0.0}]


def test_avoid_list_ignores_ticker_below_min_samples(conn):
    jid = record_signal(
        conn, ticker="TOO_FEW", setup_type="fade", signal_direction=1,
        conviction=0.5, price_at_signal=100, signal_date="2026-08-01",
    )
    mark_to_market(conn, journal_id=jid, horizon_days=5, price_at_horizon=90)

    flagged = avoid_list(conn, horizon_days=5, min_samples=5, max_hit_rate=0.35)
    assert flagged == []


def test_calibration_curve_buckets_by_conviction(conn):
    # bucket [0.6, 0.8): two signals, one hit -> 0.5 realized win rate.
    jid1 = record_signal(
        conn, ticker="A", setup_type="s", signal_direction=1,
        conviction=0.65, price_at_signal=100, signal_date="2026-08-01",
    )
    mark_to_market(conn, journal_id=jid1, horizon_days=5, price_at_horizon=110)
    jid2 = record_signal(
        conn, ticker="B", setup_type="s", signal_direction=1,
        conviction=0.7, price_at_signal=100, signal_date="2026-08-01",
    )
    mark_to_market(conn, journal_id=jid2, horizon_days=5, price_at_horizon=90)

    curve = calibration_curve(conn, horizon_days=5, bins=5)
    bucket = next(b for b in curve if b["conviction_range"] == [0.6, 0.8])
    assert bucket["sample_count"] == 2
    assert bucket["realized_win_rate"] == 0.5


def test_calibration_curve_places_exact_bucket_boundary_correctly(conn):
    # Regression test: conviction=0.6 with bins=5 -> bucket_width=0.2.
    # IEEE-754 arithmetic: 0.6 / 0.2 == 2.9999999999999996, which truncates
    # to bucket index 2 ([0.4, 0.6)) if using division. Multiplication avoids
    # this: 0.6 * 5 == 3.0, which gives the correct bucket index 3 ([0.6, 0.8)).
    jid = record_signal(
        conn, ticker="X", setup_type="s", signal_direction=1,
        conviction=0.6, price_at_signal=100, signal_date="2026-08-01",
    )
    mark_to_market(conn, journal_id=jid, horizon_days=5, price_at_horizon=110)

    curve = calibration_curve(conn, horizon_days=5, bins=5)
    bucket_06_08 = next(b for b in curve if b["conviction_range"] == [0.6, 0.8])
    bucket_04_06 = next(b for b in curve if b["conviction_range"] == [0.4, 0.6])
    assert bucket_06_08["sample_count"] == 1
    assert bucket_06_08["realized_win_rate"] == 1.0
    assert bucket_04_06["sample_count"] == 0
    assert bucket_04_06["realized_win_rate"] is None


def test_record_signal_rejects_conviction_below_zero(conn):
    with pytest.raises(ValueError):
        record_signal(
            conn, ticker="AAPL", setup_type="s", signal_direction=1,
            conviction=-0.1, price_at_signal=100.0, signal_date="2026-08-01",
        )


def test_record_signal_rejects_conviction_above_one(conn):
    with pytest.raises(ValueError):
        record_signal(
            conn, ticker="AAPL", setup_type="s", signal_direction=1,
            conviction=1.5, price_at_signal=100.0, signal_date="2026-08-01",
        )


def test_record_signal_rejects_invalid_signal_direction(conn):
    with pytest.raises(ValueError):
        record_signal(
            conn, ticker="AAPL", setup_type="s", signal_direction=0,
            conviction=0.5, price_at_signal=100.0, signal_date="2026-08-01",
        )


def test_calibration_curve_does_not_crash_on_a_stray_negative_conviction(conn):
    """Defense in depth: record_signal's validation should stop bad data at
    the write side, but calibration_curve must also clamp on read in case a
    negative conviction ends up in the journal some other way (a raw INSERT
    here proves the read-side clamp is real, not just relying on the guard
    above)."""
    conn.execute(
        "INSERT INTO journal (ticker, setup_type, sector, signal_direction, conviction, "
        "price_at_signal, signal_date) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("BAD", "s", None, 1, -0.2, 100.0, "2026-08-01"),
    )
    journal_id = conn.execute("SELECT id FROM journal WHERE ticker = 'BAD'").fetchone()[0]
    conn.execute(
        "INSERT INTO outcomes (journal_id, horizon_days, price_at_horizon, return_pct) "
        "VALUES (?, ?, ?, ?)",
        (journal_id, 5, 110.0, 10.0),
    )
    conn.commit()

    curve = calibration_curve(conn, horizon_days=5, bins=5)
    bucket_low = next(b for b in curve if b["conviction_range"] == [0.0, 0.2])
    assert bucket_low["sample_count"] == 1


# ---------------------------------------------------------------------------
# portfolio_snapshots -- the equity curve's only data source.
#
# There is no back-fill anywhere: a snapshot exists only because a live broker
# read succeeded on that day. These tests pin the two rules that keep the
# curve honest (one row per day, never a row for a failed read).
# ---------------------------------------------------------------------------


def test_record_portfolio_snapshot_is_idempotent_per_day(conn):
    first = record_portfolio_snapshot(
        conn, market_value=10_000.0, unrealized_pnl=250.0, position_count=3,
        cash=1_500.0, now="2026-08-20T09:30:00+00:00",
    )
    second = record_portfolio_snapshot(
        conn, market_value=10_400.0, unrealized_pnl=650.0, position_count=4,
        cash=1_100.0, now="2026-08-20T16:00:00+00:00",
    )

    assert first == second == "2026-08-20"
    rows = portfolio_history(conn)
    assert len(rows) == 1, "a second call on the same date must update, not append"
    # The later read wins -- the curve should show the day's most recent truth.
    assert rows[0]["market_value"] == 10_400.0
    assert rows[0]["unrealized_pnl"] == 650.0
    assert rows[0]["position_count"] == 4
    assert rows[0]["cash"] == 1_100.0
    assert rows[0]["recorded_at"] == "2026-08-20T16:00:00+00:00"


def test_record_portfolio_snapshot_keeps_separate_days_apart(conn):
    record_portfolio_snapshot(
        conn, market_value=100.0, unrealized_pnl=1.0, position_count=1, now="2026-08-19T16:00:00+00:00"
    )
    record_portfolio_snapshot(
        conn, market_value=200.0, unrealized_pnl=2.0, position_count=1, now="2026-08-20T16:00:00+00:00"
    )

    rows = portfolio_history(conn)
    assert [r["snapshot_date"] for r in rows] == ["2026-08-19", "2026-08-20"], "oldest first"


def test_portfolio_history_is_empty_on_a_fresh_db(conn):
    assert portfolio_history(conn) == []


def test_portfolio_history_days_window_cuts_by_date_not_row_count(conn):
    # Sparse history: a gap-tolerant window must drop by age, not by LIMIT --
    # an operator who visits once a month would otherwise see "30 days" of
    # snapshots spanning years.
    for day, value in (("2026-06-01", 100.0), ("2026-08-18", 200.0), ("2026-08-20", 300.0)):
        record_portfolio_snapshot(
            conn, market_value=value, unrealized_pnl=0.0, position_count=1,
            now=f"{day}T16:00:00+00:00",
        )

    rows = portfolio_history(conn, days=7, today="2026-08-20")

    assert [r["snapshot_date"] for r in rows] == ["2026-08-18", "2026-08-20"]


def test_cash_is_nullable_when_the_broker_does_not_report_it(conn):
    record_portfolio_snapshot(
        conn, market_value=100.0, unrealized_pnl=0.0, position_count=1, now="2026-08-20T16:00:00+00:00"
    )
    assert portfolio_history(conn)[0]["cash"] is None

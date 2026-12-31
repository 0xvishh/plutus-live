"""The forward-performance loop, end to end.

Everything in ``test_memory.py`` exercises the journal's primitives directly.
Nothing pinned that anything ever CALLS them: before this, ``record_signal``
had zero non-test callers and ``mark_to_market`` had none at all, so the
journal was permanently empty, the hit rate permanently undefined, and the
avoid-list permanently blank -- while every read path returned a clean,
convincing "no signals recorded".

These tests cover the two write paths that close that loop (the tool's
``record`` and ``mark_due`` modes) and the round trip through them.
"""
from __future__ import annotations

import json

import pytest

from src.plutus_ext import memory
from src.plutus_ext.memory import (
    PlutusMemoryTool,
    avoid_list,
    connect,
    direction_for_action,
    due_marks,
    historical_hit_rate,
    mark_due_signals,
    normalize_action,
)


@pytest.fixture(autouse=True)
def _agreeable_strategy(monkeypatch):
    """Stub the strategy check these tests are not about.

    The journal now verifies a proposed row against what the strategy actually
    says, because a live scan journaled MSFT SHORT on a day it was long. These
    tests use invented tickers and prices (TSLA at 200.0) to exercise journal
    MECHANICS, so without a stub they either reach the network or are
    correctly rejected for contradicting the real signal -- neither of which
    is what they measure. Journal integrity itself is covered in
    test_journal_integrity.py.
    """
    monkeypatch.setattr(memory, "_strategy_state", lambda _ticker: None)


@pytest.fixture()
def journal_db(tmp_path, monkeypatch):
    """Point the tool at a scratch DB instead of the real runtime root."""
    db_path = tmp_path / "runtime" / "plutus_memory.db"
    monkeypatch.setattr(memory, "_default_db_path", lambda: db_path)
    return db_path


def _call(**kwargs) -> dict:
    return json.loads(PlutusMemoryTool().execute(**kwargs))


# ---------------------------------------------------------------------------
# The action vocabulary -> direction mapping.
# ---------------------------------------------------------------------------


def test_buy_records_with_direction_one(journal_db):
    result = _call(
        mode="record", action="BUY", ticker="AAPL", setup_type="ut_bot_long",
        conviction=0.7, price_at_signal=100.0, signal_date="2026-08-01",
    )

    assert result["ok"] is True
    assert result["recorded"] is True
    assert result["signal_direction"] == 1

    conn = connect(journal_db)
    row = conn.execute("SELECT ticker, signal_direction, conviction FROM journal").fetchone()
    assert row == ("AAPL", 1, 0.7)


def test_short_records_with_direction_minus_one(journal_db):
    result = _call(
        mode="record", action="SHORT", ticker="TSLA", setup_type="ut_bot_short",
        conviction=0.6, price_at_signal=200.0, signal_date="2026-08-01",
    )

    assert result["recorded"] is True
    assert result["signal_direction"] == -1
    assert connect(journal_db).execute("SELECT signal_direction FROM journal").fetchone()[0] == -1


@pytest.mark.parametrize("action", ["WATCH", "watch", "CLOSE", "AVERAGE DOWN", "average_down"])
def test_non_directional_actions_record_nothing(journal_db, action):
    """WATCH is the absence of a call; CLOSE and AVERAGE DOWN are position
    management. Journaling any of them would invent forward returns for
    decisions that were never a directional bet on a setup."""
    result = _call(
        mode="record", action=action, ticker="NVDA", setup_type="ut_bot_long",
        conviction=0.9, price_at_signal=100.0, signal_date="2026-08-01",
    )

    assert result["ok"] is True, "a non-signal bucket is expected, not an error"
    assert result["recorded"] is False
    assert connect(journal_db).execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0


def test_unknown_action_is_an_error_not_a_silent_skip(journal_db):
    """A typo'd bucket must not look like the harmless WATCH case -- that
    would quietly drop a signal the scan really did produce."""
    result = _call(
        mode="record", action="BUYY", ticker="AAPL", setup_type="s",
        conviction=0.5, price_at_signal=100.0, signal_date="2026-08-01",
    )

    assert result["ok"] is False
    assert "BUYY" in result["error"]
    assert connect(journal_db).execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0


def test_normalize_action_folds_spelling_variants():
    assert normalize_action("average_down") == "AVERAGE DOWN"
    assert normalize_action("  Average-Down ") == "AVERAGE DOWN"
    assert direction_for_action("buy") == 1
    assert direction_for_action("Short") == -1
    assert direction_for_action("WATCH") is None


def test_record_rejects_out_of_range_conviction_without_weakening_validation(journal_db):
    """The caller is fixed to fit record_signal, never the other way round."""
    result = _call(
        mode="record", action="BUY", ticker="AAPL", setup_type="s",
        conviction=1.5, price_at_signal=100.0, signal_date="2026-08-01",
    )

    assert result["ok"] is False
    assert "conviction" in result["error"]
    assert connect(journal_db).execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0


def test_record_names_the_missing_field(journal_db):
    result = _call(mode="record", action="BUY", ticker="AAPL", conviction=0.5, price_at_signal=100.0)
    assert result["ok"] is False
    assert "setup_type" in result["error"]


# ---------------------------------------------------------------------------
# mark_due -- settling horizons, and doing it exactly once.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        ("2026-08-01", []),        # same day: nothing has come due
        ("2026-08-02", [1]),       # +1: the 1d horizon
        ("2026-08-05", [1]),       # +4: 1d still inside its 3-day grace
        ("2026-08-06", [5]),       # +5: 1d has expired unmarked, 5d is due
        ("2026-08-11", [10]),      # +10
        ("2026-08-21", [20]),      # +20
    ],
)
def test_mark_due_settles_only_horizons_that_have_come_due(today, expected):
    conn = connect(":memory:")
    memory.record_signal(
        conn, ticker="AAPL", setup_type="ut_bot_long", signal_direction=1,
        conviction=0.7, price_at_signal=100.0, signal_date="2026-08-01",
    )

    assert sorted(p["horizon_days"] for p in due_marks(conn, today=today)) == expected


def test_mark_due_drops_a_horizon_that_is_overdue_beyond_the_grace_window():
    """A 1-day outcome marked a month late is not a 1-day outcome. The only
    price source here is a CURRENT quote, so a stale mark would record today's
    price as the horizon price -- a fabricated number. Dropping it is honest."""
    conn = connect(":memory:")
    memory.record_signal(
        conn, ticker="AAPL", setup_type="s", signal_direction=1,
        conviction=0.5, price_at_signal=100.0, signal_date="2026-08-01",
    )

    pending = due_marks(conn, today="2026-09-15")
    assert pending == []


def test_mark_due_is_idempotent(journal_db):
    """The thing that must never double-record or corrupt an outcome."""
    conn = connect(journal_db)
    memory.record_signal(
        conn, ticker="AAPL", setup_type="ut_bot_long", signal_direction=1,
        conviction=0.7, price_at_signal=100.0, signal_date="2026-08-01",
    )

    first = mark_due_signals(conn, price_fn=lambda _t: 110.0, today="2026-08-02")
    assert [m["horizon_days"] for m in first["marked"]] == [1]
    assert first["marked"][0]["return_pct"] == 10.0

    # Same day, run again -- and at a DIFFERENT price, which is what would
    # rewrite the settled outcome if the sweep were not idempotent.
    second = mark_due_signals(conn, price_fn=lambda _t: 999.0, today="2026-08-02")
    assert second["marked"] == [], "a second sweep must settle nothing"

    rows = conn.execute("SELECT horizon_days, price_at_horizon, return_pct FROM outcomes").fetchall()
    assert rows == [(1, 110.0, 10.0)], "the settled outcome must be untouched"


def test_mark_due_leaves_an_unpriceable_symbol_due_rather_than_guessing():
    conn = connect(":memory:")
    memory.record_signal(
        conn, ticker="DELISTED", setup_type="s", signal_direction=1,
        conviction=0.5, price_at_signal=100.0, signal_date="2026-08-01",
    )

    result = mark_due_signals(conn, price_fn=lambda _t: None, today="2026-08-02")

    assert result["marked"] == []
    assert result["skipped"][0]["reason"] == "no price available"
    assert conn.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0] == 0
    # Still due on the next run, within its grace window.
    assert len(due_marks(conn, today="2026-08-03")) >= 1


def test_mark_due_prices_each_ticker_once_across_all_its_due_marks():
    """A busy sweep must not fire one broker quote per outcome row."""
    conn = connect(":memory:")
    # Two signals on the same ticker, dated so both come due on 2026-08-06:
    # the older one's 5d horizon and the newer one's 1d horizon.
    memory.record_signal(
        conn, ticker="AAPL", setup_type="s", signal_direction=1,
        conviction=0.5, price_at_signal=100.0, signal_date="2026-08-01",
    )
    memory.record_signal(
        conn, ticker="AAPL", setup_type="s", signal_direction=1,
        conviction=0.5, price_at_signal=100.0, signal_date="2026-08-05",
    )
    calls: list[str] = []

    def price_fn(ticker: str) -> float:
        calls.append(ticker)
        return 110.0

    result = mark_due_signals(conn, price_fn=price_fn, today="2026-08-06")

    assert sorted(m["horizon_days"] for m in result["marked"]) == [1, 5]
    assert calls == ["AAPL"], "one quote, not one per mark"


def test_mark_due_survives_a_price_source_that_raises():
    conn = connect(":memory:")
    memory.record_signal(
        conn, ticker="BOOM", setup_type="s", signal_direction=1,
        conviction=0.5, price_at_signal=100.0, signal_date="2026-08-01",
    )

    def price_fn(_ticker: str) -> float:
        raise RuntimeError("broker unreachable")

    result = mark_due_signals(conn, price_fn=price_fn, today="2026-08-02")
    assert result["marked"] == []
    assert result["skipped"][0]["reason"] == "no price available"


# ---------------------------------------------------------------------------
# Sample-size honesty.
# ---------------------------------------------------------------------------


def test_hit_rate_carries_its_sample_count_through_the_tool(journal_db):
    conn = connect(journal_db)
    # Three calls means three SESSION DATES. Recording one date three times
    # used to yield three rows and a sample of 3; the journal now holds one
    # call per setup per ticker per day, which is what a sample of 3 has to
    # mean if the hit rate is to size a real position.
    for day, outcome in enumerate((110.0, 90.0, 120.0), start=1):
        jid = memory.record_signal(
            conn, ticker="AAPL", setup_type="ut_bot_long", signal_direction=1,
            conviction=0.7, price_at_signal=100.0,
            signal_date=f"2026-08-{day:02d}",
        )
        memory.mark_to_market(conn, journal_id=jid, horizon_days=5, price_at_horizon=outcome)
    conn.close()

    result = _call(mode="hit_rate", setup_type="ut_bot_long", horizon_days=5)

    assert result["sample_count"] == 3
    assert result["hit_rate"] == pytest.approx(2 / 3, abs=1e-4)
    # 3 samples must not be presentable as a settled rate.
    assert result["caveat"] and "3" in result["caveat"]


def test_a_thick_sample_carries_no_caveat():
    conn = connect(":memory:")
    # 25 calls means 25 session dates — one call per ticker per setup per day.
    for i in range(25):
        jid = memory.record_signal(
            conn, ticker="AAPL", setup_type="s", signal_direction=1,
            conviction=0.5, price_at_signal=100.0,
            signal_date=f"2026-08-{i + 1:02d}",
        )
        memory.mark_to_market(conn, journal_id=jid, horizon_days=5, price_at_horizon=110.0 if i % 2 else 90.0)

    result = historical_hit_rate(conn, setup_type="s", horizon_days=5)
    assert result["sample_count"] == 25
    assert result["caveat"] is None


def test_empty_journal_reports_absence_of_evidence_not_a_verdict(journal_db):
    result = _call(mode="hit_rate", setup_type="never_seen", horizon_days=5)
    assert result["ok"] is True
    assert result["sample_count"] == 0
    assert result["hit_rate"] is None
    assert "absence of evidence" in result["caveat"]


# ---------------------------------------------------------------------------
# The round trip that has never worked.
# ---------------------------------------------------------------------------


def test_full_loop_record_then_mark_then_hit_rate_and_avoid_list(journal_db):
    """Record -> settle -> the reads change. Before this, the journal had no
    writer at all, so every one of these assertions was unreachable."""
    conn = connect(journal_db)

    # Nothing recorded: the reads are empty and say so honestly.
    assert historical_hit_rate(conn, setup_type="fade", horizon_days=5)["sample_count"] == 0
    assert avoid_list(conn, horizon_days=5) == []
    conn.close()

    # Five SHORT calls on the same losing setup — five SESSION DATES, since
    # one ticker/setup/day is one call however many times it is written.
    for day in range(1, 6):
        assert _call(
            mode="record", action="SHORT", ticker="BAD", setup_type="fade",
            conviction=0.8, price_at_signal=100.0,
            signal_date=f"2026-08-{day:02d}",
        )["recorded"] is True
    assert _call(
        mode="record", action="WATCH", ticker="BAD", setup_type="fade",
        conviction=0.8, price_at_signal=100.0, signal_date="2026-08-06",
    )["recorded"] is False

    conn = connect(journal_db)
    assert conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 5, "the WATCH must not be journaled"

    # Recorded but unsettled: still no hit rate. This is the half that stayed
    # inert even once writes existed.
    assert historical_hit_rate(conn, setup_type="fade", horizon_days=5)["hit_rate"] is None

    # Settled the way the scan actually settles: every run marks whatever has
    # come due since the last one. Five calls on five session dates come due
    # across 08-06..08-10, and DEFAULT_GRACE_DAYS is 3 — so no single date can
    # catch all five without marking the oldest against a stale price, which
    # the grace window exists to refuse. Two runs, as in production.
    marked = 0
    for day in ("2026-08-08", "2026-08-10"):
        settled = mark_due_signals(conn, price_fn=lambda _t: 120.0, today=day)
        marked += len([m for m in settled["marked"] if m["horizon_days"] == 5])
    assert marked == 5

    rate = historical_hit_rate(conn, setup_type="fade", horizon_days=5)
    assert rate["sample_count"] == 5
    assert rate["hit_rate"] == 0.0
    assert rate["caveat"] is not None, "5 samples is still a thin sample"

    # And the avoid-list, which could never populate before, now flags it.
    assert avoid_list(conn, horizon_days=5) == [
        {"ticker": "BAD", "setup_type": "fade", "sample_count": 5, "hit_rate": 0.0}
    ]


def test_the_journal_works_on_a_fresh_install_with_no_runtime_dir(tmp_path, monkeypatch):
    """get_runtime_root does not create its directory, and sqlite will not
    create a missing parent -- so a first-ever write must still land."""
    db_path = tmp_path / "never" / "created" / "plutus_memory.db"
    monkeypatch.setattr(memory, "_default_db_path", lambda: db_path)

    result = _call(
        mode="record", action="BUY", ticker="AAPL", setup_type="s",
        conviction=0.5, price_at_signal=100.0, signal_date="2026-08-01",
    )

    assert result["ok"] is True and result["recorded"] is True
    assert db_path.exists()


# ---------------------------------------------------------------------------
# The grounding gate validates the ANSWER. It does not validate the WRITE.
#
# A sector scan was rejected three times over its numbers -- the gate working
# correctly -- but its journal rows had already been committed, leaving BAC at
# 45.48 (real 63.70), JPM at 293.75 (real 359.74), GS at 709.61 (real 1031.45)
# and ORCL at 247.94 (real 142.50) permanently in the record. A wrong entry
# price silently corrupts that setup's hit rate forever, and the hit rate is
# what the agent quotes as conviction.
# ---------------------------------------------------------------------------


def test_a_wildly_wrong_price_is_refused_at_the_write(monkeypatch, tmp_path):
    import src.plutus_ext.memory as memory

    monkeypatch.setattr(memory, "_actual_price", lambda ticker: 63.70)
    conn = memory.connect(tmp_path / "j.db")
    result = memory._record_batch_mode(conn, {"signals": [
        {"ticker": "BAC.US", "setup_type": "vish_short", "action": "SHORT",
         "conviction": 0.8, "price_at_signal": 45.475},
    ]})
    assert result["recorded_count"] == 0
    assert "away from" in result["failed"][0]["error"]


def test_a_correct_price_writes_normally(monkeypatch, tmp_path):
    import src.plutus_ext.memory as memory

    monkeypatch.setattr(memory, "_actual_price", lambda ticker: 217.71)
    conn = memory.connect(tmp_path / "j.db")
    result = memory._record_batch_mode(conn, {"signals": [
        {"ticker": "NVDA.US", "setup_type": "vish_long", "action": "BUY",
         "conviction": 0.7, "price_at_signal": 217.70},
    ]})
    assert result["recorded_count"] == 1


def test_an_unreadable_price_does_not_block_the_write(monkeypatch, tmp_path):
    """Refusing to journal because a data source blinked would lose real
    signals. An unverified row is a smaller harm than a missing one."""
    import src.plutus_ext.memory as memory

    monkeypatch.setattr(memory, "_actual_price", lambda ticker: None)
    conn = memory.connect(tmp_path / "j.db")
    result = memory._record_batch_mode(conn, {"signals": [
        {"ticker": "ZZZ.US", "setup_type": "vish_long", "action": "BUY",
         "conviction": 0.7, "price_at_signal": 100.0},
    ]})
    assert result["recorded_count"] == 1


def test_the_price_is_read_once_per_ticker(monkeypatch, tmp_path):
    """A 500-name scan must not make 500 network calls to check itself."""
    import src.plutus_ext.memory as memory

    calls = []
    monkeypatch.setattr(memory, "_actual_price", lambda t: calls.append(t) or 100.0)
    conn = memory.connect(tmp_path / "j.db")
    memory._record_batch_mode(conn, {"signals": [
        {"ticker": "A.US", "setup_type": "s", "action": "BUY", "conviction": 0.5, "price_at_signal": 100.0},
        {"ticker": "A.US", "setup_type": "s", "action": "SHORT", "conviction": 0.5, "price_at_signal": 101.0},
    ]})
    assert calls == ["A.US"]

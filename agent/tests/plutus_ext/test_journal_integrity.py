"""A journaled call must be one the strategy actually made.

The model writes ticker, direction, conviction and price into the journal by
hand, and a live scan got them wrong: MSFT.US was journaled SHORT on a day the
strategy was LONG, and prices sat up to 1.15% away from the tool's own close.
Those rows are not cosmetic. setup_type + signal_direction ARE the hit rate,
and the hit rate is what sizes the next real-money call -- so a fabricated row
does not merely miss an edge, it teaches a false one, permanently.

The same scan wrote THREE setup_types for one signal ("vish_trend",
"ut_bot_heikin_ashi_long", "ut_bot_heikin_ashi_short"), splitting one track
record into three thin samples that never accumulate.
"""

from __future__ import annotations

import json

import pytest

from src.plutus_ext.memory import (
    CANONICAL_TREND_SETUP,
    PlutusMemoryTool,
    canonical_setup_type,
    verify_against_strategy,
)

# NOTE: no module-level environment mutation. Setting VIBE_TRADING_HOME at
# import time leaked into every other test in the session -- the runtime root
# is where paths, caches and broker token dirs are derived from, so nine
# unrelated tests (user-state paths, governance, the live-broker gate) started
# failing depending on collection order. Each test points the DB somewhere
# scratch through monkeypatch instead.


def _state(state, close):
    return lambda _ticker: {"state": state, "close": close, "run_started": "2026-08-19"}


class TestDirectionVerification:
    def test_a_direction_the_strategy_contradicts_is_rejected(self):
        """The MSFT case: journaled SHORT while the strategy was long."""
        accepted, _price, note = verify_against_strategy(
            "MSFT.US", -1, 481.15, state_fn=_state("long", 481.95)
        )
        assert accepted is False
        assert "MSFT.US" in note and "long" in note

    def test_a_matching_direction_is_accepted_without_comment(self):
        accepted, price, note = verify_against_strategy(
            "NVDA.US", -1, 216.85, state_fn=_state("short", 216.90)
        )
        assert (accepted, price, note) == (True, 216.85, None)

    def test_an_unreadable_strategy_does_not_block_the_write(self):
        """An outage must not silently stop the journal recording a scan's
        work -- but it must say the row went in unverified."""
        accepted, price, note = verify_against_strategy(
            "NVDA.US", -1, 216.85, state_fn=lambda _t: None
        )
        assert accepted is True
        assert price == 216.85
        assert "could not verify" in note


class TestPriceVerification:
    def test_a_drifted_price_is_corrected_to_the_strategys_own_close(self):
        """AAPL was journaled at 311.30 against a 314.92 close -- 1.15% off.
        The number is knowable, so the model's copy is not authoritative."""
        accepted, price, note = verify_against_strategy(
            "AAPL.US", 1, 311.30, state_fn=_state("long", 314.92)
        )
        assert accepted is True
        assert price == 314.92
        assert "1.15%" in note

    def test_normal_tick_drift_is_left_alone(self):
        """Prices move between reading a quote and writing the row; an exact
        match is the wrong test."""
        _accepted, price, note = verify_against_strategy(
            "COST.US", -1, 933.51, state_fn=_state("short", 933.67)
        )
        assert price == 933.51
        assert note is None


class TestCanonicalSetupType:
    @pytest.mark.parametrize(
        "spelling",
        ["ut_bot_heikin_ashi_long", "ut_bot_heikin_ashi_short", "vish_trend",
         "UT Bot Long", "vish_long", "atr_trailing_stop", "heikin_ashi_trend"],
    )
    def test_every_spelling_of_the_trend_strategy_folds_to_one_key(self, spelling):
        assert canonical_setup_type(spelling, 1) == CANONICAL_TREND_SETUP

    def test_direction_is_not_part_of_the_key(self):
        """It already lives in signal_direction; duplicating it there halves
        every sample."""
        assert canonical_setup_type("ut_bot_long", 1) == canonical_setup_type("ut_bot_short", -1)

    def test_an_unrelated_setup_keeps_its_own_bucket(self):
        """Silently renaming a genuinely different setup would merge two
        unrelated track records -- the opposite failure."""
        assert canonical_setup_type("gap_fill_reversion", 1) == "gap_fill_reversion"


class TestThroughTheTool:
    def _tool(self, tmp_path, monkeypatch, state, close):
        monkeypatch.setenv("VIBE_TRADING_HOME", str(tmp_path))
        import src.plutus_ext.memory as module

        monkeypatch.setattr(module, "_default_db_path", lambda: tmp_path / "j.db")
        monkeypatch.setattr(module, "_strategy_state", _state(state, close))
        return PlutusMemoryTool()

    def test_a_contradicted_row_never_reaches_the_database(self, tmp_path, monkeypatch):
        tool = self._tool(tmp_path, monkeypatch, "long", 481.95)
        result = json.loads(tool.execute(
            mode="record", ticker="MSFT.US", setup_type="ut_bot_heikin_ashi_short",
            action="SHORT", conviction=0.8, price_at_signal=481.15,
        ))
        assert result["ok"] is False
        assert result["rejected_by"] == "strategy_verification"

        rate = json.loads(tool.execute(mode="hit_rate", setup_type=CANONICAL_TREND_SETUP, horizon_days=5))
        assert rate["sample_count"] == 0, "a rejected row still reached the journal"

    def test_a_batch_records_the_good_rows_and_reports_the_bad_one(self, tmp_path, monkeypatch):
        """One bad row must not cost the scan its other calls."""
        tool = self._tool(tmp_path, monkeypatch, "short", 216.90)
        result = json.loads(tool.execute(mode="record_batch", signals=[
            {"ticker": "NVDA.US", "setup_type": "ut_bot_heikin_ashi_short", "action": "SHORT",
             "conviction": 0.78, "price_at_signal": 216.85},
            {"ticker": "AAPL.US", "setup_type": "vish_long", "action": "BUY",
             "conviction": 0.75, "price_at_signal": 314.92},
        ]))
        assert result["recorded_count"] == 1
        assert result["recorded"][0]["ticker"] == "NVDA.US"
        assert result["failed"][0]["ticker"] == "AAPL.US"
        assert result["failed"][0]["rejected_by"] == "strategy_verification"

    def test_the_stored_setup_type_is_the_canonical_one(self, tmp_path, monkeypatch):
        tool = self._tool(tmp_path, monkeypatch, "short", 216.90)
        result = json.loads(tool.execute(
            mode="record", ticker="NVDA.US", setup_type="ut_bot_heikin_ashi_short",
            action="SHORT", conviction=0.78, price_at_signal=216.85,
        ))
        assert result["setup_type"] == CANONICAL_TREND_SETUP


class TestOpenSignals:
    """23 real recorded calls rendered as a completely empty Journal page.

    Hit rate, calibration and the avoid list all need OUTCOMES, and a signal
    recorded today has none for at least a day -- so a day's work was
    indistinguishable from a journal that had never been written to.
    """

    def _conn(self, tmp_path):
        from src.plutus_ext.memory import connect

        return connect(tmp_path / "j.db")

    def test_a_recorded_but_unsettled_signal_is_visible(self, tmp_path):
        from src.plutus_ext.memory import open_signals, record_signal

        conn = self._conn(tmp_path)
        record_signal(conn, ticker="NVDA.US", setup_type="vish_trend", signal_direction=-1,
                      conviction=0.78, price_at_signal=216.85, signal_date="2026-08-20",
                      sector="Information Technology")
        rows = open_signals(conn)
        assert len(rows) == 1
        # Stored bare: the journal folds the domestic suffix so one call is one
        # row whichever spelling recorded it. `vish_scan` returns "AJG" and
        # `vish_signal` evidence carries "AJG.US"; both were being journaled,
        # so 48 calls on 2026-08-20 became 96 rows.
        assert rows[0]["ticker"] == "NVDA"
        assert rows[0]["direction"] == "short"
        assert rows[0]["horizons_settled"] == 0
        assert rows[0]["horizons_total"] == 4

    def test_a_fully_settled_signal_drops_off_the_open_list(self, tmp_path):
        from src.plutus_ext.memory import DEFAULT_HORIZONS, mark_to_market, open_signals, record_signal

        conn = self._conn(tmp_path)
        journal_id = record_signal(conn, ticker="NVDA.US", setup_type="vish_trend",
                                   signal_direction=-1, conviction=0.78, price_at_signal=216.85,
                                   signal_date="2026-08-20")
        for horizon in DEFAULT_HORIZONS:
            mark_to_market(conn, journal_id=journal_id, horizon_days=horizon, price_at_horizon=210.0)
        assert open_signals(conn) == []

    def test_a_partially_settled_signal_stays_open(self, tmp_path):
        """It still has horizons to come; hiding it would lose it from view."""
        from src.plutus_ext.memory import mark_to_market, open_signals, record_signal

        conn = self._conn(tmp_path)
        journal_id = record_signal(conn, ticker="NVDA.US", setup_type="vish_trend",
                                   signal_direction=-1, conviction=0.78, price_at_signal=216.85,
                                   signal_date="2026-08-20")
        mark_to_market(conn, journal_id=journal_id, horizon_days=1, price_at_horizon=214.0)
        rows = open_signals(conn)
        assert len(rows) == 1 and rows[0]["horizons_settled"] == 1

    def test_an_empty_journal_returns_an_empty_list_not_an_error(self, tmp_path):
        from src.plutus_ext.memory import open_signals

        assert open_signals(self._conn(tmp_path)) == []


def test_one_call_is_one_row_whichever_spelling_recorded_it(tmp_path):
    """48 calls on 2026-08-20 became 96 rows on production.

    The unique index is (ticker, setup_type, signal_date) and
    `canonical_setup_type` already folds every spelling of the setup — but
    nothing folded the TICKER, and the two tools disagree: `vish_scan` returns
    bare "AJG" while `vish_signal` evidence carries "AJG.US". Left alone this
    doubles every hit rate's sample the moment settlement starts working.
    """
    from src.plutus_ext.memory import connect, record_signal

    conn = connect(tmp_path / "j.db")
    common = dict(setup_type="vish", signal_direction=1, conviction=0.5,
                  price_at_signal=259.61, signal_date="2026-08-20")
    first = record_signal(conn, ticker="AJG", **common)
    second = record_signal(conn, ticker="AJG.US", **common)

    assert first == second, "the second spelling opened a second row"
    rows = conn.execute("SELECT ticker FROM journal").fetchall()
    assert [r[0] for r in rows] == ["AJG"]


def test_a_foreign_listing_is_not_folded_into_the_domestic_one(tmp_path):
    """The protection this must not cost: AJG.MI is a different instrument."""
    from src.plutus_ext.memory import connect, record_signal

    conn = connect(tmp_path / "j.db")
    common = dict(setup_type="vish", signal_direction=1, conviction=0.5,
                  price_at_signal=100.0, signal_date="2026-08-20")
    record_signal(conn, ticker="AJG.US", **common)
    record_signal(conn, ticker="AJG.MI", **common)
    tickers = sorted(r[0] for r in conn.execute("SELECT ticker FROM journal"))
    assert tickers == ["AJG", "AJG.MI"]


def test_a_horizon_whose_session_has_not_printed_is_not_settled(tmp_path):
    """68 of 96 marks came back at ~0.000%.

    Settlement priced every horizon at the latest available close, so a horizon
    whose own session had not printed yet settled against the ENTRY bar — PRU's
    2026-08-20 and 2026-08-21 signals both marked at 121.15, and the hit rate
    was made of rounding noise. An unprinted horizon is not settleable; it stays
    due inside its grace window for the next sweep.
    """
    from src.plutus_ext.memory import connect, record_signal, mark_due_signals

    conn = connect(tmp_path / "j.db")
    record_signal(conn, ticker="PRU", setup_type="vish", signal_direction=1,
                  conviction=0.5, price_at_signal=120.59, signal_date="2026-08-21")

    seen = {}

    def price_fn(ticker, as_of=None, after=None):
        # Only the 2026-08-21 bar exists; the horizon lands on 2026-08-22.
        seen["after"] = after
        bars = {"2026-08-21": 121.15}
        candidates = [d for d in bars if (not as_of or d <= as_of) and (not after or d > after)]
        return bars[max(candidates)] if candidates else None

    result = mark_due_signals(conn, price_fn=price_fn, today="2026-08-22")

    assert seen["after"] == "2026-08-21", "the signal date was not passed as a lower bound"
    assert not result["marked"], "settled a horizon whose session has not printed"
    assert result["skipped"], "the horizon should stay due, not vanish"
    assert conn.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0] == 0

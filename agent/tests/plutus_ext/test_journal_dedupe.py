"""One journalled call per setup per ticker per session date.

The scan runs twice a weekday (09:30 and 16:30 ET) and can be re-run by hand,
and `record_signal` was a bare INSERT -- so the same call was written again on
every pass. Measured on production 2026-08-21: 192 rows that were 96 real
calls, every (ticker, setup, date) group holding exactly two copies. A hit
rate computed from that counts every signal twice, which is not a rounding
error but a fabricated sample size, and the sample size is what sizes the next
real-money call.

`portfolio_snapshots` already had this right -- "a day can be corrected but
never duplicated" -- and the journal simply never did.
"""

from __future__ import annotations

import sqlite3

import pytest

from src.plutus_ext.memory import connect, record_signal


@pytest.fixture()
def conn() -> sqlite3.Connection:
    # Through connect(), which is the only path production uses: it applies the
    # schema AND the uniqueness migration. Applying _SCHEMA alone would test a
    # journal with no constraint on it.
    return connect(":memory:")


def _record(connection: sqlite3.Connection, **over: object) -> int:
    kwargs: dict[str, object] = {
        "ticker": "NVDA",
        "setup_type": "vish_trend",
        "signal_direction": -1,
        "conviction": 0.65,
        "price_at_signal": 216.85,
        "signal_date": "2026-08-21",
        "sector": "Information Technology",
    }
    kwargs.update(over)
    return record_signal(connection, **kwargs)  # type: ignore[arg-type]


def test_recording_the_same_call_twice_keeps_one_row(conn):
    first = _record(conn)
    second = _record(conn)
    assert conn.execute("SELECT count(*) FROM journal").fetchone()[0] == 1
    # The SAME row, so a settled outcome still attaches to the call it graded
    # rather than orphaning against a duplicate.
    assert first == second


def test_a_re_run_corrects_the_call_rather_than_adding_another(conn):
    _record(conn, conviction=0.65, price_at_signal=216.85)
    _record(conn, conviction=0.80, price_at_signal=215.10)
    assert conn.execute("SELECT conviction, price_at_signal FROM journal").fetchone() == (
        0.80,
        215.10,
    )


def test_the_same_ticker_on_a_different_session_date_is_a_separate_call(conn):
    _record(conn, signal_date="2026-08-20")
    _record(conn, signal_date="2026-08-21")
    assert conn.execute("SELECT count(*) FROM journal").fetchone()[0] == 2


def test_a_different_setup_on_the_same_day_is_a_separate_call(conn):
    _record(conn, setup_type="vish_trend")
    _record(conn, setup_type="vish_meanrev")
    assert conn.execute("SELECT count(*) FROM journal").fetchone()[0] == 2


def test_the_twice_daily_scan_cannot_double_count_a_day(conn):
    """Open run, close run, and two hand re-runs are still one call."""
    for _ in range(4):
        _record(conn)
    assert conn.execute("SELECT count(*) FROM journal").fetchone()[0] == 1


# --- Migrating a database that already holds duplicates --------------------


def _legacy_conn() -> sqlite3.Connection:
    """A journal as it existed before the unique index: no constraint."""
    c = sqlite3.connect(":memory:")
    c.executescript(
        """
        CREATE TABLE journal (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL, setup_type TEXT NOT NULL, sector TEXT,
            signal_direction INTEGER NOT NULL, conviction REAL NOT NULL,
            price_at_signal REAL NOT NULL, signal_date TEXT NOT NULL
        );
        CREATE TABLE outcomes (
            journal_id INTEGER NOT NULL REFERENCES journal(id),
            horizon_days INTEGER NOT NULL, price_at_horizon REAL NOT NULL,
            return_pct REAL NOT NULL, PRIMARY KEY (journal_id, horizon_days)
        );
        """
    )
    for _ in range(2):
        c.execute(
            "INSERT INTO journal (ticker, setup_type, sector, signal_direction, "
            "conviction, price_at_signal, signal_date) VALUES "
            "('NVDA','vish_trend','IT',-1,0.65,216.85,'2026-08-21')"
        )
    c.commit()
    return c


def test_the_migration_collapses_duplicates_that_predate_the_index():
    from src.plutus_ext.memory import _enforce_one_call_per_day

    c = _legacy_conn()
    assert c.execute("SELECT count(*) FROM journal").fetchone()[0] == 2
    _enforce_one_call_per_day(c)
    assert c.execute("SELECT count(*) FROM journal").fetchone()[0] == 1


def test_the_migration_keeps_the_row_settled_outcomes_point_at():
    """Outcomes reference the LOWEST id, so dropping it would orphan a graded
    result — the one thing a hit rate cannot afford to lose."""
    from src.plutus_ext.memory import _enforce_one_call_per_day

    c = _legacy_conn()
    kept = c.execute("SELECT MIN(id) FROM journal").fetchone()[0]
    c.execute(
        "INSERT INTO outcomes (journal_id, horizon_days, price_at_horizon, return_pct) "
        "VALUES (?, 5, 220.0, 1.5)",
        (kept,),
    )
    c.commit()
    _enforce_one_call_per_day(c)
    assert c.execute("SELECT id FROM journal").fetchone()[0] == kept
    assert c.execute("SELECT count(*) FROM outcomes").fetchone()[0] == 1


def test_the_migration_is_idempotent_and_safe_on_a_clean_database():
    from src.plutus_ext.memory import _enforce_one_call_per_day

    c = connect(":memory:")
    for _ in range(3):
        _enforce_one_call_per_day(c)
    assert c.execute("SELECT count(*) FROM journal").fetchone()[0] == 0


def test_connect_on_a_duplicated_database_does_not_raise():
    """The index cannot live in the schema script: against existing duplicates
    the CREATE raises IntegrityError, which would fail every connect."""
    from src.plutus_ext.memory import _enforce_one_call_per_day

    c = _legacy_conn()
    _enforce_one_call_per_day(c)  # must not raise
    with pytest.raises(sqlite3.IntegrityError):
        c.execute(
            "INSERT INTO journal (ticker, setup_type, sector, signal_direction, "
            "conviction, price_at_signal, signal_date) VALUES "
            "('NVDA','vish_trend','IT',-1,0.65,216.85,'2026-08-21')"
        )

"""Memory/learning system: pattern-memory, forward journal, avoid-list,
calibration tracking.

SQLite, stdlib only (ponytail: matches the lightweight-local pattern already
used by agent/src/shadow_account/storage.py; no new service dependency).
Deliberately separate from Shadow Account: Shadow Account retrospectively
grades the USER's own past trades; this module forward-tracks THIS
strategy's own signals to answer "did this setup actually work."
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from contextlib import closing
import inspect
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from src.agent.tools import BaseTool
from src.config.paths import get_runtime_root

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL,
    setup_type TEXT NOT NULL,
    sector TEXT,
    signal_direction INTEGER NOT NULL,
    conviction REAL NOT NULL,
    price_at_signal REAL NOT NULL,
    signal_date TEXT NOT NULL
);

-- One call per setup per ticker per session date.
--
-- This was a bare INSERT, and the scan runs TWICE a weekday (09:30 and 16:30
-- ET) plus whenever "Run now" is pressed -- so the same call was journalled
-- again on every pass. Measured on production 2026-08-21: 192 rows that were
-- 96 real calls, every single (ticker, setup, date) group holding exactly two
-- copies. A hit rate computed from that counts every signal twice, which is
-- not a rounding error, it is a fabricated sample size.
--
-- `portfolio_snapshots` below already got this right -- "a day can be
-- corrected but never duplicated" -- and the journal simply never did.
--
-- Created by _enforce_one_call_per_day() rather than here: on a database that
-- already holds duplicates the CREATE raises IntegrityError, and inside this
-- executescript that would take the whole journal down on every connect.

CREATE TABLE IF NOT EXISTS outcomes (
    journal_id INTEGER NOT NULL REFERENCES journal(id),
    horizon_days INTEGER NOT NULL,
    price_at_horizon REAL NOT NULL,
    return_pct REAL NOT NULL,
    PRIMARY KEY (journal_id, horizon_days)
);

-- Portfolio value over time. The ONLY source of the equity curve on the
-- Portfolio page: nothing back-fills, simulates, or interpolates this table.
-- A row exists because a live broker read succeeded on that UTC date, full
-- stop. snapshot_date is the primary key so a day can be corrected but never
-- duplicated -- see record_portfolio_snapshot.
CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    snapshot_date TEXT PRIMARY KEY,
    recorded_at TEXT NOT NULL,
    market_value REAL NOT NULL,
    unrealized_pnl REAL NOT NULL,
    cash REAL,
    position_count INTEGER NOT NULL
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    # Fresh install: the runtime root may not exist yet (get_runtime_root does
    # not create it), and sqlite3 will not create a missing parent directory --
    # it raises "unable to open database file". Every caller of this module
    # goes through connect(), so the mkdir belongs here rather than in each of
    # them. ":memory:" and sqlite URIs have no parent to create.
    if isinstance(db_path, Path) or (isinstance(db_path, str) and db_path and not db_path.startswith((":", "file:"))):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(_SCHEMA)
    _enforce_one_call_per_day(conn)
    return conn


def _enforce_one_call_per_day(conn: sqlite3.Connection) -> None:
    """Collapse duplicate calls, then make more of them impossible.

    `record_signal` was a bare INSERT, and the scan runs twice a weekday plus
    whenever it is re-run by hand -- so an existing database holds the same
    call several times over. Production carried 192 rows that were 96 real
    calls, every (ticker, setup, date) group holding exactly two copies, and a
    hit rate read off that counted every signal twice.

    The unique index cannot simply be declared in the schema: against those
    rows the CREATE raises IntegrityError, which inside `executescript` would
    fail every connect and take the journal down entirely. So the duplicates
    are collapsed first, keeping the LOWEST id in each group -- the row any
    already-settled `outcomes` point at, so no graded result is orphaned --
    and only then is the index created.

    Idempotent: on a clean database both steps are no-ops.
    """
    with closing(conn.cursor()) as cur:
        cur.execute(
            "DELETE FROM outcomes WHERE journal_id IN ("
            "  SELECT id FROM journal WHERE id NOT IN ("
            "    SELECT MIN(id) FROM journal GROUP BY ticker, setup_type, signal_date"
            "  )"
            ")"
        )
        cur.execute(
            "DELETE FROM journal WHERE id NOT IN ("
            "  SELECT MIN(id) FROM journal GROUP BY ticker, setup_type, signal_date"
            ")"
        )
        removed = cur.rowcount
        cur.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS journal_one_call_per_day "
            "ON journal (ticker, setup_type, signal_date)"
        )
        conn.commit()
    if removed:
        logger.warning(
            "journal: collapsed %d duplicate call(s); hit rates computed before "
            "now counted them more than once", removed
        )


def _default_db_path() -> Path:
    return get_runtime_root() / "plutus_memory.db"


def _canonical_journal_ticker(ticker: str) -> str:
    """One spelling per instrument, so one call is one row.

    Only the domestic suffix is folded: AJG and AJG.US are one listing, while
    AJG.MI is a different one and keeps its own row.
    """
    text = str(ticker or "").strip().upper()
    # Only the domestic suffix folds: AJG and AJG.US are one listing, while
    # AJG.MI is a different one and keeps its own row.
    return text[:-3] if text.endswith(".US") else text


def record_signal(
    conn: sqlite3.Connection,
    *,
    ticker: str,
    setup_type: str,
    signal_direction: int,
    conviction: float,
    price_at_signal: float,
    signal_date: str,
    sector: str | None = None,
) -> int:
    # The unique index is (ticker, setup_type, signal_date) and
    # `canonical_setup_type` already folds every spelling of the setup -- but
    # nothing folded the TICKER, and the two tools disagree: `vish_scan`
    # returns bare "AJG" while `vish_signal` evidence carries "AJG.US". Both
    # got journaled, so 48 calls on 2026-08-20 became 96 rows. That is the
    # every-signal-counted-twice bug the index was written to kill, coming back
    # through the symbol string; left alone it would double every hit rate's
    # sample the moment settlement started working.
    ticker = _canonical_journal_ticker(ticker)
    if signal_direction not in (1, -1):
        raise ValueError(f"signal_direction must be 1 (long) or -1 (short), got {signal_direction!r}")
    if not 0 <= conviction <= 1:
        raise ValueError(f"conviction must be within [0, 1], got {conviction!r}")
    with closing(conn.cursor()) as cur:
        # Re-recording the same call updates it rather than adding a second
        # row: a re-run may legitimately carry a corrected price or conviction,
        # but it is still ONE call and must stay one row. Returning the
        # existing id keeps the caller's "recorded" count honest.
        cur.execute(
            "INSERT INTO journal (ticker, setup_type, sector, signal_direction, conviction, "
            "price_at_signal, signal_date) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (ticker, setup_type, signal_date) DO UPDATE SET "
            "sector = excluded.sector, signal_direction = excluded.signal_direction, "
            "conviction = excluded.conviction, price_at_signal = excluded.price_at_signal",
            (ticker, setup_type, sector, signal_direction, conviction, price_at_signal, signal_date),
        )
        conn.commit()
        # Resolved by lookup, never from lastrowid: after an upsert that takes
        # the UPDATE path SQLite still reports the rowid the INSERT *would*
        # have used, so trusting it handed callers an id for a row that does
        # not exist and mark_to_market raised "no journal entry 2".
        row = cur.execute(
            "SELECT id FROM journal WHERE ticker = ? AND setup_type = ? AND signal_date = ?",
            (ticker, setup_type, signal_date),
        ).fetchone()
        return int(row[0])


# ---------------------------------------------------------------------------
# The signal-scan action vocabulary -> journal direction.
#
# The scan classifies every candidate into one of five buckets. Only two of
# them are a forward-testable directional call on a setup:
#
#   BUY   -> +1   a fresh long thesis, measurable as a forward return.
#   SHORT -> -1   a fresh short thesis, same but inverted.
#
# The other three are deliberately NOT journaled, and that is a correctness
# rule, not an omission:
#
#   WATCH         is the explicit absence of a call. Journaling it would
#                 manufacture a signal the scan refused to make and would
#                 drag every setup's hit rate toward whatever the market did.
#   CLOSE         is an exit on a position already held. Its forward return
#                 from the exit price measures the opposite of what was
#                 decided, and it says nothing about the entry setup.
#   AVERAGE DOWN  is position management on an existing holding, not a fresh
#                 setup firing. Folding it into a setup_type's hit rate mixes
#                 "did this pattern work" with "did adding to a loser work".
#
# An action outside this vocabulary is an ERROR, never a silent skip -- a
# typo'd bucket must not quietly discard a signal the scan did produce.
# ---------------------------------------------------------------------------
ACTION_DIRECTIONS = {"BUY": 1, "SHORT": -1}
NON_SIGNAL_ACTIONS = frozenset({"WATCH", "CLOSE", "AVERAGE DOWN"})

# Forward-performance horizons, in calendar days from the signal date.
DEFAULT_HORIZONS = (1, 5, 10, 20)

# How far past its due date a horizon may still be marked. The only price
# source available here is a CURRENT quote, so a mark that lands late records
# today's price against an older horizon -- a 1-day outcome marked after a
# weekend is really a 3-day outcome. A few days of drift is the unavoidable
# cost of a daily scan (Friday signals come due on a closed market); weeks of
# drift is a fabricated number. Past the grace window the outcome is dropped
# rather than recorded wrong -- a missing outcome is honest, a false one is not.
DEFAULT_GRACE_DAYS = 3

# Below this, a "hit rate" is a small-sample artifact rather than a rate. See
# sample_caveat: the count always travels with the rate, and under this
# threshold a plain-language warning travels with it too.
THIN_SAMPLE_MAX = 20


def normalize_action(action: Any) -> str:
    """Fold an action label to its canonical uppercase form.

    Accepts the spelling variants a model actually emits -- ``average_down``,
    ``average-down``, ``Average Down`` -- so a formatting difference is not
    mistaken for an unknown bucket.
    """
    if not isinstance(action, str):
        return ""
    return " ".join(action.replace("_", " ").replace("-", " ").split()).upper()


def direction_for_action(action: Any) -> int | None:
    """Return +1/-1 for a directional action, None for anything else.

    None covers both "explicitly not a signal" (WATCH/CLOSE/AVERAGE DOWN) and
    "not a known action"; callers that must tell those apart check
    :data:`NON_SIGNAL_ACTIONS` directly.
    """
    return ACTION_DIRECTIONS.get(normalize_action(action))


def open_signals(conn: sqlite3.Connection, *, limit: int = 200) -> list[dict[str, Any]]:
    """Journalled calls that have not fully settled yet.

    The Journal page rendered hit rate, calibration and the avoid list -- all
    three of which need OUTCOMES. A signal recorded today has none for at
    least a day, so 23 real recorded calls displayed as a completely empty
    page, indistinguishable from a journal that had never been written to.
    That is the same "absence looks like failure" shape the caveats elsewhere
    in this module exist to prevent.

    A row is open while any of its horizons is still unmarked.
    """
    query = (
        "SELECT j.id, j.ticker, j.setup_type, j.sector, j.signal_direction, "
        "       j.conviction, j.price_at_signal, j.signal_date, "
        "       COUNT(o.horizon_days) AS settled "
        "FROM journal j LEFT JOIN outcomes o ON o.journal_id = j.id "
        "GROUP BY j.id HAVING settled < ? "
        "ORDER BY j.signal_date DESC, j.id DESC LIMIT ?"
    )
    with closing(conn.cursor()) as cur:
        rows = cur.execute(query, (len(DEFAULT_HORIZONS), limit)).fetchall()
    return [
        {
            "journal_id": row[0],
            "ticker": row[1],
            "setup_type": row[2],
            "sector": row[3],
            "direction": "long" if row[4] == 1 else "short",
            "conviction": row[5],
            "price_at_signal": row[6],
            "signal_date": row[7],
            "horizons_settled": row[8],
            "horizons_total": len(DEFAULT_HORIZONS),
        }
        for row in rows
    ]


def sample_caveat(sample_count: int) -> str | None:
    """Return a plain-language warning for a thin sample, or None.

    A hit rate over 3 signals and one over 300 are the same number with
    completely different meaning. The count is always returned alongside the
    rate, but a count is easy to drop when the number is quoted downstream;
    this sentence is much harder to drop silently.
    """
    if sample_count <= 0:
        return (
            "no outcomes have been journaled for this setup yet -- this is an "
            "absence of evidence, not evidence that the setup has no edge"
        )
    if sample_count < THIN_SAMPLE_MAX:
        return (
            f"based on only {sample_count} recorded outcome(s) -- too few to be a "
            f"rate. Always state the sample size next to this number and never "
            f"present it as an established hit rate"
        )
    return None


_SNAPSHOT_COLUMNS = (
    "snapshot_date", "recorded_at", "market_value", "unrealized_pnl", "cash", "position_count"
)


def record_portfolio_snapshot(
    conn: sqlite3.Connection,
    *,
    market_value: float,
    unrealized_pnl: float,
    position_count: int,
    cash: float | None = None,
    now: str | None = None,
) -> str:
    """Record today's portfolio value. Returns the UTC date the row is keyed on.

    Idempotent per UTC day: a second call on the same date REPLACEs that day's
    row rather than appending a duplicate, so the curve has exactly one point
    per day no matter how often the operator loads the page.

    Callers must not invoke this for a failed broker read. ``portfolio.py``
    returns ``{"ok": False, ...}`` when the connector is unreachable, and
    recording zeros for that would write a crash that never happened into the
    equity curve permanently -- a gap in the line is honest, a false drop is
    not. ``portfolio.snapshot_from_payload`` enforces this by returning None,
    which is what callers should skip on.

    *now* is the UTC ISO timestamp to attribute the reading to; it is injected
    rather than read from the clock so tests are deterministic.
    """
    recorded_at = now or datetime.now(timezone.utc).isoformat()
    snapshot_date = recorded_at[:10]
    conn.execute(
        "INSERT OR REPLACE INTO portfolio_snapshots (snapshot_date, recorded_at, market_value, "
        "unrealized_pnl, cash, position_count) VALUES (?, ?, ?, ?, ?, ?)",
        (snapshot_date, recorded_at, float(market_value), float(unrealized_pnl), cash, int(position_count)),
    )
    conn.commit()
    return snapshot_date


def portfolio_history(
    conn: sqlite3.Connection, *, days: int | None = None, today: str | None = None
) -> list[dict[str, Any]]:
    """Recorded snapshots, oldest first. Empty on a fresh DB -- a valid state.

    *days* is a calendar-age window, not a row limit: an operator who opens
    the page once a month would otherwise get ``days=30`` worth of rows
    spanning years. ISO dates compare correctly as strings, so the cutoff is
    plain SQL.
    """
    query = f"SELECT {', '.join(_SNAPSHOT_COLUMNS)} FROM portfolio_snapshots"
    params: list[Any] = []
    if days is not None:
        anchor_date = date.fromisoformat(today) if today else datetime.now(timezone.utc).date()
        query += " WHERE snapshot_date >= ?"
        params.append((anchor_date - timedelta(days=days)).isoformat())
    query += " ORDER BY snapshot_date ASC"
    return [dict(zip(_SNAPSHOT_COLUMNS, row)) for row in conn.execute(query, params).fetchall()]


def mark_to_market(
    conn: sqlite3.Connection, *, journal_id: int, horizon_days: int, price_at_horizon: float
) -> float:
    row = conn.execute(
        "SELECT price_at_signal, signal_direction FROM journal WHERE id = ?", (journal_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"no journal entry {journal_id}")
    price_at_signal, direction = row
    return_pct = (price_at_horizon - price_at_signal) / price_at_signal * 100 * direction
    conn.execute(
        "INSERT OR REPLACE INTO outcomes (journal_id, horizon_days, price_at_horizon, return_pct) "
        "VALUES (?, ?, ?, ?)",
        (journal_id, horizon_days, price_at_horizon, return_pct),
    )
    conn.commit()
    return return_pct


def due_marks(
    conn: sqlite3.Connection,
    *,
    today: str,
    horizons: tuple[int, ...] = DEFAULT_HORIZONS,
    grace_days: int = DEFAULT_GRACE_DAYS,
) -> list[dict[str, Any]]:
    """Journal entries with a horizon that is due and not yet marked.

    This is where idempotency lives. The ``NOT EXISTS`` clause excludes any
    (journal_id, horizon_days) pair that already has an outcome row, so a
    second sweep on the same day returns an empty list and marks nothing --
    rather than re-marking a settled horizon at a newer price, which would
    silently rewrite history every time the scan ran.

    A horizon is due at ``age >= horizon`` and stays markable until
    ``horizon + grace_days``; see DEFAULT_GRACE_DAYS for why the window closes.
    """
    anchor = date.fromisoformat(today)
    pending: list[dict[str, Any]] = []
    for horizon in sorted(horizons):
        rows = conn.execute(
            "SELECT j.id, j.ticker, j.signal_date FROM journal j WHERE NOT EXISTS ("
            "SELECT 1 FROM outcomes o WHERE o.journal_id = j.id AND o.horizon_days = ?"
            ") ORDER BY j.id",
            (horizon,),
        ).fetchall()
        for journal_id, ticker, signal_date in rows:
            age_days = (anchor - date.fromisoformat(signal_date)).days
            if horizon <= age_days <= horizon + grace_days:
                pending.append(
                    {
                        "journal_id": journal_id,
                        "ticker": ticker,
                        # Carried so settlement can price each horizon at ITS
                        # OWN date and refuse a bar that is not later than the
                        # signal. Without it `_horizon_date` returned None, the
                        # dated lookup silently fell back to the latest close,
                        # and 68 of 96 marks settled at ~0.000%.
                        "signal_date": signal_date,
                        "horizon_days": horizon,
                        "age_days": age_days,
                    }
                )
    return pending


def expired_marks(
    conn: sqlite3.Connection,
    *,
    today: str,
    horizons: tuple[int, ...] = DEFAULT_HORIZONS,
    grace_days: int = DEFAULT_GRACE_DAYS,
) -> int:
    """Count horizons that came due, were never marked, and can no longer be.

    Dropping a stale horizon is deliberate -- marking a 1-day outcome three
    weeks late records today's price against a window that closed, and a
    missing outcome is honest where a false one is not. But the drop was also
    INVISIBLE, and that is the part that matters here: if the scan misses a
    stretch of days, every hit rate afterwards is computed only over the
    signals that happened to get marked in time, with nothing saying so. That
    is survivorship bias in the exact number the agent quotes as conviction.

    Counting them does not resurrect them. It lets the rate carry its own
    coverage.
    """
    anchor = date.fromisoformat(today)
    expired = 0
    for horizon in sorted(horizons):
        rows = conn.execute(
            "SELECT j.signal_date FROM journal j WHERE NOT EXISTS ("
            "SELECT 1 FROM outcomes o WHERE o.journal_id = j.id AND o.horizon_days = ?"
            ")",
            (horizon,),
        ).fetchall()
        for (signal_date,) in rows:
            if (anchor - date.fromisoformat(signal_date)).days > horizon + grace_days:
                expired += 1
    return expired


def _horizon_date(signal_date: Any, horizon_days: Any) -> str | None:
    """Calendar date a horizon settles on, or None when it cannot be derived."""
    try:
        return (
            date.fromisoformat(str(signal_date)) + timedelta(days=int(horizon_days))
        ).isoformat()
    except (TypeError, ValueError):
        return None


def _price_fn_arity(price_fn: Callable[..., float | None]) -> int:
    """How many arguments *price_fn* accepts.

    One-argument stubs in the tests keep working and settle at the latest
    close, exactly as before; the real reader takes the horizon date and the
    signal date so it can refuse a bar that has not printed yet.
    """
    try:
        return len(inspect.signature(price_fn).parameters)
    except (TypeError, ValueError):
        return 1


def mark_due_signals(
    conn: sqlite3.Connection,
    *,
    price_fn: Callable[[str], float | None],
    today: str | None = None,
    horizons: tuple[int, ...] = DEFAULT_HORIZONS,
    grace_days: int = DEFAULT_GRACE_DAYS,
) -> dict[str, Any]:
    """Mark every due, unmarked horizon to market. Safe to run repeatedly.

    Idempotent twice over: :func:`due_marks` never returns a horizon that
    already has an outcome, and :func:`mark_to_market` writes on the
    (journal_id, horizon_days) primary key. Running twice in one day is a
    no-op the second time.

    *price_fn* returns the current price for a ticker, or None when no price
    could be read. It is injected rather than imported so tests are
    deterministic and so this function has no broker dependency of its own.
    It is called at most once per ticker no matter how many horizons are due.

    A ticker with no available price is reported in ``skipped`` and left
    unmarked -- it stays due (within its grace window) for the next run. This
    is a research journal: nothing here reads, places, or affects an order.
    """
    anchor = today or datetime.now(timezone.utc).date().isoformat()
    pending = due_marks(conn, today=anchor, horizons=horizons, grace_days=grace_days)

    prices: dict[tuple[str, str | None], float | None] = {}
    marked: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for item in pending:
        ticker = item["ticker"]
        # Each horizon settles at ITS OWN date, so the cache is keyed on both.
        # Keyed on the ticker alone, a 1-day and a 20-day horizon shared one
        # price -- the latest close -- which made every return ~0.
        horizon_date = _horizon_date(item.get("signal_date"), item.get("horizon_days"))
        key = (ticker, horizon_date)
        if key not in prices:
            try:
                takes = _price_fn_arity(price_fn)
                if takes >= 3:
                    prices[key] = price_fn(ticker, horizon_date, item.get("signal_date"))
                elif takes >= 2:
                    prices[key] = price_fn(ticker, horizon_date)
                else:
                    prices[key] = price_fn(ticker)
            except Exception:  # noqa: BLE001 - one dead symbol must not abort the sweep.
                logger.warning("could not read a price for %s while marking to market", ticker, exc_info=True)
                prices[key] = None
        price = prices[key]
        if price is None:
            skipped.append({**item, "reason": "no price available"})
            continue
        return_pct = mark_to_market(
            conn, journal_id=item["journal_id"], horizon_days=item["horizon_days"], price_at_horizon=price
        )
        marked.append({**item, "price_at_horizon": price, "return_pct": round(return_pct, 4)})

    expired = expired_marks(conn, today=anchor, horizons=horizons, grace_days=grace_days)
    return {
        "as_of": anchor,
        "marked": marked,
        "skipped": skipped,
        # Past their grace window and unmarkable forever. Reported so a gap in
        # scan coverage shows up as a number rather than as a quietly
        # optimistic hit rate.
        "expired_unmarked": expired,
    }


def _current_price(ticker: str) -> float | None:
    """Current price for *ticker* from the connected broker, or None.

    Imported lazily: this keeps ``memory.py`` free of a trading-service
    dependency at import time (the HTTP layer imports this module for
    read-only journal queries). Mirrors the quote-field fallback in
    ``portfolio.py``. Read-only -- ``get_quote`` places nothing.
    """
    from src.trading.service import get_quote

    quote = get_quote(ticker)
    if quote.get("status") != "ok":
        return None
    fields = quote.get("quote") or {}
    price = fields.get("last") or fields.get("close")
    return float(price) if price else None


def historical_hit_rate(
    conn: sqlite3.Connection,
    *,
    setup_type: str,
    horizon_days: int,
    ticker: str | None = None,
    sector: str | None = None,
) -> dict[str, Any]:
    query = (
        "SELECT o.return_pct FROM outcomes o JOIN journal j ON j.id = o.journal_id "
        "WHERE j.setup_type = ? AND o.horizon_days = ?"
    )
    params: list[Any] = [setup_type, horizon_days]
    if ticker:
        query += " AND j.ticker = ?"
        params.append(ticker)
    if sector:
        query += " AND j.sector = ?"
        params.append(sector)
    rows = conn.execute(query, params).fetchall()
    # The caveat is attached HERE, not in the tool or the HTTP route, because
    # both of those read through this function -- a rate that leaves this
    # function is always accompanied by its sample count and, when the sample
    # is thin, by a sentence saying so.
    if not rows:
        return {"sample_count": 0, "hit_rate": None, "caveat": sample_caveat(0)}
    hits = sum(1 for (r,) in rows if r > 0)
    # Coverage travels with the rate. A rate computed over the signals that
    # happened to get marked in time, with the rest silently dropped, is
    # survivorship bias in the number the agent quotes as conviction.
    dropped = expired_marks(conn, today=datetime.now(timezone.utc).date().isoformat())
    result = {
        "sample_count": len(rows),
        "hit_rate": round(hits / len(rows), 4),
        "caveat": sample_caveat(len(rows)),
    }
    if dropped:
        result["unsettled_dropped"] = dropped
        result["coverage_caveat"] = (
            f"{dropped} journaled horizon(s) passed their settlement window unmarked and "
            "were dropped, so this rate covers only the signals settled on time -- quote it "
            "with that caveat rather than as the setup's full record"
        )
    return result


def avoid_list(
    conn: sqlite3.Connection, *, horizon_days: int, min_samples: int = 5, max_hit_rate: float = 0.35
) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT j.ticker, j.setup_type, o.return_pct FROM outcomes o "
        "JOIN journal j ON j.id = o.journal_id WHERE o.horizon_days = ?",
        (horizon_days,),
    ).fetchall()
    grouped: dict[tuple[str, str], list[float]] = {}
    for ticker, setup_type, ret in rows:
        grouped.setdefault((ticker, setup_type), []).append(ret)
    flagged = []
    for (ticker, setup_type), rets in grouped.items():
        if len(rets) < min_samples:
            continue
        hit_rate = sum(1 for r in rets if r > 0) / len(rets)
        if hit_rate <= max_hit_rate:
            flagged.append(
                {"ticker": ticker, "setup_type": setup_type, "sample_count": len(rets), "hit_rate": round(hit_rate, 4)}
            )
    return flagged


def calibration_curve(conn: sqlite3.Connection, *, horizon_days: int, bins: int = 5) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT j.conviction, o.return_pct FROM outcomes o "
        "JOIN journal j ON j.id = o.journal_id WHERE o.horizon_days = ?",
        (horizon_days,),
    ).fetchall()
    bucket_width = 1.0 / bins
    buckets: dict[int, list[tuple[float, float]]] = {i: [] for i in range(bins)}
    for conviction, ret in rows:
        idx = max(0, min(int(conviction * bins), bins - 1))
        buckets[idx].append((conviction, ret))
    curve = []
    for idx in range(bins):
        entries = buckets[idx]
        low = round(idx * bucket_width, 10)
        high = round((idx + 1) * bucket_width, 10)
        if not entries:
            curve.append({"conviction_range": [low, high], "sample_count": 0, "realized_win_rate": None})
            continue
        hits = sum(1 for _, r in entries if r > 0)
        curve.append(
            {"conviction_range": [low, high], "sample_count": len(entries), "realized_win_rate": round(hits / len(entries), 4)}
        )
    return curve


class PlutusMemoryTool(BaseTool):
    name = "vish_journal"
    description = (
        "The forward-performance journal: what this strategy's own past "
        "signals actually did.\n"
        "Read modes -- 'hit_rate' (historical hit rate for a setup type; use "
        "BEFORE finalizing a pick's conviction), 'avoid_list' (auto-derived "
        "from poor forward returns), 'calibration' (stated conviction vs "
        "realized win rate). Every rate comes back with its sample_count, and "
        "with a 'caveat' when the sample is too thin to be a rate -- quote "
        "both, never the bare number. An empty or sparse result means nothing "
        "has been journaled yet, NOT that a setup has no edge.\n"
        "Write modes -- 'record_batch' journals a WHOLE scan's calls in one "
        "call: pass 'signals' as an array of {ticker, setup_type, action, "
        "conviction, price_at_signal, sector}. PREFER IT over 'record' any "
        "time you have more than one call, and run it BEFORE writing the "
        "final prose. Sixteen separate writes queued after a finished report "
        "do not survive the turn -- the journal has sat at zero rows through "
        "every scan for exactly that reason. 'record' journals ONE signal "
        "(action BUY or SHORT only; WATCH, CLOSE and AVERAGE DOWN are "
        "correctly not signals and are not journaled). Without one of these "
        "the journal stays empty and the hit rate above can never exist. "
        "'mark_due' settles signals whose 1/5/10/"
        "20-day horizons have come due, by reading current prices; run it "
        "once at the START of a scan. It is idempotent -- running it twice in "
        "a day changes nothing the second time.\n"
        "This is bookkeeping about research output. It never places, "
        "modifies, or cancels an order."
    )
    parameters = {
        "type": "object",
        "properties": {
            "mode": {
                "type": "string",
                "enum": ["hit_rate", "avoid_list", "calibration", "record", "record_batch", "mark_due"],
            },
            "setup_type": {
                "type": "string",
                "description": "The setup/pattern name, e.g. 'vish_long'. Never name it after an indicator vendor -- the operator calls this Vish's strategy. Required for hit_rate and record.",
            },
            "horizon_days": {"type": "integer", "description": "Required for hit_rate, avoid_list and calibration."},
            "ticker": {"type": "string"},
            "sector": {"type": "string"},
            "action": {
                "type": "string",
                "description": (
                    "record only: the scan's action bucket for this candidate. "
                    "BUY and SHORT are journaled; WATCH, CLOSE and AVERAGE DOWN "
                    "are accepted and deliberately not journaled."
                ),
            },
            "conviction": {
                "type": "number",
                "description": "record only: your stated confidence in this call, 0 to 1 inclusive.",
            },
            "price_at_signal": {
                "type": "number",
                "description": "record only: the price the call was made at.",
            },
            "signal_date": {
                "type": "string",
                "description": "record only: ISO date (YYYY-MM-DD) of the signal. Defaults to today (UTC).",
            },
            "today": {
                "type": "string",
                "description": "mark_due only: ISO date to settle against. Defaults to today (UTC).",
            },
            "signals": {
                "type": "array",
                "description": (
                    "record_batch only: every directional call from this scan, in "
                    "one array. Each entry takes the same fields as a single "
                    "record call. Non-signal buckets may be included and are "
                    "skipped for you."
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "ticker": {"type": "string"},
                        "setup_type": {"type": "string"},
                        "action": {"type": "string"},
                        "conviction": {"type": "number"},
                        "price_at_signal": {"type": "number"},
                        "sector": {"type": "string"},
                        "signal_date": {"type": "string"},
                    },
                    "required": ["ticker", "setup_type", "action", "conviction", "price_at_signal"],
                },
            },
        },
        "required": ["mode"],
    }
    # Not read-only: 'record' and 'mark_due' write to the journal. Beyond being
    # an honest label, this is what makes the agent loop run this tool serially
    # rather than batching calls in parallel (loop.py splits batches on exactly
    # this flag) -- concurrent writes to one SQLite file are a lock contest.
    is_readonly = False

    def execute(self, mode: str, horizon_days: int | None = None, **kwargs: Any) -> str:
        try:
            conn = connect(_default_db_path())
        except Exception as exc:  # noqa: BLE001 - an unusable journal is a reportable fact, not a crash.
            return json.dumps({"ok": False, "error": f"could not open the memory database: {exc}"})
        try:
            if mode == "record":
                result = _record_mode(conn, kwargs)
            elif mode == "record_batch":
                result = _record_batch_mode(conn, kwargs)
            elif mode == "mark_due":
                result = _mark_due_mode(conn, kwargs)
            elif mode in ("hit_rate", "avoid_list", "calibration"):
                if horizon_days is None:
                    return json.dumps({"ok": False, "error": f"horizon_days required for mode={mode}"})
                if mode == "hit_rate":
                    setup_type = kwargs.get("setup_type")
                    if not setup_type:
                        return json.dumps({"ok": False, "error": "setup_type required for mode=hit_rate"})
                    result = historical_hit_rate(
                        conn, setup_type=setup_type, horizon_days=horizon_days,
                        ticker=kwargs.get("ticker"), sector=kwargs.get("sector"),
                    )
                elif mode == "avoid_list":
                    result = {"avoid_list": avoid_list(conn, horizon_days=horizon_days)}
                else:
                    result = {"calibration_curve": calibration_curve(conn, horizon_days=horizon_days)}
            else:
                return json.dumps({"ok": False, "error": f"unknown mode {mode!r}"})
            if not result.pop("_ok", True):
                return json.dumps({"ok": False, **result}, ensure_ascii=False)
            return json.dumps({"ok": True, **result}, ensure_ascii=False)
        except Exception as exc:  # noqa: BLE001 - never raise into the agent loop.
            logger.warning("vish_journal mode=%s failed", mode, exc_info=True)
            return json.dumps({"ok": False, "error": str(exc)})
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Journal integrity: a recorded call must be one the strategy actually made.
#
# The model writes ticker, direction, conviction and price into the journal by
# hand, and it gets them wrong. A live scan journaled MSFT.US SHORT on a day
# the strategy was LONG, and prices drifted up to 1.15% from the tool's own
# close. Those rows are not cosmetic: setup_type + direction ARE the hit rate,
# and the hit rate is what sizes the next real-money call. A fabricated row
# does not just miss an edge, it teaches a false one, permanently.
#
# So the journal verifies against the strategy before it writes, rather than
# trusting the transcription. A contradicted direction is REJECTED -- a
# missing row can be re-sent, a wrong row poisons the rate forever. A drifted
# price is CORRECTED to the tool's value and reported, since the number is
# knowable and the model's copy of it is not authoritative.
# ---------------------------------------------------------------------------

# Prices move between the scan reading a quote and the journal writing it, so
# an exact match is the wrong test. Beyond this the number is not drift, it is
# a different number.
_PRICE_TOLERANCE_PCT = 0.5


# One strategy must have ONE hit-rate key. A live scan wrote three different
# setup_types for the same signal in a single day -- "vish_trend",
# "ut_bot_heikin_ashi_long" and "ut_bot_heikin_ashi_short" -- because the model
# names the setup free-hand. Each spelling is its own bucket, so the track
# record fragments into three thin samples that never accumulate and never
# reach significance, and the vendor name reappears in stored data the naming
# guards do not cover. The direction already lives in signal_direction, so it
# does not belong in the key either.
_TREND_SETUP_TOKENS = ("vish", "ut_bot", "utbot", "trend", "trailing", "heikin", "atr")
CANONICAL_TREND_SETUP = "vish_trend"


def canonical_setup_type(setup_type: Any, direction: int) -> str:
    """Fold any spelling of the trend strategy onto one key.

    Anything unrecognised passes through untouched: a genuinely different
    setup deserves its own bucket, and silently renaming it would merge two
    unrelated track records -- the opposite failure.
    """
    raw = str(setup_type or "").strip()
    # Fold separators before matching: the model writes "UT Bot Long" as often
    # as "ut_bot_long", and a token list that only knows snake_case misses half
    # the spellings it exists to catch.
    lowered = re.sub(r"[^a-z0-9]+", "_", raw.lower())
    if any(token in lowered for token in _TREND_SETUP_TOKENS):
        return CANONICAL_TREND_SETUP
    return raw


def _strategy_state(ticker: str) -> dict[str, Any] | None:
    """Current strategy state for one ticker, or None if it cannot be read.

    Imported lazily: memory.py is imported by the tool registry at startup and
    must not pull the market-data stack (and its network clients) with it.
    """
    try:
        from src.plutus_ext.vish_signal import evaluate

        end = datetime.now(timezone.utc).date().isoformat()
        start = (datetime.now(timezone.utc).date() - timedelta(days=180)).isoformat()
        return evaluate(ticker, start_date=start, end_date=end)
    except Exception as exc:  # noqa: BLE001 - unverifiable is a state, not a crash
        logger.warning("journal could not verify %s against the strategy: %s", ticker, exc)
        return None


def verify_against_strategy(
    ticker: str,
    direction: int,
    price: float,
    *,
    state_fn: Callable[[str], dict[str, Any] | None] | None = None,
) -> tuple[bool, float, str | None]:
    """Check a proposed journal row against what the strategy actually says.

    Returns ``(accept, price_to_store, note)``. ``accept`` is False only when
    the strategy CONTRADICTS the direction -- not when it merely cannot be
    read, because an outage must not silently stop the journal from recording
    a scan's work.
    """
    # Resolved at CALL time, not bound as a default: a default argument is
    # captured at import, so replacing the module attribute would never reach
    # it -- verification would quietly keep using the real network path while
    # a caller believed it had substituted one.
    resolve = state_fn if state_fn is not None else _strategy_state
    observed = resolve(ticker)
    if observed is None:
        return True, price, (
            f"could not verify {ticker} against the strategy; recorded as supplied"
        )

    state = observed.get("state")
    expected = {"long": 1, "short": -1}.get(str(state))
    if expected is not None and expected != direction:
        wanted = "SHORT" if direction == -1 else "BUY"
        return False, price, (
            f"{ticker} was journaled {wanted} but the strategy is {state} "
            f"(run started {observed.get('run_started')}). A direction the "
            f"strategy did not produce would corrupt this setup's hit rate, "
            f"so it was not recorded. Re-check the signal and re-send."
        )

    # real_close, NOT close: the strategy runs on Heikin-Ashi, so `close` is a
    # smoothed average that never traded -- 1.16% from AAPL's real close on the
    # day this was written. Verifying an entry price against it would have
    # "corrected" the price the operator could actually transact at into one
    # no exchange ever printed, and called that an integrity check.
    actual = observed.get("real_close") or observed.get("close")
    if isinstance(actual, (int, float)) and actual:
        drift = abs(price - actual) / actual * 100
        if drift > _PRICE_TOLERANCE_PCT:
            return True, float(actual), (
                f"{ticker} price {price:g} was {drift:.2f}% from the strategy's "
                f"close {actual:g}; stored the strategy's value"
            )
    return True, price, None


def _record_mode(conn: sqlite3.Connection, kwargs: dict[str, Any]) -> dict[str, Any]:
    """Journal one directional signal. See ACTION_DIRECTIONS for the mapping.

    Three distinct outcomes, and the difference between the last two matters:
      * recorded          -- a BUY or SHORT went into the journal.
      * recorded: false   -- a known non-signal bucket (WATCH/CLOSE/AVERAGE
                             DOWN). Correct and expected, not a failure.
      * ok: false         -- an unknown action, or a value record_signal
                             rejects. Surfaced as an error so a malformed call
                             is visible rather than being mistaken for the
                             harmless case above and losing a real signal.
    """
    action = kwargs.get("action")
    normalized = normalize_action(action)
    if not normalized:
        return {"_ok": False, "error": "action required for mode=record (BUY, SHORT, WATCH, CLOSE or AVERAGE DOWN)"}
    if normalized in NON_SIGNAL_ACTIONS:
        return {
            "recorded": False,
            "action": normalized,
            "reason": (
                f"{normalized} is not a directional signal, so it is not journaled. "
                "Only BUY and SHORT produce a forward-testable outcome."
            ),
        }
    direction = ACTION_DIRECTIONS.get(normalized)
    if direction is None:
        return {
            "_ok": False,
            "error": (
                f"unknown action {action!r}; expected one of "
                f"{sorted(set(ACTION_DIRECTIONS) | NON_SIGNAL_ACTIONS)}"
            ),
        }

    ticker = kwargs.get("ticker")
    setup_type = kwargs.get("setup_type")
    conviction = kwargs.get("conviction")
    price_at_signal = kwargs.get("price_at_signal")
    missing = [
        name
        for name, value in (
            ("ticker", ticker),
            ("setup_type", setup_type),
            ("conviction", conviction),
            ("price_at_signal", price_at_signal),
        )
        if value is None or value == ""
    ]
    if missing:
        return {"_ok": False, "error": f"mode=record requires {', '.join(missing)}"}

    signal_date = kwargs.get("signal_date") or datetime.now(timezone.utc).date().isoformat()

    # One key per strategy, and never a direction the strategy did not produce.
    setup_type = canonical_setup_type(setup_type, direction)
    note = None
    if kwargs.get("_verify", True):
        try:
            accepted, price_at_signal, note = verify_against_strategy(
                str(ticker), direction, float(price_at_signal)
            )
        except (TypeError, ValueError) as exc:
            return {"_ok": False, "error": f"price_at_signal is not a number: {exc}"}
        if not accepted:
            return {"_ok": False, "error": note, "rejected_by": "strategy_verification"}

    try:
        # Values are coerced, never clamped: record_signal's range checks are
        # the contract, and a caller that does not fit gets an error back.
        journal_id = record_signal(
            conn,
            ticker=str(ticker),
            setup_type=str(setup_type),
            signal_direction=direction,
            conviction=float(conviction),
            price_at_signal=float(price_at_signal),
            signal_date=str(signal_date),
            sector=kwargs.get("sector"),
        )
    except (ValueError, TypeError) as exc:
        return {"_ok": False, "error": str(exc)}

    recorded = {
        "recorded": True,
        "journal_id": journal_id,
        "ticker": str(ticker),
        "setup_type": str(setup_type),
        "action": normalized,
        "signal_direction": direction,
        "signal_date": str(signal_date),
        "price_at_signal": float(price_at_signal),
        "horizons_pending": list(DEFAULT_HORIZONS),
    }
    if note:
        recorded["note"] = note
    return recorded


# How far a journaled signal price may sit from the instrument's actual price
# before the row is refused. Wide enough for the drift between deciding a
# signal and writing it down, narrow enough that a fabricated figure cannot
# pass. The observed bad rows were off by 18%, 28%, 31% and 74%.
_MAX_PRICE_DRIFT_PCT = 8.0


def _actual_price(
    ticker: str, as_of: str | None = None, after: str | None = None
) -> float | None:
    """Close for *ticker* on or before *as_of*, or the last one when unset.

    The date matters. Settlement used to read the LATEST close for every
    horizon, so a signal recorded on 2026-08-21 had its 1-day horizon marked
    against the 2026-08-21 bar -- entry and exit the same price, every return
    ~1e-6, and a hit rate made of noise. Measured on production: 145 outcomes,
    `price_at_horizon` equal to `price_at_signal` to six decimal places.

    Lazily imported so this module stays free of the market-data layer at
    import time -- the HTTP routes import it for read-only journal queries.
    """
    try:
        from src.market_data import fetch_market_data

        end = (
            date.fromisoformat(as_of)
            if as_of
            else datetime.now(timezone.utc).date()
        )
        payload = fetch_market_data(
            codes=[ticker],
            start_date=(end - timedelta(days=10)).isoformat(),
            end_date=end.isoformat(),
            source="auto",
            max_rows=20,
        )
        rows = payload.get(ticker) or []
        if not rows:
            return None
        # The bar ON the horizon date, or the last one before it: a horizon
        # falling on a weekend or a holiday settles at the prior session, never
        # at a later one that has not happened from the signal's point of view.
        def bar_date(row: Any) -> str:
            # `fetch_market_data` returns `trade_date`; the others are here
            # because different loaders in the chain spell it differently.
            # Missing it entirely meant every bar compared as "" and the whole
            # window was filtered away -- 96 horizons skipped, nothing settled.
            for key in ("trade_date", "date", "time", "datetime", "timestamp"):
                value = row.get(key)
                if value:
                    return str(value)[:10]
            return ""

        if as_of:
            cutoff = end.isoformat()
            rows = [r for r in rows if bar_date(r) <= cutoff]
        if after:
            # The horizon bar must be strictly LATER than the signal. Without
            # this, a horizon whose session has not printed yet settles against
            # the entry bar itself: 68 of 96 marks came back at ~0.000%, and
            # PRU's 08-20 and 08-21 signals both settled at the same 121.15.
            # An unprinted horizon is not settleable -- it stays due, inside
            # its grace window, for the next sweep.
            rows = [r for r in rows if bar_date(r) > str(after)[:10]]
        if not rows:
            return None
        return float(rows[-1]["close"])
    except Exception:  # noqa: BLE001 - an unreadable price must not block the write
        logger.warning("could not verify the journal price for %s", ticker, exc_info=True)
        return None


def _price_is_plausible(ticker: str, price: float, cache: dict[str, float | None]) -> tuple[bool, str | None]:
    """Whether *price* is close enough to the instrument's real price to journal.

    This is the guard the grounding gate cannot provide. That gate validates
    the ANSWER, and it does its job -- it rejected a scan three times over
    exactly these figures. But the journal write had already happened, so the
    rejected draft still left BAC at 45.48 (real 63.70), JPM at 293.75 (real
    359.74), GS at 709.61 (real 1031.45) and ORCL at 247.94 (real 142.50)
    permanently in the record. Those rows silently corrupt every future hit
    rate for their setups, which is the number the agent quotes as conviction.

    A price that cannot be read is allowed through: refusing to journal
    because a data source blinked would lose real signals, and an unverified
    row is a smaller harm than a missing one.
    """
    if ticker not in cache:
        cache[ticker] = _actual_price(ticker)
    actual = cache[ticker]
    if actual is None or actual <= 0:
        return True, None
    drift = abs(price - actual) / actual * 100
    if drift <= _MAX_PRICE_DRIFT_PCT:
        return True, None
    return False, (
        f"price_at_signal {price:g} is {drift:.1f}% away from {ticker}'s actual "
        f"price {actual:g} -- refusing to journal a figure this far off, because a "
        f"wrong entry price permanently corrupts this setup's hit rate"
    )


def _record_batch_mode(conn: sqlite3.Connection, kwargs: dict[str, Any]) -> dict[str, Any]:
    """Journal a whole scan's calls in ONE tool call.

    Why this exists: `record` journals one signal, so a 16-name scan needed 16
    serial calls (the tool is a writer, so the loop refuses to batch them),
    all queued after the Calls table was already final. By then the scan has
    spent most of its iteration budget on data gathering and the loop has
    already nudged it to wrap up -- so the writes never happened and the
    journal sat at zero rows through every run. One call at the end survives
    that; sixteen do not.

    Partial success is the normal case and is reported, not raised: a scan
    with one malformed row must still journal the other fifteen.
    """
    signals = kwargs.get("signals")
    if not isinstance(signals, list) or not signals:
        return {"_ok": False, "error": "mode=record_batch requires a non-empty 'signals' array"}

    recorded, skipped, failed = [], [], []
    price_cache: dict[str, float | None] = {}
    for index, entry in enumerate(signals):
        if not isinstance(entry, dict):
            failed.append({"index": index, "error": "each signal must be an object"})
            continue
        ticker, price = entry.get("ticker"), entry.get("price_at_signal")
        if isinstance(ticker, str) and isinstance(price, (int, float)):
            plausible, reason = _price_is_plausible(ticker, float(price), price_cache)
            if not plausible:
                failed.append({"index": index, "ticker": ticker, "error": reason})
                continue
        outcome = _record_mode(conn, entry)
        if not outcome.pop("_ok", True):
            # A row the strategy contradicted is a REJECTION, not a transport
            # failure, and the model must see the difference: one is re-sent
            # as-is, the other has to be re-checked before it is re-sent.
            failed.append({"index": index, "ticker": entry.get("ticker"), **outcome})
        elif outcome.get("recorded"):
            recorded.append({"journal_id": outcome["journal_id"], "ticker": outcome["ticker"]})
        else:
            skipped.append({"ticker": entry.get("ticker"), "action": outcome.get("action")})

    return {
        "recorded_count": len(recorded),
        "recorded": recorded,
        # Non-signal buckets (WATCH/CLOSE/AVERAGE DOWN) -- correct, not errors.
        "skipped_non_signals": skipped,
        "failed": failed,
        "horizons_pending": list(DEFAULT_HORIZONS),
    }


def _mark_due_mode(conn: sqlite3.Connection, kwargs: dict[str, Any]) -> dict[str, Any]:
    """Settle every due, unmarked horizon against the settled daily close.

    `_current_price` reads a LIVE BROKER QUOTE, and this is a headless host
    with no TWS listening on 127.0.0.1:7497 -- so every ticker raised
    IBKRConnectionError, `mark_due_signals` filed it under
    `skipped: "no price available"`, and the journal settled nothing. Measured
    on production: 145 recorded signals, `outcomes` table EMPTY, and every hit
    rate honestly reporting `sample_count: 0`. The `skipped` counts climbed run
    after run (48, 96, 144, 180) and nobody saw it because the failure is
    caught and reported as data rather than raised.

    A daily-bar research journal should settle against the daily close anyway.
    `_actual_price` reads `fetch_market_data` and is already what every journal
    WRITE prices against, so this also makes entry and exit the same source.
    """
    return mark_due_signals(
        conn, price_fn=_actual_price, today=kwargs.get("today") or None
    )

"""Run Vish's strategy (ATR trailing stop) on live candles and report its state.

This tool exists because the agent had no way to *run* the strategy. The zoo
registered it as a factor (browsable metadata, computed only inside backtests)
and `alpha_zoo` can only list and describe. So a scan asked to report the
trailing-stop state had nothing to call, and filled the gap with whatever
MACD/SMA/RSI numbers it had fetched -- narrating a continuous condition as if
it were the trailing-stop signal. That is how a report said BUY on a name the
strategy had flipped short.

Two things this returns that the narration could never produce:

- ``state`` is the position the strategy is *carrying* (long/short/flat), and
  ``signal`` is non-null only on the bar the flip happened. A run's beginning
  and its middle are different facts, and the operator reads them differently.
- ``run_started`` / ``bars_in_state`` say how old the current run is, so a
  three-day-old flip is never presented like a fresh one.

Analysis runs on Heikin-Ashi candles. The smoothing is the strategy, not a
variant of it: averaging the body suppresses the single-bar noise that
whipsaws a raw-candle trailing stop out of a trend that never broke. Raw
candles stay reachable for reconciling against a differently-drawn chart.

``key_value`` defaults to 1.0 to match the charted indicator the operator
reads (the widely-used ``a=1, c=10`` preset). The registered zoo factor was
ported with a 2.0 default, which flips different bars -- on NVDA at
2026-08-20, 1.0 was short since 08-19 while 2.0 was still long. Sensitivity
is a real parameter, not a detail: pass it explicitly when comparing to a
chart drawn with different settings.
"""

from __future__ import annotations

import json
import logging
from datetime import time as _time
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from src.agent.tools import BaseTool
from src.market_data import fetch_market_data
from src.plutus_ext.heikin_ashi import to_heikin_ashi
from src.plutus_ext.ut_bot_core import ut_bot_signal

logger = logging.getLogger(__name__)

# The trailing stop needs its ATR warmed up before the first bar means
# anything, and the operator needs enough history behind that to see how old
# the current run is. 180 calendar days is ~125 sessions: comfortably past a
# 10-bar warmup, still one modest fetch per symbol.
_DEFAULT_LOOKBACK_DAYS = 180

_OHLC = ["open", "high", "low", "close"]

# US equities settle at 16:00 America/New_York. Before that, the current
# session's row is a LIVE quote wearing a daily bar's clothes.
_MARKET_TZ = ZoneInfo("America/New_York")
_SESSION_CLOSE = _time(16, 0)

# Suffixes that name an exchange rather than a share class. Anything else
# after a dot (BRK.B) is part of the ticker, so the US fallback still applies.
_VENUE_SUFFIXES = frozenset(
    {"US", "HK", "SH", "SZ", "BJ", "TO", "V", "NS", "BO", "KS", "KQ", "FX", "L", "DE", "PA", "T"}
)


def _candidate_codes(ticker: str) -> list[str]:
    """Spellings to try for one requested ticker, best first.

    The model writes what a person writes -- NVDA -- while the loader layer
    keys on a suffixed code, NVDA.US. Unsuffixed, "auto" routes the symbol
    down the A-share/futures fallback chain, every provider misses, and the
    tool reported "no candles returned for NVDA" on a name with a perfectly
    good quote. That surfaced in a live answer as "Not retrieved" for the
    state AND the trailing stop, which is an honest report of a failure that
    should never have happened.
    """
    cleaned = str(ticker or "").strip().upper()
    if not cleaned:
        return []
    # A dot is a venue marker only when what follows it IS a venue. BRK.B and
    # BRK-B are both spellings of one class share, and neither names an
    # exchange; a hyphen never does. Treating either as venue-qualified lost
    # every class share in the index to a crypto-pair heuristic.
    suffix = cleaned.rsplit(".", 1)[-1] if "." in cleaned else ""
    if suffix in _VENUE_SUFFIXES:
        return [cleaned]
    # The as-written spelling is always tried first, so a hyphenated pair that
    # resolves on its own never reaches the suffixed variant.
    return [cleaned, f"{cleaned}.US"]


def _preferred_source() -> str:
    """Which loader to try first, from ``VISH_MARKET_DATA_SOURCE``.

    ``"auto"`` routes US equities to Yahoo at the head of the fallback chain,
    which is right from a residential IP and wrong from a datacenter one.
    Measured on the production host (Vultr, AS20473) Yahoo returned HTTP 429
    on five of five requests while stooq returned 200 — so every symbol still
    resolved, but only after paying for a failed Yahoo attempt first. Across
    ~500 names that is the difference between a scan that finishes and one
    that crawls.

    The knob is an env var rather than a hardcoded reorder because the right
    answer is per-host: the same code runs from a laptop where Yahoo is the
    better source. Unset, behaviour is exactly as before.
    """
    import os

    return os.environ.get("VISH_MARKET_DATA_SOURCE", "auto").strip() or "auto"


def _load_candles(ticker: str, start_date: str, end_date: str) -> pd.DataFrame:
    rows = None
    source = _preferred_source()
    for code in _candidate_codes(ticker):
        payload = fetch_market_data(
            codes=[code],
            start_date=start_date,
            end_date=end_date,
            source=source,
            max_rows=250,
        )
        rows = payload.get(code)
        if rows:
            break
    if not rows:
        raise ValueError(
            f"no candles returned for {ticker} "
            f"(tried {', '.join(_candidate_codes(ticker))})"
        )
    frame = pd.DataFrame(rows)
    missing = [column for column in _OHLC if column not in frame.columns]
    if missing:
        raise ValueError(f"{ticker} candles missing columns: {', '.join(missing)}")
    frame.index = pd.to_datetime(frame["trade_date"])
    frame = frame[_OHLC].astype(float)
    # Sort before anything reads a "last" bar. Nothing guaranteed order, and a
    # descending feed produced a confident, self-contradicting answer whose
    # run_started (2026-01-23) was LATER than its as_of (2026-01-01).
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    # Drop non-finite rows. A NaN close makes every comparison in the trailing
    # stop False, so control falls to the short-side branch and the stop
    # silently crosses to the wrong side of the market -- permanently, with no
    # signal emitted and no error. A LEADING NaN is worse: the Heikin-Ashi
    # recursion carries it forward forever, so the ticker returns all-NaN and
    # is reported "flat" with a NaN stop and an EMPTY unresolved map, which
    # also emits bare NaN into the JSON payload.
    finite = frame.replace([float("inf"), float("-inf")], pd.NA).dropna()
    if len(finite) < len(frame):
        logger.warning(
            "%s: dropped %d non-finite bar(s) before scoring", ticker, len(frame) - len(finite)
        )
    if finite.empty:
        raise ValueError(f"{ticker} returned no usable bars (every row had a gap)")
    return finite


def _bar_is_still_forming(bar_date: pd.Timestamp, now: pd.Timestamp | None = None) -> bool:
    """Whether the last row is today's session, still open.

    This is the difference between a signal and a coin flip. A daily
    trailing-stop crossover is decided by the CLOSE, but an intraday feed
    returns the current price in the close column, so the comparison flips
    back and forth as the quote moves across the stop.

    Observed on NVDA on 2026-08-20: the live bar drifted 216.47 -> 217.82
    while the trailing stop sat at 217.71. Runs minutes apart reported "SHORT,
    fresh flip today, stop 223.68" and "LONG since Aug 3, stop 217.71" -- both
    faithfully, both presented as settled. On a real-money surface an
    unconfirmed intraday crossover must never be reported as a decided one.
    """
    now = now or pd.Timestamp.now(tz=_MARKET_TZ)
    if now.tzinfo is None:
        now = now.tz_localize(_MARKET_TZ)
    else:
        now = now.tz_convert(_MARKET_TZ)
    bar_day = pd.Timestamp(bar_date).date()
    if bar_day != now.date():
        return False
    return now.time() < _SESSION_CLOSE


# Sessions of slack before a bar is called stale. One covers an ordinary
# weekend or a single market holiday; beyond that the feed is behind.
_MAX_STALE_SESSIONS = 2


def _staleness(as_of: pd.Timestamp, now: pd.Timestamp | None = None) -> dict[str, Any] | None:
    """Describe how far behind the last bar is, or None when it is current."""
    now = now or pd.Timestamp.now(tz=_MARKET_TZ)
    if now.tzinfo is None:
        now = now.tz_localize(_MARKET_TZ)
    else:
        now = now.tz_convert(_MARKET_TZ)
    # Business days, so a weekend is not mistaken for a stale feed.
    sessions_behind = int(len(pd.bdate_range(as_of.date(), now.date()))) - 1
    if sessions_behind <= _MAX_STALE_SESSIONS:
        return None
    return {
        "sessions_behind": sessions_behind,
        "as_of": str(as_of.date()),
        "warning": (
            f"STALE DATA: the most recent bar is {as_of.date()}, about "
            f"{sessions_behind} sessions behind. This is not today's signal "
            f"and may be the opposite of it -- re-pull before acting."
        ),
    }


def _describe_run(scored: pd.DataFrame, raw: pd.DataFrame | None = None) -> dict[str, Any]:
    """State of the current run, and whether today is the bar that started it."""
    last = scored.iloc[-1]
    position = int(last["position"])
    state = {1: "long", -1: "short", 0: "flat"}[position]

    # Walk back to the flip that opened the run the last bar is sitting in.
    flips = scored[scored["signal"].notna()]
    if flips.empty:
        run_started, entry_close, bars_in_state = None, None, None
    else:
        opened_at = flips.index[-1]
        run_started = str(opened_at.date())
        entry_close = round(float(flips.iloc[-1]["close"]), 4)
        # Inclusive of the flip bar: a same-day flip reads as 1 bar, not 0.
        bars_in_state = int(len(scored.loc[opened_at:]))

    close = float(last["close"])
    stop = float(last["trailing_stop"])
    as_of = scored.index[-1]

    # `position` only leaves 0 on a crossover, and the stop is seeded on the
    # long side, so a name that never once dipped to its stop emits no signal
    # and reports "flat" -- for a run it has in fact been carrying the whole
    # window. Verified: a 140-bar monotone uptrend produces 0 flips and state
    # "flat". Flat is meant to say "no position", and here it says "we never
    # saw it start", which reads as the opposite of a strong trend.
    #
    # The core signal stays faithful to Pine (pos starts at 0); the honest
    # side is recovered here, at the reporting layer, and labelled so nobody
    # mistakes it for a dated entry. `run_started` stays None precisely
    # because there was no crossover to date it to.
    inferred_from_stop = False
    if position == 0 and not pd.isna(stop):
        state = "long" if close > stop else "short"
        inferred_from_stop = True

    # The strategy runs on Heikin-Ashi, so every price in `scored` is a
    # SYNTHETIC (o+h+l+c)/4 average that never traded. Measured against NVDA
    # over 139 bars the HA close ran up to 2.91% away from the real close, and
    # on 32% of bars more than 1% away. Reporting those as "close" and
    # "trailing_stop" hands the operator a level to act on that no exchange
    # will ever print -- the entry on 2026-08-03 read 202.48 against a real
    # close of 206.64 and a next-session open of 211.30, 4.36% of slippage
    # baked in before the trade exists. So the real prices travel alongside,
    # named for what they are, and the caller can act on the real ones.
    real_close = None
    if raw is not None and len(raw):
        try:
            real_close = round(float(raw.loc[as_of, "close"]), 4)
        except (KeyError, TypeError, ValueError):
            real_close = None

    described = {
        "state": state,
        # Non-null ONLY on a flip bar. A continuation is not a signal.
        "signal": last["signal"] if last["signal"] is not None else None,
        "is_fresh_flip": bool(last["signal"] is not None),
        "run_started": run_started,
        "bars_in_state": bars_in_state,
        "entry_close": entry_close,
        "close": round(close, 4),
        "trailing_stop": round(stop, 4),
        "distance_to_stop_pct": round((close - stop) / stop * 100, 3) if stop else None,
        "as_of": str(as_of.date()),
    }
    if inferred_from_stop:
        described["no_crossover_in_window"] = True
        described["state_basis"] = (
            "No crossover occurred in the loaded window, so there is no dated entry. The side "
            "is read from which side of the trailing stop the close sits, i.e. the position the "
            "strategy has been carrying since before this window began — report it as such, "
            "never as a fresh call."
        )
    if real_close is not None:
        described["real_close"] = real_close
        described["price_basis"] = (
            "close/trailing_stop are Heikin-Ashi values (a smoothed average, "
            "not a traded price); real_close is the actual session close"
        )
        if close:
            described["ha_vs_real_close_pct"] = round((close - real_close) / real_close * 100, 3)
    return described


# HALF-window for pivot detection: `find_peaks_valleys` compares each bar
# against `2*window+1` bars, so this is 11 sessions, not 5.
#
# This was 20 on a misreading of that parameter, which demanded a bar be the
# strict extreme of 41 sessions. Over a 125-bar window that found almost
# nothing: measured across 8 large caps it averaged 1.9 pivots per name, only
# 2 of 8 ended up with a level on both sides of spot, and PRU and STT came
# back with no levels at all despite ranging $92-125 and $120-193. A detector
# that finds no swing high in six months of a stock that moved 30% is not
# being selective, it is broken.
#
# 5 is the function's own default and yields ~13 pivots per name with a level
# each side for 8 of 8. Tightening further inflates the count without adding
# information -- a half-window of 3 returns ~24 "levels" per name, which is
# every wiggle, not the places the market actually turned.
_LEVEL_WINDOW = 5

# Clusters kept per side before the nearest-to-spot pick. Enough that a name
# trending hard still has candidates on the quiet side of the move.
_LEVEL_COUNT = 6


def _nearby_levels(raw: pd.DataFrame, real_close: float | None) -> dict[str, Any] | None:
    """Nearest pivot below and above the last real close.

    The strategy itself is blind to these -- it reads the close and an ATR
    built from high/low/close, and nothing else. Measured across the S&P 500
    on 2026-08-20 that blindness is visible in the output: the median fresh
    SHORT sat at 74 on its own 52-week range and half were in the top
    quartile, so the signal fires on trailing stops rolling over in names
    still near their highs, not on breakdowns through support. These levels
    travel alongside the call as CONTEXT for reading it. They never enter the
    calculation and must never be presented as part of the signal.

    Computed on RAW prices. The Heikin-Ashi series is a smoothed average that
    never traded, so a level derived from it is not a level any order can
    reference.

    Resistance comes from the HIGHS and support from the LOWS, not from closes
    on both sides. A level is where price was rejected, and the rejection is
    the wick: the high is the point sellers actually defended, the close is
    only where the session happened to finish. Reading both off the close
    understates every extreme and pulls levels toward spot -- measured on
    2026-08-20, NVDA's close-derived "support" sat 0.11% under the close,
    which is not a level, it is the close. Against the lows the real one was
    3.6% away.
    """
    if real_close is None or raw is None or len(raw) < _LEVEL_WINDOW * 2 + 1:
        return None
    try:
        from src.tools.pattern_tool import support_resistance

        # `support_resistance` splits one series into valley/peak clusters, so
        # it is run twice: once over the lows for the floors, once over the
        # highs for the ceilings.
        lows = support_resistance(raw["low"], window=_LEVEL_WINDOW, num_levels=_LEVEL_COUNT)
        highs = support_resistance(raw["high"], window=_LEVEL_WINDOW, num_levels=_LEVEL_COUNT)
    except Exception as exc:  # a missing level set is context, never a failure
        logger.warning("support/resistance unavailable: %s", exc)
        return None

    # Side is decided against spot, never by which list a number arrived in: a
    # pivot that formed as a valley but now sits ABOVE price is overhead
    # supply, not a floor. Clusters are also ranked by pivot count rather than
    # price, so the nearest level has to be selected here.
    below = [p for p in lows.get("support", []) + lows.get("resistance", []) if p < real_close]
    above = [p for p in highs.get("support", []) + highs.get("resistance", []) if p > real_close]
    out: dict[str, Any] = {}
    if below:
        support = max(below)
        # Rounding happens AFTER the side test, so a level a hair below spot
        # can round onto it: APA came back "support 44.39" against a close of
        # 44.39, 0.00% away. A level indistinguishable from the close is not
        # a level, and at coarser precision the same rounding would put
        # support ABOVE spot -- a floor printed where a ceiling is.
        rounded = round(support, 4)
        if rounded < real_close:
            out["support"] = rounded
            out["to_support_pct"] = round((real_close - support) / real_close * 100, 2)
    if above:
        resistance = min(above)
        rounded = round(resistance, 4)
        if rounded > real_close:
            out["resistance"] = rounded
            out["to_resistance_pct"] = round((resistance - real_close) / real_close * 100, 2)
    # The basis note is identical for every ticker, so it is stated ONCE at
    # the top of the tool result rather than per row. Repeated per ticker it
    # cost ~120 characters each against a 10,000-character result cap -- three
    # names' worth of payload spent restating the same sentence.
    return out or None


def _headline(ticker: str, settled: dict[str, Any], forming: bool) -> str:
    """One unambiguous sentence, meant to be quoted rather than re-derived.

    Handing the model fields and expecting it to synthesize the state is a
    coin flip once the fields look contradictory. JPM came back long -- a
    53-bar run from an entry of 308.50 -- with a settled close of 359.74 just
    under a 360.64 stop, and the model reported SHORT: price is below the
    stop, so it reasoned its way to the wrong side instead of reading
    `state`. Price sitting the wrong side of the stop mid-run is normal and
    is not a flip; only a CLOSE across it is, and only on a completed
    session. The sentence says that outright so nothing has to be inferred.
    """
    state = settled["state"].upper()
    started = settled.get("run_started") or "an unknown date"
    bars = settled.get("bars_in_state")
    close = settled.get("close")
    stop = settled.get("trailing_stop")

    parts = [f"{ticker}: {state} since {started}"]
    if bars:
        parts[0] += f" ({bars} bars)"
    parts[0] += (
        " — FRESH FLIP on that bar" if settled.get("is_fresh_flip") else " — continuation, not a new signal"
    )
    if close is not None and stop is not None:
        side = "above" if close > stop else "below"
        parts.append(f"settled close {close} is {side} the trailing stop {stop}")
        if (state == "LONG" and side == "below") or (state == "SHORT" and side == "above"):
            parts.append(
                "price sitting the wrong side of the stop mid-run is NOT a flip — "
                "only a completed close across it is, and that has not happened"
            )
    if forming:
        parts.append(
            "today's session is still open, so this settled state is the call; "
            "anything the live price implies is unconfirmed"
        )
    return "; ".join(parts) + "."


def evaluate(
    ticker: str,
    *,
    start_date: str,
    end_date: str,
    key_value: float = 1.0,
    atr_period: int = 10,
    candles: str = "heikin_ashi",
) -> dict[str, Any]:
    """Vish's strategy for one ticker, on Heikin-Ashi candles by default.

    Heikin-Ashi is the analysis surface: the operator reads the strategy off a
    Heikin-Ashi chart, and the smoothing is the point of it -- averaging the
    body suppresses the single-bar noise that whipsaws a raw-candle trailing
    stop in and out of a trend that never actually broke. Raw candles remain
    reachable (``candles="raw"``) for comparing against a differently-drawn
    chart, but they are not what the scan reports.
    """
    if candles not in ("heikin_ashi", "raw"):
        raise ValueError(f"candles must be 'heikin_ashi' or 'raw', got {candles!r}")
    raw_frame = _load_candles(ticker, start_date, end_date)
    frame = raw_frame
    if candles == "heikin_ashi":
        # to_heikin_ashi emits ha_*-prefixed columns; the trailing stop reads
        # plain high/low/close, so they are renamed into that shape.
        frame = to_heikin_ashi(frame).rename(
            columns={"ha_open": "open", "ha_high": "high", "ha_low": "low", "ha_close": "close"}
        )[_OHLC]
    forming = _bar_is_still_forming(frame.index[-1])

    # The answer is the SETTLED signal: the last completed session. A daily
    # crossover is decided by the close, and today's close does not exist yet.
    settled_frame = frame.iloc[:-1] if forming else frame
    settled = _describe_run(
        ut_bot_signal(settled_frame, key_value=key_value, atr_period=atr_period), raw_frame
    )

    result = {
        "ticker": ticker,
        "candles": candles,
        **settled,
        "bar_still_forming": forming,
        "params": {"key_value": key_value, "atr_period": atr_period},
    }
    levels = _nearby_levels(raw_frame, settled.get("real_close"))
    if levels:
        result["levels"] = levels
    # Freshness. The forming check only ever fired for TODAY's open session, so
    # every other kind of staleness -- a provider outage, a lagging feed, a
    # symbol that stopped printing -- was reported as a settled call. With the
    # feed frozen five sessions back the tool said "LONG since 2026-08-03,
    # continuation" while the live answer was SHORT since 2026-08-20: the
    # opposite direction, with nothing in the output saying the data was old.
    staleness = _staleness(pd.Timestamp(settled["as_of"]))
    if staleness:
        result["stale"] = staleness
    result["headline"] = _headline(ticker, settled, forming)
    if staleness:
        result["headline"] = f"{staleness['warning']} {result['headline']}"
    if not forming:
        return result

    # Today's quote is still information -- it just is not a decision yet. It
    # is reported alongside, explicitly labelled, and never as the state.
    live = _describe_run(
        ut_bot_signal(frame, key_value=key_value, atr_period=atr_period), raw_frame
    )
    result["intraday"] = {
        "state_if_session_closed_now": live["state"],
        "would_flip": live["state"] != settled["state"],
        "last_price": live["close"],
        "trailing_stop": live["trailing_stop"],
        "note": (
            "Today's session is still open, so this is an UNCONFIRMED crossover, "
            "not a signal. It can reverse before the close. Act on the settled "
            "state above; quote this only as 'currently trading through its stop'."
        ),
    }
    return result


class VishSignalTool(BaseTool):
    name = "vish_signal"
    description = (
        "Run Vish's strategy -- the ATR trailing-stop trend signal -- on live "
        "daily HEIKIN-ASHI candles for one or more tickers. Heikin-Ashi is the "
        "analysis surface for this strategy; raw candles are available only for "
        "chart comparison and are not what a scan reports. "
        "Returns the position the strategy is currently carrying "
        "(long/short/flat), whether the latest bar is a fresh flip or a "
        "continuation, when the current run started and how many bars it has "
        "run, the trailing-stop level, and the distance from it. The state is "
        "always the SETTLED one, from the last COMPLETED session: a daily "
        "crossover is decided by the close, and while a session is open the "
        "live quote crosses back and forth over the stop. When today's bar is "
        "still forming, an `intraday` block reports what the live price would "
        "imply -- report that as an unconfirmed crossover, NEVER as a signal. "
        "Each result carries a `headline` sentence: QUOTE IT rather than "
        "re-deriving the state from the individual fields. This is the "
        "ONLY source of the strategy's state: never infer it from moving "
        "averages, MACD, RSI, or Bollinger bands -- those are different "
        "signals and will disagree. Informational only; recommends nothing."
    )
    parameters = {
        "type": "object",
        "properties": {
            "tickers": {
                "type": "array",
                "items": {"type": "string"},
                "description": 'Symbols such as ["NVDA.US", "AAPL.US"].',
            },
            "end_date": {
                "type": "string",
                "description": "YYYY-MM-DD, the last session to evaluate. Defaults to today.",
            },
            "key_value": {
                "type": "number",
                "description": (
                    "ATR multiplier / sensitivity. Default 1.0, matching the "
                    "charted preset (a=1, c=10). Higher values flip less often."
                ),
            },
            "atr_period": {
                "type": "integer",
                "description": "ATR lookback in bars. Default 10.",
            },
            "candles": {
                "type": "string",
                "enum": ["heikin_ashi", "raw"],
                "description": (
                    "Candle type the strategy runs on. Default and correct "
                    "answer is heikin_ashi; pass raw only to reconcile against "
                    "a chart drawn on raw candles."
                ),
            },
        },
        "required": ["tickers"],
    }
    is_readonly = True

    def execute(
        self,
        tickers: list[str],
        end_date: str | None = None,
        key_value: float = 1.0,
        atr_period: int = 10,
        candles: str = "heikin_ashi",
        **_kwargs: Any,
    ) -> str:
        # **_kwargs absorbs framework-supplied arguments (run_dir, etc.).
        end = pd.Timestamp(end_date) if end_date else pd.Timestamp.today().normalize()
        start = end - pd.Timedelta(f"{_DEFAULT_LOOKBACK_DAYS}D")
        end_str, start_str = str(end.date()), str(start.date())

        # A bare string here used to be iterated character by character, so
        # "NVDA.US" became seven lookups for N, V, D, A, ".", U, S -- every one
        # failing, and the failure reading like a data outage.
        if isinstance(tickers, str):
            tickers = [tickers]

        results: list[dict[str, Any]] = []
        unresolved: dict[str, str] = {}
        for ticker in tickers:
            try:
                results.append(
                    evaluate(
                        ticker,
                        start_date=start_str,
                        end_date=end_str,
                        key_value=key_value,
                        atr_period=atr_period,
                        candles=candles,
                    )
                )
            except Exception as exc:  # a dead symbol is a fact to report, not a crash
                logger.warning("vish_signal failed for %s: %s", ticker, exc)
                unresolved[ticker] = str(exc)

        return json.dumps(
            # `ensure_ascii=False` so the text stays readable. Escaped, the
            # `headline` the model is told to quote WORD FOR WORD arrives as
            # "(2 bars) \u2014 continuation", and a sentence it cannot copy is
            # one it paraphrases: a live answer turned that 2-bar continuation
            # into a "fresh flip" and labelled the traded close as the
            # Heikin-Ashi one. Every non-ASCII name and unit in a tool result
            # has the same problem.
            {
                "signals": results,
                "unresolved": unresolved,
                "window": {"start": start_str, "end": end_str},
                "params": {"key_value": key_value, "atr_period": atr_period, "candles": candles},
                "levels_basis": (
                    f"`levels` are the nearest pivot below and above the real close, from "
                    f"{2 * _LEVEL_WINDOW + 1}-bar swing peak/valley clusters on REAL closes over the loaded "
                    "window. They are CONTEXT for reading a call, never part of it: this "
                    "strategy reads only the close and an ATR, and has no notion of support, "
                    "resistance, 52-week highs, volume, or candle patterns. A missing "
                    "`support` or `resistance` means no pivot formed on that side of spot "
                    "in the window -- for `resistance`, that the name is at the top of its "
                    "own range with nothing overhead."
                ),
            },
            indent=2,
            ensure_ascii=False,
        )

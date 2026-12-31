"""Scan a whole universe with Vish's strategy in ONE tool call.

Why this exists
---------------
``vish_signal`` scores the tickers you hand it. Asked to cover the S&P 500 the
model therefore had to drive the loop itself, and it could not:

* A tool result is capped, so one call returns a bounded slice of the index.
* Every returned row costs transcript, so each further call is more expensive
  than the last.
* Measured live on 2026-08-21 against the production agent: 53 of ~500 names
  covered, then the run ended and said so in its own Data gaps section. A
  second attempt reached 81 names and hit the 50-iteration ceiling with no
  final answer at all -- a failed run is worse than a short one.

The loop was never the model's to run. Scoring 500 tickers is deterministic
arithmetic: no judgement, no language, nothing an LLM contributes to. So it
happens here, in one call, and the model receives a finished result to write
up. The same work took ~400 seconds and zero tokens as a plain Python script,
against ~2.2M input tokens for the agent-driven version that still failed.

What the caller gets back
-------------------------
Only what a report needs: every FRESH flip with its levels, plus per-sector
coverage counts so the reader can see what was actually looked at. The 440-odd
continuations are counted, not listed -- they are the absence of news, and
printing them is what made the payload unaffordable in the first place.

Caching
-------
A scan is pure with respect to (universe, end_date, params), so the result is
cached on disk under that key. The scheduled open and close runs, and any
follow-up question in the same session, reuse one computation instead of
re-fetching several hundred symbols each time.
"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pandas as pd

from src.agent.tools import BaseTool
from src.config.paths import get_runtime_root
from src.plutus_ext.vish_signal import evaluate

logger = logging.getLogger(__name__)

_DEFAULT_LOOKBACK_DAYS = 180

# Concurrency for the fetch fan-out. Deliberately modest: the providers behind
# `fetch_market_data` throttle by IP, and the production host already draws
# HTTP 429 from Yahoo on every request (datacenter ASN), so it resolves through
# the slower fallback chain. Too many workers turns a throttle into a ban and
# loses the whole scan rather than a few names.
# ponytail: fixed worker count; make it adaptive only if a provider's limit
# actually starts binding.
_MAX_WORKERS = 6

# Per-ticker retries. A single miss is usually a transient throttle, not a dead
# symbol, and a name dropped here is a hole in the coverage count.
_ATTEMPTS = 3

_CACHE_TTL_SECONDS = 12 * 3600


def _cache_path(universe: str, end_date: str, key_value: float, atr_period: int) -> Path:
    """Cache key for one scan.

    The bucket matters. The open job runs 09:30 ET and the close job 16:30 ET —
    seven hours apart on ONE UTC date — so a key of (universe, end_date,
    params) inside a 12-hour TTL served the close run the pre-open run's bytes.
    Measured: `elapsed_seconds` was identical (398.6) in every run from 13:15
    to 21:12 UTC, one computation served nine times, and its `as_of_dates` said
    all 503 symbols last traded 2026-08-20.

    `float(key_value)` because the model passes an integer `1` where the
    default is `1.0`: prod carried both `_k1_` and `_k1.0_` files for identical
    parameters, so half the runs never saw the other half's cache.
    """
    bucket = int(time.time() // _CACHE_TTL_SECONDS)
    stem = (
        f"vish_scan_{universe}_{end_date}_b{bucket}"
        f"_k{float(key_value)}_a{atr_period}.json"
    )
    return get_runtime_root() / "cache" / stem


def _load_cache(path: Path) -> dict[str, Any] | None:
    try:
        blob = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if time.time() - float(blob.get("cached_at", 0)) > _CACHE_TTL_SECONDS:
        return None
    return blob.get("payload")


def _write_cache(path: Path, payload: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"cached_at": time.time(), "payload": payload}))
    except OSError as exc:  # a cache miss is slow, not wrong
        logger.warning("vish_scan cache write failed: %s", exc)


def _num(value: Any, places: int = 2, suffix: str = "") -> str:
    """Format a figure for the rendered table, or an explicit dash."""
    if value is None:
        return "—"
    try:
        return f"{float(value):,.{places}f}{suffix}"
    except (TypeError, ValueError):
        return "—"


def _signed(value: Any) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    return f"{number:+.2f}%"


def _render_markdown(
    flips: list[dict[str, Any]],
    per_sector: dict[str, dict[str, int]],
    states: dict[str, int],
    constituents: int,
    scored: int,
    failed_count: int,
    end_str: str,
    failed: dict[str, str],
    as_of_dates: dict[str, int] | None = None,
) -> str:
    """Render the whole report, so no figure is ever retyped downstream."""
    longs = sum(1 for f in flips if f["state"] == "long")
    lines = [
        "## Calls",
        "",
        # The date the BARS carry, not the date that was asked for. `end_str`
        # is the request; when the data is older the header silently claimed a
        # session it did not contain -- the 16:30 report read "settled close
        # 2026-08-21" over 2026-08-20 closes, which is what made the stale
        # cache above invisible.
        f"S&P 500 · Vish's strategy on Heikin-Ashi daily candles · settled close "
        f"**{max(as_of_dates) if as_of_dates else end_str}**",
        "",
        f"**{scored} of {constituents} constituents scored** "
        f"({states.get('long', 0)} long / {states.get('short', 0)} short in the book) · "
        f"**{len(flips)} fresh flip{'' if len(flips) == 1 else 's'}** "
        f"({longs} long / {len(flips) - longs} short) · "
        f"{scored - len(flips)} continuations",
        "",
    ]

    by_sector: dict[str, list[dict[str, Any]]] = {}
    for flip in flips:
        by_sector.setdefault(flip["sector"], []).append(flip)

    for sector in sorted(by_sector, key=lambda s: (-len(by_sector[s]), s)):
        rows = by_sector[sector]
        sector_longs = sum(1 for r in rows if r["state"] == "long")
        lines += [
            f"### {sector}",
            "",
            f"{len(rows)} fired · {sector_longs} long · {len(rows) - sector_longs} short · "
            f"{per_sector[sector]['scanned']} scanned",
            "",
            "| Symbol | Action | Since | Bars | Close | HA stop | To stop | Support | Resistance |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|",
        ]
        for r in rows:
            lines.append(
                f"| {r['ticker']} | {r['action']} | {r['run_started'] or '—'} "
                f"| {r['bars_in_state'] or '—'} | {_num(r['close'])} "
                f"| {_num(r['trailing_stop_ha'], 4)} | {_signed(r['distance_to_stop_pct'])} "
                f"| {_num(r['support'])} | {_num(r['resistance'])} |"
            )
        lines.append("")

    # The sector histogram, rendered here for the same reason the tables are.
    # Asked to draw it, the model hand-counted from the tables it had just been
    # given and got Financials wrong -- 2 fresh longs charted against the 3 its
    # own rows list (AJG, BRO, COIN), so the chart totalled 8 longs under a
    # report headlined 9. A ```chart``` fence is JSON the grounding gate
    # deliberately exempts (a 60-point close series is 60 things that look like
    # price claims), so nothing downstream catches it. These counts already
    # exist three lines up; they are not the model's to re-derive.
    if by_sector:
        ordered = sorted(by_sector, key=lambda s: (-len(by_sector[s]), s))
        spec = {
            "type": "bar",
            "title": f"Fresh flips by sector (S&P 500, {end_str} close)",
            "x": ordered,
            "y_label": "Count",
            "series": [
                {
                    "name": "Fresh long flips",
                    "data": [sum(1 for r in by_sector[s] if r["state"] == "long") for s in ordered],
                },
                {
                    "name": "Fresh short flips",
                    "data": [sum(1 for r in by_sector[s] if r["state"] != "long") for s in ordered],
                },
            ],
        }
        lines += ["```chart", json.dumps(spec, ensure_ascii=False), "```", ""]

    # Sectors that scored names but fired nothing are a finding, not an
    # omission: an absent sector and an empty one read identically otherwise.
    quiet = sorted(s for s in per_sector if s not in by_sector)
    if quiet:
        lines += ["### Sectors with no fresh flips", ""]
        lines += [f"- {s} — {per_sector[s]['scanned']} scanned, none fired" for s in quiet]
        lines.append("")

    lines += [
        "## Data gaps",
        "",
        f"- Scored **{scored} of {constituents}** S&P 500 constituents"
        + (f"; {failed_count} could not be priced." if failed_count else " — none failed."),
    ]
    if failed:
        named = ", ".join(sorted(failed)[:12])
        lines.append(f"- Unpriced: {named}{' …' if len(failed) > 12 else ''}")
    lines += [
        "",
        "**Close** is the real traded session close. **HA stop** is measured on the "
        "Heikin-Ashi series — a smoothed average, not a level any exchange prints, so it is "
        "not a price to rest an order at. **Support/resistance** are the nearest swing pivots "
        "on real highs and lows; the strategy reads the close and an ATR only and never saw "
        "them. Research and analysis only.",
    ]
    return "\n".join(lines)


def _universe(name: str) -> tuple[list[str], dict[str, str]]:
    """Constituents and their GICS sectors for a named universe."""
    if name != "sp500":
        raise ValueError(f"unknown universe {name!r}; only 'sp500' is wired up")
    from src.plutus_ext.sector import _get_sp500_sectors
    from src.tools.alpha_bench_tool import _fetch_sp500_constituents

    codes = _fetch_sp500_constituents()
    if not codes:
        raise ValueError("constituent list unavailable — refusing to scan a partial index")
    return codes, _get_sp500_sectors()


def _score_one(ticker: str, start: str, end: str, key_value: float, atr_period: int):
    for attempt in range(_ATTEMPTS):
        try:
            return ticker, evaluate(
                ticker,
                start_date=start,
                end_date=end,
                key_value=key_value,
                atr_period=atr_period,
                candles="heikin_ashi",
            ), None
        except Exception as exc:  # noqa: BLE001 — a dead symbol is data, not a crash
            if attempt == _ATTEMPTS - 1:
                return ticker, None, f"{type(exc).__name__}: {exc}"
            time.sleep(1.5 * (attempt + 1))
    return ticker, None, "unreachable"


def scan(
    universe: str = "sp500",
    *,
    end_date: str | None = None,
    key_value: float = 1.0,
    atr_period: int = 10,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Score every constituent and return the fresh flips plus coverage."""
    # The market's date, not the server's. This host runs UTC, so between
    # 00:00 and 04:00 UTC a default scan keyed on TOMORROW relative to the
    # exchange and headlined a session that had never traded.
    end = (
        pd.Timestamp(end_date)
        if end_date
        else pd.Timestamp.now(tz="America/New_York").normalize().tz_localize(None)
    )
    end_str = str(end.date())
    start_str = str((end - pd.Timedelta(f"{_DEFAULT_LOOKBACK_DAYS}D")).date())

    path = _cache_path(universe, end_str, key_value, atr_period)
    if use_cache:
        cached = _load_cache(path)
        if cached is not None:
            cached["from_cache"] = True
            return cached

    codes, sectors = _universe(universe)
    started = time.time()
    scored: dict[str, dict[str, Any]] = {}
    failed: dict[str, str] = {}

    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        futures = [
            pool.submit(_score_one, code, start_str, end_str, key_value, atr_period)
            for code in codes
        ]
        for future in as_completed(futures):
            ticker, result, error = future.result()
            if result is None:
                failed[ticker] = error or "unknown"
            else:
                result["sector"] = sectors.get(ticker.upper(), "Unknown")
                scored[ticker] = result

    flips = []
    per_sector: dict[str, dict[str, int]] = {}
    states = {"long": 0, "short": 0, "flat": 0}
    as_of_dates: dict[str, int] = {}

    for ticker, row in scored.items():
        sector = row.get("sector", "Unknown")
        bucket = per_sector.setdefault(
            sector, {"scanned": 0, "fresh": 0, "fresh_long": 0, "fresh_short": 0}
        )
        bucket["scanned"] += 1
        states[row["state"]] = states.get(row["state"], 0) + 1
        as_of_dates[row["as_of"]] = as_of_dates.get(row["as_of"], 0) + 1
        if not row.get("is_fresh_flip"):
            continue
        bucket["fresh"] += 1
        bucket["fresh_long" if row["state"] == "long" else "fresh_short"] += 1
        levels = row.get("levels") or {}
        flips.append(
            {
                "ticker": ticker,
                "sector": sector,
                "action": "BUY" if row["state"] == "long" else "SHORT",
                "state": row["state"],
                "run_started": row.get("run_started"),
                "bars_in_state": row.get("bars_in_state"),
                # The traded close, never the Heikin-Ashi one. The HA series is
                # a smoothed average that never printed on any exchange.
                "close": row.get("real_close"),
                "trailing_stop_ha": row.get("trailing_stop"),
                "distance_to_stop_pct": row.get("distance_to_stop_pct"),
                "support": levels.get("support"),
                "resistance": levels.get("resistance"),
                "as_of": row.get("as_of"),
                "stale": bool(row.get("stale")),
            }
        )

    flips.sort(key=lambda f: (-per_sector[f["sector"]]["fresh"], f["sector"], f["ticker"]))

    payload = {
        # The finished report, rendered here rather than by the model.
        #
        # This is the single most important field in the payload. Handed the
        # structured rows and asked to write them up, the model reproduced
        # `close` correctly and INVENTED every derived column: on 2026-08-21
        # it reported JPM's stop as 366.19 against a true 361.43, GS as
        # 1048.24 against 1040.84, and support/resistance pairs that appear
        # nowhere in the evidence -- 6,719 characters of plausible,
        # internally consistent, fabricated numbers, which the grounding gate
        # passed as valid because the table headers it used are not price
        # fields it knows how to check. Real money is traded off this.
        #
        # So the numbers are never retyped. `markdown` is the deliverable and
        # the instruction is to quote it verbatim -- the same reasoning as
        # `headline` in vish_signal, which exists because handing a model
        # fields and asking it to synthesize is a coin flip.
        "markdown": _render_markdown(
            flips, per_sector, states, len(codes), len(scored), len(failed),
            end_str, failed, as_of_dates,
        ),
        "rendering_contract": (
            "`markdown` is the report. Emit it VERBATIM -- do not retype, reformat, round, "
            "recompute or re-order any number in it, and do not rebuild these tables from the "
            "`fresh_flips` objects. Those objects are provided for follow-up questions about a "
            "single name, not as material to re-render. You may add prose ABOVE or BELOW the "
            "block; every figure inside it must survive byte-for-byte."
        ),
        "universe": universe,
        "window": {"start": start_str, "end": end_str},
        "params": {"key_value": key_value, "atr_period": atr_period, "candles": "heikin_ashi"},
        "coverage": {
            "constituents": len(codes),
            "scored": len(scored),
            "failed": len(failed),
            # Named explicitly so a report can never round a sample up to the
            # index: this IS the Data gaps number.
            "pct_covered": round(len(scored) / len(codes) * 100, 1) if codes else 0.0,
        },
        "as_of_dates": as_of_dates,
        "book": states,
        "fresh_flip_count": len(flips),
        # The split, as scalars. The report's own headline says "48 fresh flips
        # (9 long / 39 short)"; repeated in prose, 39 was rejected as a price
        # claim because no tool had ever RETURNED it -- `per_sector` carries the
        # per-sector split and `book` the whole-index long/short, but nothing
        # held this total. A true number the tools do not surface is a redraft
        # every run, and three redrafts are the safe fallback.
        "fresh_long_count": sum(1 for f in flips if f["state"] == "long"),
        "fresh_short_count": sum(1 for f in flips if f["state"] != "long"),
        "fresh_flips": flips,
        "per_sector": per_sector,
        "unresolved": dict(list(failed.items())[:25]),
        "elapsed_seconds": round(time.time() - started, 1),
        "price_basis": (
            "`close` is the real traded session close. `trailing_stop_ha` is measured on the "
            "Heikin-Ashi series — a smoothed average, not a level any exchange prints, so it is "
            "not a price to rest an order at. `support`/`resistance` are nearest pivots on real "
            "closes and are CONTEXT: the strategy reads the close and an ATR only, and never saw "
            "them. Continuations are counted in `per_sector`, not listed — only fresh flips are."
        ),
        "from_cache": False,
    }
    # Without this the cache above could never hit -- `_write_cache` was
    # defined and never called, so the docstring's promise that "the scheduled
    # open and close runs, and any follow-up question in the same session,
    # reuse one computation" was never kept. Measured on run
    # 20260821_114445_35_a77484: two `vish_scan` calls in one run, each a full
    # 503-symbol fetch, 18 minutes of wall clock, and stops that disagreed in
    # the 4th decimal because the provider's bars moved between them -- so the
    # answer carried the report TWICE, in two versions.
    if use_cache:
        _write_cache(path, payload)
    return payload


class VishScanTool(BaseTool):
    name = "vish_scan"
    description = (
        "Run Vish's strategy across an ENTIRE universe (S&P 500) in ONE call and "
        "return the FINISHED REPORT. Use this — not repeated `vish_signal` calls — "
        "whenever the request is a scan, a screen, or anything covering a whole "
        "index: it scores all ~500 constituents deterministically, so coverage is "
        "complete. "
        "**The `markdown` field IS your answer: emit it VERBATIM.** Do not retype, "
        "reformat, round, recompute or re-order any number in it, and do not "
        "rebuild the tables from the `fresh_flips` objects — those exist for "
        "follow-up questions about a single name. Asked to write these tables up "
        "itself, a model reproduced every close correctly and invented every "
        "derived column (a stop of 366.19 where the tool returned 361.43), which "
        "is real money traded on a fabricated level. Prose may go above or below "
        "the block; the block itself must survive byte-for-byte. Results are "
        "cached per (universe, date), so a follow-up is instant. Informational "
        "only; recommends nothing."
    )
    parameters = {
        "type": "object",
        "properties": {
            "universe": {
                "type": "string",
                "enum": ["sp500"],
                "description": "Universe to scan. Default and only value: sp500.",
            },
            "end_date": {
                "type": "string",
                "description": "YYYY-MM-DD, last session to evaluate. Defaults to today.",
            },
            "key_value": {
                "type": "number",
                "description": "ATR multiplier. Default 1.0, matching the charted preset.",
            },
            "atr_period": {"type": "integer", "description": "ATR lookback in bars. Default 10."},
        },
        "required": [],
    }
    is_readonly = True

    def execute(
        self,
        universe: str = "sp500",
        end_date: str | None = None,
        key_value: float = 1.0,
        atr_period: int = 10,
        **_kwargs: Any,
    ) -> str:
        try:
            payload = scan(
                universe,
                end_date=end_date,
                key_value=key_value,
                atr_period=atr_period,
            )
        except Exception as exc:  # noqa: BLE001 — report the failure as data
            return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        # Readable, not \uXXXX-escaped: the report and every sector name in
        # it are text the model has to reproduce exactly.
        return json.dumps(payload, indent=1, ensure_ascii=False)

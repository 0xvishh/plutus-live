"""GICS sector tagging + exposure/gap tool -- informational only, never directive.

Sector data: fetched from the same Wikipedia S&P 500 constituent table
``agent/src/tools/alpha_bench_tool.py::_fetch_sp500_constituents`` already
scrapes for backtesting (it also carries a ``GICS Sector`` column), cached to
``~/.vibe-trading/cache/sp500_gics_sectors.json`` for a week so this
(``is_readonly``) tool doesn't hit Wikipedia on every call.

ponytail: tickers outside the S&P 500 still fall back to the small static
dict below (also the emergency fallback if the fetch has never succeeded and
no cache exists yet). Widen the static dict, or add another index's
constituent table, if non-S&P-500 coverage becomes a real gap.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

from src.agent.tools import BaseTool
from src.config.paths import get_runtime_root

logger = logging.getLogger(__name__)

# S&P 500 membership changes infrequently (index-committee driven, roughly
# quarterly) -- a week-old cache is effectively current and keeps this
# read-only tool from re-scraping Wikipedia on every call.
_SP500_GICS_CACHE_TTL_SECONDS = 7 * 24 * 3600

_GICS_SECTORS: dict[str, str] = {
    "AAPL": "Information Technology",
    "MSFT": "Information Technology",
    "NVDA": "Information Technology",
    "GOOGL": "Communication Services",
    "META": "Communication Services",
    "AMZN": "Consumer Discretionary",
    "TSLA": "Consumer Discretionary",
    "JPM": "Financials",
    "BAC": "Financials",
    "XOM": "Energy",
    "CVX": "Energy",
    "JNJ": "Health Care",
    "UNH": "Health Care",
    "PG": "Consumer Staples",
    "KO": "Consumer Staples",
    "CAT": "Industrials",
    "BA": "Industrials",
    "LIN": "Materials",
    "NEE": "Utilities",
    "AMT": "Real Estate",
}


def _sp500_gics_cache_path() -> Path:
    return get_runtime_root() / "cache" / "sp500_gics_sectors.json"


def _fetch_sp500_gics_sectors() -> dict[str, str]:
    """Pull current S&P 500 {ticker: GICS sector} from Wikipedia.

    Mirrors ``alpha_bench_tool._fetch_sp500_constituents``'s fetch pattern
    (same User-Agent, same ``pd.read_html`` over the raw response, same
    ``.replace(".", "-")`` ticker normalisation so tickers match yfinance/
    loader conventions). Returns {} on any failure -- never raises.
    """
    url = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
    try:
        import io

        import pandas as pd
        import requests

        resp = requests.get(
            url,
            headers={
                "User-Agent": (
                    "Vibe-Trading/0.1 (research bench; "
                    "https://github.com/HKUDS/Vibe-Trading)"
                )
            },
            timeout=20,
        )
        resp.raise_for_status()
        tables = pd.read_html(io.StringIO(resp.text))
        for tbl in tables:
            if "Symbol" in tbl.columns and "GICS Sector" in tbl.columns:
                symbols = tbl["Symbol"].astype(str).str.strip()
                sectors = tbl["GICS Sector"].astype(str).str.strip()
                out = {
                    sym.replace(".", "-"): sec
                    for sym, sec in zip(symbols, sectors)
                    if sym and sym != "nan"
                }
                logger.info("sp500 GICS: %d tickers from Wikipedia", len(out))
                return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("sp500 GICS Wikipedia fetch failed: %s", exc)
    return {}


def _load_cached_sp500_sectors() -> dict[str, str] | None:
    """Return the cached mapping if the cache file exists and is fresh."""
    path = _sp500_gics_cache_path()
    try:
        if not path.exists():
            return None
        blob = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - blob.get("fetched_at", 0) > _SP500_GICS_CACHE_TTL_SECONDS:
            return None
        sectors = blob.get("sectors")
        return sectors if isinstance(sectors, dict) else None
    except Exception:  # noqa: BLE001 -- corrupt/unreadable cache is not fatal
        return None


def _write_sp500_sectors_cache(sectors: dict[str, str]) -> None:
    path = _sp500_gics_cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"fetched_at": time.time(), "sectors": sectors}, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception as exc:  # noqa: BLE001 -- caching is best-effort
        logger.warning("sp500 GICS cache write failed: %s", exc)


def _get_sp500_sectors() -> dict[str, str]:
    """Cached-or-fetched {ticker: GICS sector} for the full S&P 500."""
    cached = _load_cached_sp500_sectors()
    if cached is not None:
        return cached
    fetched = _fetch_sp500_gics_sectors()
    if fetched:
        _write_sp500_sectors_cache(fetched)
    return fetched


def sector_for(ticker: str) -> str | None:
    """Return the GICS sector for a ticker, or None if unclassified.

    Checks the cached/fetched full S&P 500 mapping first, then falls back to
    the static seed dict (non-S&P-500 tickers, or an emergency fallback if
    the fetch has failed and there's no cache yet).
    """
    upper = ticker.upper()
    sp500_sectors = _get_sp500_sectors()
    if upper in sp500_sectors:
        return sp500_sectors[upper]
    return _GICS_SECTORS.get(upper)


class SectorExposureTool(BaseTool):
    name = "sector_exposure"
    description = (
        "Group a list of candidate tickers by GICS sector -- covers the full "
        "S&P 500 via cached Wikipedia GICS data, falling back to a small "
        "static mapping for tickers outside the index -- and (optionally) "
        "compare against currently-held tickers to surface sector "
        "concentration and gaps. Informational only -- does not recommend "
        "rotating into or out of any sector."
    )
    parameters = {
        "type": "object",
        "properties": {
            "candidate_tickers": {"type": "array", "items": {"type": "string"}},
            "held_tickers": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["candidate_tickers"],
    }
    is_readonly = True

    def execute(
        self,
        candidate_tickers: list[str],
        held_tickers: list[str] | None = None,
        **_kwargs: Any,
    ) -> str:
        # **_kwargs absorbs framework-supplied arguments (run_dir, etc.).
        held_tickers = held_tickers or []
        by_sector: dict[str, dict[str, Any]] = {}
        unclassified: list[str] = []
        for ticker in candidate_tickers:
            sector = sector_for(ticker)
            if sector is None:
                unclassified.append(ticker)
                continue
            by_sector.setdefault(sector, {"candidates": [], "held_count": 0})
            by_sector[sector]["candidates"].append(ticker)
        for ticker in held_tickers:
            sector = sector_for(ticker)
            if sector is None:
                continue
            by_sector.setdefault(sector, {"candidates": [], "held_count": 0})
            by_sector[sector]["held_count"] += 1
        return json.dumps(
            {"ok": True, "by_sector": by_sector, "unclassified": unclassified}, ensure_ascii=False
        )

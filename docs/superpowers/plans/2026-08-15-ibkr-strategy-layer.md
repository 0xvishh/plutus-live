# IBKR Strategy Layer (UT Bot + Sector + Portfolio + Psychology + Persona + Memory) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the strategy/persona/memory layer from `docs/superpowers/specs/2026-08-15-plutus-live-integration-design.md` on top of Vibe-Trading, scoped to IBKR (read-only, paper-default) as decided — UT Bot alpha, sector awareness, portfolio awareness, psychology bias-check, quant persona, and the memory/learning system. Backpack connector and IBKR order execution are separate, later plans.

**Architecture:** All net-new logic lives under `agent/src/plutus_ext/` (single-file modules, ponytail-flat — no subpackages until a file actually needs splitting). Each module that must be *discovered* by an existing Vibe-Trading mechanism gets a thin shim at the location that mechanism scans: `agent/src/tools/<name>_tool.py` (re-exports a `plutus_ext` `BaseTool` — `src/tools/` is `pkgutil`-scanned, see `agent/src/tools/__init__.py:1-9`), `agent/src/factors/zoo/plutus/ut_bot.py` (AST-scanned by the Alpha Zoo registry), `agent/src/skills/<name>/SKILL.md` (auto-merged by `SkillsLoader`). No edits to `src/live/`, `src/agent/context.py`, or any existing test.

**Tech Stack:** Python (matches Vibe-Trading), pandas/numpy (UT Bot, already a dependency), stdlib `sqlite3` (memory — no new dependency), pytest (existing suite conventions).

## Global Constraints

- Never edit `agent/src/live/*`, `agent/src/agent/context.py`, or the `_SDK_CONNECTOR_MODULES`/gate-routing logic in `agent/src/trading/service.py`.
- Never edit an existing test file to make new code pass. Extend an existing file only to add a *new* test case that the file's existing scope covers.
- Every tool/skill/alpha is informational — no imperative ("you should buy/sell/hold") language anywhere in code, docstrings, or SKILL.md content, matching `context.py`'s "Analysis, not advice" house rule.
- All new code lives under `agent/src/plutus_ext/` (logic) with thin discovery shims at existing scan locations (`agent/src/tools/`, `agent/src/factors/zoo/plutus/`, `agent/src/skills/`). Tests live under `agent/tests/plutus_ext/` (new dir) and `agent/tests/factors/` (existing dir, one new file).
- `pyproject.toml` already sets `testpaths = ["agent/tests"]`, `pythonpath = ["agent"]` — all imports below are `from src....` (not `from agent.src....`), matching every existing file.

---

### Task 1: UT Bot signal — port + Alpha Zoo registration

**Files:**
- Create: `agent/src/plutus_ext/ut_bot_core.py` (verbatim port of `~/Desktop/plutus/plutus/screener/ut_bot.py`)
- Create: `agent/src/factors/zoo/plutus/__init__.py` (empty, matches sibling zoo dirs)
- Create: `agent/src/factors/zoo/plutus/ut_bot.py` (Alpha Zoo registration: `__alpha_meta__` + `compute(panel)`)
- Test: `agent/tests/plutus_ext/__init__.py` (empty)
- Test: `agent/tests/plutus_ext/test_ut_bot_core.py` (verbatim port of `~/Desktop/plutus/tests/screener/test_ut_bot.py`, import path only changes)
- Test: `agent/tests/factors/test_plutus_ut_bot_alpha.py`

**Interfaces:**
- Produces: `src.plutus_ext.ut_bot_core.ut_bot_signal(df: pd.DataFrame, key_value: float = 2.0, atr_period: int = 10) -> pd.DataFrame` — adds `atr`, `trailing_stop`, `signal` (`"buy"|"sell"|None`), `position` (`int`, -1/0/1) columns to a copy of `df` (which must have `high`/`low`/`close`). Raises `ValueError` if `len(df) < atr_period`.
- Produces: `src.factors.zoo.plutus.ut_bot.compute(panel: dict[str, pd.DataFrame]) -> pd.DataFrame` — wide DataFrame, same index/columns as `panel["close"]`, values in `{-1.0, 0.0, 1.0}` post-warmup and `NaN` during warmup (rows before `atr`'s 10-bar `min_periods` is satisfied for that ticker).

- [ ] **Step 1: Write the failing core-algorithm test**

Create `agent/tests/plutus_ext/__init__.py` (empty file) and `agent/tests/plutus_ext/test_ut_bot_core.py`:

```python
"""Hand-verified regression tests for the ported UT Bot ATR trailing-stop
signal. Ported verbatim from ~/Desktop/plutus/tests/screener/test_ut_bot.py --
every value here was hand-traced and adversarially reviewed twice; do not
"fix" a failing assertion without re-deriving the trace in the comment below."""
from __future__ import annotations

import pandas as pd
import pytest

from src.plutus_ext.ut_bot_core import ut_bot_signal


def _make_df(closes):
    # H=L=C keeps True Range = |close - prev_close|, which makes the
    # trailing-stop path fully hand-computable for the test below.
    return pd.DataFrame(
        {"open": closes, "high": closes, "low": closes, "close": closes, "volume": [1000] * len(closes)}
    )


def test_ut_bot_signal_fires_buy_then_sell_on_known_series():
    # Hand-computed with key_value=1.0, atr_period=1 (so ATR == that bar's
    # True Range exactly, no rolling window to reason about):
    #   close = [100, 101, 103, 106, 102, 95]
    #   TR    = [  0,   1,   2,   3,   4,  7]   (TR[0] = high[0]-low[0] = 0)
    #   nLoss = TR (key_value=1)
    #   stop[0] = close[0] - nLoss[0] = 100
    #   stop[1]: close[1]=101 > stop[0]=100, but close[0]=100 is NOT > stop[0]=100
    #            -> falls to "close > stop" branch: stop[1] = 101 - 1 = 100
    #   stop[2]: close[2]=103 > stop[1]=100 AND close[1]=101 > stop[1]=100
    #            -> stop[2] = max(100, 103-2) = 101
    #   stop[3]: close[3]=106 > stop[2]=101 AND close[2]=103 > stop[2]=101
    #            -> stop[3] = max(101, 106-3) = 103
    #   stop[4]: close[4]=102 not > stop[3]=103; close[4] < stop[3] but
    #            close[3]=106 is NOT < stop[3]=103 -> falls to else branch
    #            -> stop[4] = 102 + 4 = 106
    #   stop[5]: close[5]=95 < stop[4]=106 AND close[4]=102 < stop[4]=106
    #            -> stop[5] = min(106, 95+7) = 102
    # trailing_stop = [100, 100, 101, 103, 106, 102]
    # crossover buy at i=1 (100<=100 then 101>100), sell at i=4 (106>=103 then 102<106)
    closes = [100, 101, 103, 106, 102, 95]
    df = _make_df(closes)

    result = ut_bot_signal(df, key_value=1.0, atr_period=1)

    assert result["trailing_stop"].tolist() == [100.0, 100.0, 101.0, 103.0, 106.0, 102.0]
    assert result["signal"].tolist() == [None, "buy", None, None, "sell", None]
    assert result["position"].tolist() == [0, 1, 1, 1, -1, -1]


def test_ut_bot_signal_raises_on_insufficient_data():
    df = _make_df([100, 101])
    with pytest.raises(ValueError):
        ut_bot_signal(df, atr_period=10)


def test_ut_bot_signal_preserves_values_on_a_datetime_index():
    # Regression test for a real bug: an earlier version assigned the signal
    # column via pd.Series(signal, dtype=object) with no explicit index,
    # which silently upcast every value to NaN when the target DataFrame had
    # a real DatetimeIndex. A RangeIndex-only test suite cannot catch this
    # class of bug, since broken and working code produce identical output
    # when the index already happens to be a RangeIndex -- this test uses a
    # real DatetimeIndex specifically to close that gap.
    dates = pd.bdate_range("2026-01-01", periods=6)
    closes = [100, 101, 103, 106, 102, 95]
    df = pd.DataFrame(
        {"open": closes, "high": closes, "low": closes, "close": closes, "volume": [1000] * 6},
        index=dates,
    )

    result = ut_bot_signal(df, key_value=1.0, atr_period=1)

    assert result["trailing_stop"].tolist() == [100.0, 100.0, 101.0, 103.0, 106.0, 102.0]
    assert result["signal"].tolist() == [None, "buy", None, None, "sell", None]
    assert result["position"].tolist() == [0, 1, 1, 1, -1, -1]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd agent && python -m pytest tests/plutus_ext/test_ut_bot_core.py -v`
Expected: FAIL / ERROR — `ModuleNotFoundError: No module named 'src.plutus_ext.ut_bot_core'`

- [ ] **Step 3: Port the algorithm verbatim**

Create `agent/src/plutus_ext/ut_bot_core.py` with the exact content of `~/Desktop/plutus/plutus/screener/ut_bot.py` (read that file and copy it byte-for-byte — do not retype from memory). It must contain `compute_true_range`, `compute_atr`, and `ut_bot_signal`, and the signal-assignment line must read exactly:

```python
    out["signal"] = pd.Series(signal, index=df.index, dtype=object)
```

(never `pd.Series(signal, dtype=object)` without `index=` — that is the known bug this port must not reintroduce).

- [ ] **Step 4: Run test to verify it passes**

Run: `cd agent && python -m pytest tests/plutus_ext/test_ut_bot_core.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add agent/src/plutus_ext/__init__.py agent/src/plutus_ext/ut_bot_core.py agent/tests/plutus_ext/__init__.py agent/tests/plutus_ext/test_ut_bot_core.py
git commit -m "feat: port UT Bot ATR trailing-stop signal (hand-verified)"
```

(create `agent/src/plutus_ext/__init__.py` as an empty file first if it doesn't exist)

- [ ] **Step 6: Write the failing Alpha Zoo wrapper test**

Create `agent/tests/factors/test_plutus_ut_bot_alpha.py`:

```python
"""Tests for the plutus_ut_bot Alpha Zoo entry -- a thin per-ticker wrapper
around the already-hand-verified ut_bot_signal core (test_ut_bot_core.py).
This file verifies the GLUE (panel iteration, warmup masking, shape), not
the algorithm's arithmetic -- it cross-checks the wrapper's output against a
direct call to the same core function rather than re-deriving hand-traced
numbers."""
from __future__ import annotations

import pandas as pd

from src.factors.registry import AlphaMeta
from src.factors.zoo.plutus.ut_bot import __alpha_meta__, compute
from src.plutus_ext.ut_bot_core import ut_bot_signal


def _wide_panel(tickers_closes: dict[str, list[float]]) -> dict[str, pd.DataFrame]:
    n = len(next(iter(tickers_closes.values())))
    index = pd.bdate_range("2026-01-01", periods=n)
    close = pd.DataFrame(tickers_closes, index=index)
    return {"high": close.copy(), "low": close.copy(), "close": close}


def test_alpha_meta_validates_against_registry_schema():
    AlphaMeta.model_validate(__alpha_meta__)


def test_compute_matches_core_signal_after_warmup():
    closes = [100, 101, 103, 106, 102, 95, 97, 99, 108, 90, 92, 96, 101, 105, 99]
    panel = _wide_panel({"AAA": closes, "BBB": [c + 5 for c in closes]})

    out = compute(panel)

    assert list(out.columns) == ["AAA", "BBB"]
    assert out.index.equals(panel["close"].index)
    for ticker in ("AAA", "BBB"):
        ticker_df = pd.DataFrame(
            {
                "high": panel["high"][ticker],
                "low": panel["low"][ticker],
                "close": panel["close"][ticker],
            },
            index=panel["close"].index,
        )
        expected = ut_bot_signal(ticker_df, key_value=2.0, atr_period=10)
        warm = expected["atr"].notna()
        assert out.loc[warm, ticker].tolist() == expected.loc[warm, "position"].astype(float).tolist()
        assert out.loc[~warm, ticker].isna().all()


def test_compute_skips_ticker_with_too_few_bars():
    panel = _wide_panel({"SHORT": [100, 101, 99]})
    out = compute(panel)
    assert out["SHORT"].isna().all()
```

- [ ] **Step 7: Run test to verify it fails**

Run: `cd agent && python -m pytest tests/factors/test_plutus_ut_bot_alpha.py -v`
Expected: FAIL / ERROR — `ModuleNotFoundError: No module named 'src.factors.zoo.plutus'`

- [ ] **Step 8: Write the Alpha Zoo registration**

Create `agent/src/factors/zoo/plutus/__init__.py` (empty file).

Create `agent/src/factors/zoo/plutus/ut_bot.py`:

```python
"""UT Bot ATR trailing-stop signal, registered as an Alpha Zoo factor.

Wraps src.plutus_ext.ut_bot_core.ut_bot_signal (hand-verified, see
agent/tests/plutus_ext/test_ut_bot_core.py) per-ticker across a wide panel.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.plutus_ext.ut_bot_core import ut_bot_signal

ALPHA_ID = "plutus_ut_bot"

__alpha_meta__ = {
    "id": "plutus_ut_bot",
    "nickname": "UT Bot ATR Trailing Stop",
    "theme": ["momentum"],
    "formula_latex": r"\text{position}_t = \text{sign of the last close/trailing-stop crossover}",
    "columns_required": ["high", "low", "close"],
    "extras_required": [],
    "requires_sector": False,
    "universe": ["equity_us"],
    "frequency": ["1D"],
    "decay_horizon": 10,
    "min_warmup_bars": 10,
    "notes": (
        "key_value=2.0, atr_period=10 (defaults). +1 long / -1 short / 0 flat "
        "once warmed up; NaN before the 10-bar ATR window is satisfied."
    ),
}

_KEY_VALUE = 2.0
_ATR_PERIOD = 10


def compute(panel: dict) -> pd.DataFrame:
    """Apply UT Bot per-ticker across the wide panel.

    Returns position (-1.0/0.0/1.0), NaN for rows before that ticker's ATR
    warmup completes (registry NaN-in-warmup convention).
    """
    high, low, close = panel["high"], panel["low"], panel["close"]
    out = pd.DataFrame(np.nan, index=close.index, columns=close.columns, dtype=float)
    for ticker in close.columns:
        ticker_df = pd.DataFrame(
            {"high": high[ticker], "low": low[ticker], "close": close[ticker]},
            index=close.index,
        )
        try:
            result = ut_bot_signal(ticker_df, key_value=_KEY_VALUE, atr_period=_ATR_PERIOD)
        except ValueError:
            continue  # too few bars for this ticker -- stays NaN
        warm = result["atr"].notna()
        out.loc[warm, ticker] = result.loc[warm, "position"].astype(float)
    return out
```

- [ ] **Step 9: Run test to verify it passes**

Run: `cd agent && python -m pytest tests/factors/test_plutus_ut_bot_alpha.py -v`
Expected: 3 passed

- [ ] **Step 10: Run the full factors suite to confirm no registry-wide regression**

Run: `cd agent && python -m pytest tests/factors/ -v`
Expected: all pass, including `test_lookahead.py`, `test_alpha_purity.py` picking up the new `plutus_ut_bot` alpha with no violation.

- [ ] **Step 11: Commit**

```bash
git add agent/src/factors/zoo/plutus/ agent/tests/factors/test_plutus_ut_bot_alpha.py
git commit -m "feat: register UT Bot as an Alpha Zoo factor (plutus_ut_bot)"
```

---

### Task 2: Sector exposure tool

**Files:**
- Create: `agent/src/plutus_ext/sector.py`
- Create: `agent/src/tools/sector_exposure_tool.py` (discovery shim)
- Test: `agent/tests/plutus_ext/test_sector.py`

**Interfaces:**
- Produces: `src.plutus_ext.sector.sector_for(ticker: str) -> str | None`
- Produces: `src.plutus_ext.sector.SectorExposureTool` (a `BaseTool`, `name = "sector_exposure"`)

- [ ] **Step 1: Write the failing test**

Create `agent/tests/plutus_ext/test_sector.py`:

```python
"""Tests for the GICS sector-exposure tool -- informational grouping only."""
from __future__ import annotations

import json

from src.plutus_ext.sector import SectorExposureTool


def test_groups_by_sector_and_counts_held():
    tool = SectorExposureTool()
    result = json.loads(
        tool.execute(candidate_tickers=["AAPL", "MSFT", "JPM"], held_tickers=["AAPL"])
    )
    assert result["ok"] is True
    assert set(result["by_sector"]["Information Technology"]["candidates"]) == {"AAPL", "MSFT"}
    assert result["by_sector"]["Information Technology"]["held_count"] == 1
    assert result["by_sector"]["Financials"]["held_count"] == 0


def test_unclassified_ticker_reported_separately_not_dropped():
    tool = SectorExposureTool()
    result = json.loads(tool.execute(candidate_tickers=["ZZZZ_UNKNOWN"]))
    assert result["unclassified"] == ["ZZZZ_UNKNOWN"]
    assert result["by_sector"] == {}


def test_default_held_tickers_is_empty_not_shared_mutable_state():
    tool = SectorExposureTool()
    first = json.loads(tool.execute(candidate_tickers=["AAPL"], held_tickers=["AAPL"]))
    second = json.loads(tool.execute(candidate_tickers=["MSFT"]))
    assert first["by_sector"]["Information Technology"]["held_count"] == 1
    assert second["by_sector"]["Information Technology"]["held_count"] == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd agent && python -m pytest tests/plutus_ext/test_sector.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.plutus_ext.sector'`

- [ ] **Step 3: Write the implementation**

Create `agent/src/plutus_ext/sector.py`:

```python
"""GICS sector tagging + exposure/gap tool -- informational only, never directive.

ponytail: static seed mapping (v1), covers a small common-large-cap universe.
Swap for a real GICS data source once the tradeable universe outgrows a
hand-maintained dict.
"""

from __future__ import annotations

import json
from typing import Any

from src.agent.tools import BaseTool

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


def sector_for(ticker: str) -> str | None:
    """Return the GICS sector for a ticker, or None if unclassified."""
    return _GICS_SECTORS.get(ticker.upper())


class SectorExposureTool(BaseTool):
    name = "sector_exposure"
    description = (
        "Group a list of candidate tickers by GICS sector, and (optionally) "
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

    def execute(self, candidate_tickers: list[str], held_tickers: list[str] | None = None) -> str:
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
            if sector is not None and sector in by_sector:
                by_sector[sector]["held_count"] += 1
        return json.dumps(
            {"ok": True, "by_sector": by_sector, "unclassified": unclassified}, ensure_ascii=False
        )
```

Create `agent/src/tools/sector_exposure_tool.py` (discovery shim -- `src/tools/` is `pkgutil`-scanned; this file's only job is to make `SectorExposureTool` importable from there):

```python
"""Discovery shim -- src/tools/ is pkgutil-scanned; real logic lives in
src.plutus_ext.sector (see agent/src/tools/__init__.py:1-9)."""

from src.plutus_ext.sector import SectorExposureTool

__all__ = ["SectorExposureTool"]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd agent && python -m pytest tests/plutus_ext/test_sector.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add agent/src/plutus_ext/sector.py agent/src/tools/sector_exposure_tool.py agent/tests/plutus_ext/test_sector.py
git commit -m "feat: add GICS sector-exposure tool"
```

---

### Task 3: Portfolio/holdings context tool

**Files:**
- Create: `agent/src/plutus_ext/portfolio.py`
- Create: `agent/src/tools/portfolio_context_tool.py` (discovery shim)
- Test: `agent/tests/plutus_ext/test_portfolio.py`

**Interfaces:**
- Consumes: `src.trading.service.get_account(profile_id) -> dict` (keys: `status`, `summary`, ...), `get_positions(profile_id) -> dict` (keys: `status`, `positions: list[{"symbol","avg_cost","position",...}]`), `get_quote(symbol, profile_id) -> dict` (keys: `status`, `quote: {"last","close",...}`) -- all already implemented in Vibe-Trading, verified at `agent/src/trading/connectors/ibkr/local.py:264-312` and `agent/src/trading/service.py`.
- Produces: `src.plutus_ext.portfolio.PortfolioContextTool` (a `BaseTool`, `name = "portfolio_context"`)

- [ ] **Step 1: Write the failing test**

Create `agent/tests/plutus_ext/test_portfolio.py`:

```python
"""Tests for PortfolioContextTool -- facts only, never a buy/sell/hold
directive. Broker reads are mocked; this tests the glue and the
unrealized-P&L arithmetic, not the IBKR connector itself (already tested
elsewhere)."""
from __future__ import annotations

import json

from src.plutus_ext import portfolio as portfolio_mod
from src.plutus_ext.portfolio import PortfolioContextTool


def test_reports_unrealized_pct_from_avg_cost_and_quote(monkeypatch):
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod,
        "get_positions",
        lambda profile_id: {
            "status": "ok",
            "positions": [{"symbol": "AAPL", "avg_cost": 100.0, "position": 10}],
        },
    )
    monkeypatch.setattr(
        portfolio_mod,
        "get_quote",
        lambda symbol, profile_id: {"status": "ok", "quote": {"last": 92.0, "close": 91.0}},
    )

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    assert result["ok"] is True
    row = result["positions"][0]
    assert row["current_price"] == 92.0
    assert row["unrealized_pct"] == -8.0


def test_falls_back_to_close_when_no_last_price(monkeypatch):
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod,
        "get_positions",
        lambda profile_id: {"status": "ok", "positions": [{"symbol": "TSLA", "avg_cost": 200.0, "position": 5}]},
    )
    monkeypatch.setattr(
        portfolio_mod,
        "get_quote",
        lambda symbol, profile_id: {"status": "ok", "quote": {"last": None, "close": 220.0}},
    )

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    row = result["positions"][0]
    assert row["current_price"] == 220.0
    assert row["unrealized_pct"] == 10.0


def test_surfaces_error_without_fabricating_data(monkeypatch):
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "error", "error": "no session"})
    monkeypatch.setattr(portfolio_mod, "get_positions", lambda profile_id: {"status": "error"})

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    assert result["ok"] is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd agent && python -m pytest tests/plutus_ext/test_portfolio.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.plutus_ext.portfolio'`

- [ ] **Step 3: Write the implementation**

Create `agent/src/plutus_ext/portfolio.py`:

```python
"""Portfolio/holdings awareness -- factual context only, never a directive.

Reuses src.trading.service's broker-agnostic reads; no new broker-read code.
"""

from __future__ import annotations

import json
from typing import Any

from src.agent.tools import BaseTool
from src.trading.service import get_account, get_positions, get_quote


class PortfolioContextTool(BaseTool):
    name = "portfolio_context"
    description = (
        "Read current account summary, positions, and unrealized P&L for a "
        "broker profile. Returns facts only (e.g. 'position X is down 8% "
        "from cost basis') -- never a buy/sell/hold recommendation."
    )
    parameters = {
        "type": "object",
        "properties": {"profile_id": {"type": "string"}},
        "required": [],
    }
    is_readonly = True

    def execute(self, profile_id: str | None = None) -> str:
        account = get_account(profile_id)
        positions = get_positions(profile_id)
        if account.get("status") != "ok" or positions.get("status") != "ok":
            return json.dumps({"ok": False, "account": account, "positions": positions}, ensure_ascii=False)

        rows: list[dict[str, Any]] = []
        for pos in positions.get("positions", []):
            symbol = pos.get("symbol")
            avg_cost = pos.get("avg_cost")
            price = None
            if symbol:
                quote = get_quote(symbol, profile_id)
                if quote.get("status") == "ok":
                    q = quote.get("quote", {})
                    price = q.get("last") or q.get("close")
            unrealized_pct = None
            if avg_cost and price:
                unrealized_pct = round((price - avg_cost) / avg_cost * 100, 2)
            rows.append({**pos, "current_price": price, "unrealized_pct": unrealized_pct})

        return json.dumps(
            {"ok": True, "account": account.get("summary"), "positions": rows}, ensure_ascii=False
        )
```

Create `agent/src/tools/portfolio_context_tool.py` (discovery shim):

```python
"""Discovery shim -- src/tools/ is pkgutil-scanned; real logic lives in
src.plutus_ext.portfolio (see agent/src/tools/__init__.py:1-9)."""

from src.plutus_ext.portfolio import PortfolioContextTool

__all__ = ["PortfolioContextTool"]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd agent && python -m pytest tests/plutus_ext/test_portfolio.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add agent/src/plutus_ext/portfolio.py agent/src/tools/portfolio_context_tool.py agent/tests/plutus_ext/test_portfolio.py
git commit -m "feat: add portfolio/holdings context tool"
```

---

### Task 4: Trading-psychology bias-check tool

**Files:**
- Create: `agent/src/plutus_ext/psychology.py`
- Create: `agent/src/tools/trading_bias_check_tool.py` (discovery shim)
- Test: `agent/tests/plutus_ext/test_psychology.py`

**Interfaces:**
- Produces: `src.plutus_ext.psychology.check_bias(**context) -> dict` — `{"verdict": "clean"|"downgraded"|"vetoed", "flags": list[str]}`
- Produces: `src.plutus_ext.psychology.BiasCheckTool` (a `BaseTool`, `name = "trading_bias_check"`)

- [ ] **Step 1: Write the failing test**

Create `agent/tests/plutus_ext/test_psychology.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd agent && python -m pytest tests/plutus_ext/test_psychology.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.plutus_ext.psychology'`

- [ ] **Step 3: Write the implementation**

Create `agent/src/plutus_ext/psychology.py`:

```python
"""Trading-psychology bias-check -- downgrades or vetoes a signal before it
is finalized into a recommendation. Never itself issues buy/sell advice.

Checks the classic biases (Mark Douglas, Trading in the Zone): FOMO, revenge
trading, overconfidence, loss-aversion "hope and hold". Confirmation bias is
a narrative-matching judgment call, handled qualitatively by
agent/src/skills/trading-psychology/SKILL.md, not a numeric rule here.
"""

from __future__ import annotations

import json
from typing import Any

from src.agent.tools import BaseTool

# ponytail: fixed thresholds (v1); promote to config if they need per-account
# tuning later.
_FOMO_RECENT_MOVE_PCT = 15.0
_REVENGE_SIZE_MULTIPLE = 1.5
_OVERCONFIDENCE_WIN_STREAK = 5
_LOSS_AVERSION_DRAWDOWN_PCT = -15.0


def check_bias(
    *,
    recent_move_pct: float | None = None,
    proposed_size_usd: float | None = None,
    typical_size_usd: float | None = None,
    last_trade_was_loss: bool = False,
    consecutive_wins: int = 0,
    is_existing_position: bool = False,
    unrealized_pct: float | None = None,
    thesis_still_valid: bool = True,
) -> dict[str, Any]:
    """Evaluate one candidate signal/trade context for classic behavioral biases."""
    flags: list[str] = []

    if recent_move_pct is not None and abs(recent_move_pct) >= _FOMO_RECENT_MOVE_PCT:
        flags.append(f"fomo: recent move {recent_move_pct:+.1f}% >= {_FOMO_RECENT_MOVE_PCT}% threshold")

    if (
        last_trade_was_loss
        and proposed_size_usd is not None
        and typical_size_usd
        and proposed_size_usd >= typical_size_usd * _REVENGE_SIZE_MULTIPLE
    ):
        flags.append(
            f"revenge_trading: sizing {proposed_size_usd:.0f} is "
            f">= {_REVENGE_SIZE_MULTIPLE}x typical {typical_size_usd:.0f} after a loss"
        )

    if consecutive_wins >= _OVERCONFIDENCE_WIN_STREAK:
        flags.append(f"overconfidence: {consecutive_wins} consecutive wins >= {_OVERCONFIDENCE_WIN_STREAK}")

    if (
        is_existing_position
        and not thesis_still_valid
        and unrealized_pct is not None
        and unrealized_pct <= _LOSS_AVERSION_DRAWDOWN_PCT
    ):
        flags.append(
            f"loss_aversion: holding a broken thesis at {unrealized_pct:.1f}% "
            f"unrealized (hope-and-hold pattern)"
        )

    if not flags:
        verdict = "clean"
    elif any(f.startswith("loss_aversion") or f.startswith("revenge_trading") for f in flags):
        verdict = "vetoed"
    else:
        verdict = "downgraded"

    return {"verdict": verdict, "flags": flags}


class BiasCheckTool(BaseTool):
    name = "trading_bias_check"
    description = (
        "Check a candidate signal/trade context against classic trading "
        "psychology biases (FOMO, revenge trading, overconfidence, "
        "loss-aversion hope-and-hold) before it is finalized into a "
        "recommendation. May downgrade or veto; never issues advice itself."
    )
    parameters = {
        "type": "object",
        "properties": {
            "recent_move_pct": {"type": "number"},
            "proposed_size_usd": {"type": "number"},
            "typical_size_usd": {"type": "number"},
            "last_trade_was_loss": {"type": "boolean"},
            "consecutive_wins": {"type": "integer"},
            "is_existing_position": {"type": "boolean"},
            "unrealized_pct": {"type": "number"},
            "thesis_still_valid": {"type": "boolean"},
        },
        "required": [],
    }
    is_readonly = True

    def execute(self, **kwargs: Any) -> str:
        return json.dumps({"ok": True, **check_bias(**kwargs)}, ensure_ascii=False)
```

Create `agent/src/tools/trading_bias_check_tool.py` (discovery shim):

```python
"""Discovery shim -- src/tools/ is pkgutil-scanned; real logic lives in
src.plutus_ext.psychology (see agent/src/tools/__init__.py:1-9)."""

from src.plutus_ext.psychology import BiasCheckTool

__all__ = ["BiasCheckTool"]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd agent && python -m pytest tests/plutus_ext/test_psychology.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add agent/src/plutus_ext/psychology.py agent/src/tools/trading_bias_check_tool.py agent/tests/plutus_ext/test_psychology.py
git commit -m "feat: add trading-psychology bias-check tool"
```

---

### Task 5: Memory/learning system (pattern-memory, forward journal, avoid-list, calibration)

**Files:**
- Create: `agent/src/plutus_ext/memory.py`
- Create: `agent/src/tools/plutus_memory_tool.py` (discovery shim)
- Test: `agent/tests/plutus_ext/test_memory.py`

**Interfaces:**
- Produces: `connect(db_path) -> sqlite3.Connection`, `record_signal(conn, *, ticker, setup_type, signal_direction, conviction, price_at_signal, signal_date, sector=None) -> int`, `mark_to_market(conn, *, journal_id, horizon_days, price_at_horizon) -> float`, `historical_hit_rate(conn, *, setup_type, horizon_days, ticker=None, sector=None) -> dict`, `avoid_list(conn, *, horizon_days, min_samples=5, max_hit_rate=0.35) -> list[dict]`, `calibration_curve(conn, *, horizon_days, bins=5) -> list[dict]`
- Produces: `src.plutus_ext.memory.PlutusMemoryTool` (a `BaseTool`, `name = "plutus_memory"`)

- [ ] **Step 1: Write the failing test**

Create `agent/tests/plutus_ext/test_memory.py`:

```python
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
    assert result == {"sample_count": 3, "hit_rate": pytest.approx(2 / 3, abs=1e-4)}


def test_historical_hit_rate_empty_when_no_matching_samples(conn):
    result = historical_hit_rate(conn, setup_type="never_seen", horizon_days=5)
    assert result == {"sample_count": 0, "hit_rate": None}


def test_avoid_list_flags_low_hit_rate_ticker_at_min_samples(conn):
    for outcome in [95, 96, 94, 97, 93]:  # 5 samples, 0 hits, price_at_signal=100
        jid = record_signal(
            conn, ticker="BAD", setup_type="fade", signal_direction=1,
            conviction=0.5, price_at_signal=100, signal_date="2026-08-01",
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd agent && python -m pytest tests/plutus_ext/test_memory.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.plutus_ext.memory'`

- [ ] **Step 3: Write the implementation**

Create `agent/src/plutus_ext/memory.py`:

```python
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
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from src.agent.tools import BaseTool
from src.config.paths import get_runtime_root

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

CREATE TABLE IF NOT EXISTS outcomes (
    journal_id INTEGER NOT NULL REFERENCES journal(id),
    horizon_days INTEGER NOT NULL,
    price_at_horizon REAL NOT NULL,
    return_pct REAL NOT NULL,
    PRIMARY KEY (journal_id, horizon_days)
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.executescript(_SCHEMA)
    return conn


def _default_db_path() -> Path:
    return get_runtime_root() / "plutus_memory.db"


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
    with closing(conn.cursor()) as cur:
        cur.execute(
            "INSERT INTO journal (ticker, setup_type, sector, signal_direction, conviction, "
            "price_at_signal, signal_date) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ticker, setup_type, sector, signal_direction, conviction, price_at_signal, signal_date),
        )
        conn.commit()
        return cur.lastrowid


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
    if not rows:
        return {"sample_count": 0, "hit_rate": None}
    hits = sum(1 for (r,) in rows if r > 0)
    return {"sample_count": len(rows), "hit_rate": round(hits / len(rows), 4)}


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
        idx = min(int(conviction / bucket_width), bins - 1)
        buckets[idx].append((conviction, ret))
    curve = []
    for idx in range(bins):
        entries = buckets[idx]
        low, high = idx * bucket_width, (idx + 1) * bucket_width
        if not entries:
            curve.append({"conviction_range": [low, high], "sample_count": 0, "realized_win_rate": None})
            continue
        hits = sum(1 for _, r in entries if r > 0)
        curve.append(
            {"conviction_range": [low, high], "sample_count": len(entries), "realized_win_rate": round(hits / len(entries), 4)}
        )
    return curve


class PlutusMemoryTool(BaseTool):
    name = "plutus_memory"
    description = (
        "Query the forward-performance memory system: historical hit rate "
        "for a setup type (pattern-memory, use BEFORE finalizing a pick's "
        "conviction), the auto-derived avoid-list, or the calibration curve "
        "(predicted conviction vs realized win rate). Read-only -- recording "
        "new signals/outcomes happens through the strategy layer directly, "
        "not this tool."
    )
    parameters = {
        "type": "object",
        "properties": {
            "mode": {"type": "string", "enum": ["hit_rate", "avoid_list", "calibration"]},
            "setup_type": {"type": "string"},
            "horizon_days": {"type": "integer"},
            "ticker": {"type": "string"},
            "sector": {"type": "string"},
        },
        "required": ["mode", "horizon_days"],
    }
    is_readonly = True

    def execute(self, mode: str, horizon_days: int, **kwargs: Any) -> str:
        conn = connect(_default_db_path())
        try:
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
            elif mode == "calibration":
                result = {"calibration_curve": calibration_curve(conn, horizon_days=horizon_days)}
            else:
                return json.dumps({"ok": False, "error": f"unknown mode {mode!r}"})
            return json.dumps({"ok": True, **result}, ensure_ascii=False)
        finally:
            conn.close()
```

Create `agent/src/tools/plutus_memory_tool.py` (discovery shim):

```python
"""Discovery shim -- src/tools/ is pkgutil-scanned; real logic lives in
src.plutus_ext.memory (see agent/src/tools/__init__.py:1-9)."""

from src.plutus_ext.memory import PlutusMemoryTool

__all__ = ["PlutusMemoryTool"]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd agent && python -m pytest tests/plutus_ext/test_memory.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add agent/src/plutus_ext/memory.py agent/src/tools/plutus_memory_tool.py agent/tests/plutus_ext/test_memory.py
git commit -m "feat: add memory/learning system (pattern-memory, journal, avoid-list, calibration)"
```

---

### Task 6: Quant persona + trading-psychology skills

**Files:**
- Create: `agent/src/skills/quant-persona/SKILL.md`
- Create: `agent/src/skills/trading-psychology/SKILL.md`
- Test: `agent/tests/plutus_ext/test_skill_frontmatter.py`

**Interfaces:**
- Produces: two `SKILL.md` files, auto-merged by the existing `SkillsLoader` (`agent/src/agent/skills.py`) -- no code registration needed.

- [ ] **Step 1: Write the failing test**

Create `agent/tests/plutus_ext/test_skill_frontmatter.py`:

```python
"""Confirms the two new SKILL.md files have valid frontmatter -- a malformed
frontmatter block silently drops a skill from the loader with no error, so
this is the one cheap check that catches it.

ponytail: hand-rolled key: value parser, not a YAML library -- the
frontmatter here is two flat scalar fields (name, description), and pulling
in a YAML dependency (unverified as already installed) for that is more
machinery than the problem needs."""
from __future__ import annotations

from pathlib import Path

_SKILLS_DIR = Path(__file__).parents[2] / "src" / "skills"


def _frontmatter(skill_md_path: Path) -> dict[str, str]:
    text = skill_md_path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{skill_md_path} must start with a --- frontmatter block"
    _, block, _ = text.split("---\n", 2)
    fields: dict[str, str] = {}
    for line in block.splitlines():
        if not line.strip() or ":" not in line:
            continue
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip().strip('"')
    return fields


def test_quant_persona_frontmatter_valid():
    fm = _frontmatter(_SKILLS_DIR / "quant-persona" / "SKILL.md")
    assert fm["name"] == "quant-persona"
    assert fm["description"]


def test_trading_psychology_frontmatter_valid():
    fm = _frontmatter(_SKILLS_DIR / "trading-psychology" / "SKILL.md")
    assert fm["name"] == "trading-psychology"
    assert fm["description"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd agent && python -m pytest tests/plutus_ext/test_skill_frontmatter.py -v`
Expected: FAIL — `AssertionError` (files don't exist yet) or `FileNotFoundError`

- [ ] **Step 3: Write the quant-persona skill**

Create `agent/src/skills/quant-persona/SKILL.md`:

```markdown
---
name: quant-persona
category: strategy
description: "Hedge-fund-grade analytical framing for trade research: mean reversion, volatility-regime awareness, correlation/hedging, risk-adjusted position sizing, drawdown discipline, gap-fill/VWAP/opening-range patterns, cross-sectional ranking, and options-flow-implied skew as a sentiment proxy. Sharp and aggressive in analytical depth and conviction language, never in recklessness. Analysis, not advice -- states evidence and conviction, never buy/sell/hold or a position size. Hard boundary: legitimate edge-finding only, never manipulation, spoofing, front-running, or insider-information reasoning, under any framing."
---

# Quant Persona

Ground every piece of analysis in real institutional technique, stated as
evidence and conviction -- never as an instruction to act. This skill shapes
*how* a signal is discussed, not whether a trade happens.

## Technique checklist

- **Mean reversion vs. momentum**: state which regime the current setup fits
  (e.g. "UT Bot flipped long into a 20-day high -- momentum continuation, not
  a reversion setup") rather than treating every signal identically.
- **Volatility regime**: cite realized/implied vol context when it changes
  the read (a breakout in a low-vol regime carries different weight than the
  same breakout during elevated vol).
- **Correlation / hedging**: when multiple candidate picks are correlated
  (same sector, same factor), say so explicitly rather than presenting them
  as independent opportunities.
- **Risk-adjusted framing**: discuss position sizing in risk terms (e.g. "a
  2R stop at the trailing-stop level") as *information*, never as a
  prescribed dollar amount or share count -- sizing decisions stay with the
  user.
- **Drawdown discipline**: when a pattern-memory query (`plutus_memory`
  tool) shows a setup's historical max adverse excursion, surface it
  alongside the hit rate, not just the win rate.
- **Gap-fill / VWAP / opening-range**: reference these as concrete technical
  levels when relevant to the specific setup, not as decoration.
- **Cross-sectional ranking**: when several UT Bot candidates fire at once,
  rank them by conviction (informed by `plutus_memory` historical hit rate),
  not just by recency.
- **Options-flow-implied skew**: where available, treat unusual put/call
  skew as a sentiment data point alongside the price signal, not a signal on
  its own.

## Register

Write like an analyst handing a portfolio manager a memo, not like a broker
pitching a trade: "the setup shows X, historical hit rate for this pattern
is Y%, key risk is Z" -- not "you should buy X."

## Hard boundary -- does not move regardless of how this persona is invoked

Legitimate edge-finding only. Never design or suggest market manipulation,
spoofing, front-running, or reasoning that depends on non-public
(insider) information, under any framing, including a request to be
"aggressive" or "ruthless." If a technique only works because it's illegal
or exploits other participants unfairly, stop and flag it instead of
describing it as a strategy.
```

- [ ] **Step 4: Write the trading-psychology skill**

Create `agent/src/skills/trading-psychology/SKILL.md`:

```markdown
---
name: trading-psychology
category: strategy
description: "Trading-psychology discipline layer (Mark Douglas, Trading in the Zone): checks a candidate signal for FOMO, revenge trading, overconfidence after a win streak, loss-aversion 'hope and hold' on a broken thesis, and confirmation bias, BEFORE it is finalized into a recommendation. The trading_bias_check tool covers the first four numerically; confirmation bias is a qualitative self-check described here, since it can't be reduced to a threshold."
---

# Trading Psychology Discipline

Run this check on every candidate signal before it reaches the user, in
addition to (not instead of) calling the `trading_bias_check` tool for the
four numerically-checkable biases.

## The five biases

| Bias | Numeric check (tool) | What it looks like |
|------|----------------------|---------------------|
| FOMO | `recent_move_pct` | Chasing a ticker that already moved sharply; the setup looks good mainly because it's already worked. |
| Revenge trading | `last_trade_was_loss` + oversized `proposed_size_usd` | Sizing up specifically to "win back" a recent loss. |
| Overconfidence | `consecutive_wins` | Treating a win streak as skill rather than variance; loosening risk discipline after wins. |
| Loss-aversion / hope-and-hold | `is_existing_position` + `thesis_still_valid=false` | Holding a losing position past the point the original thesis broke, waiting for it to "come back." |
| Confirmation bias | *(qualitative -- see below)* | Only searching for evidence that supports a thesis already formed; ignoring the UT Bot signal or portfolio context when it disagrees. |

## Confirmation-bias self-check (qualitative)

Before finalizing a pick, ask:

1. If the UT Bot signal, sector-exposure gap, or portfolio context each
   pointed a different direction, did I present all three, or only the one
   that supported the setup I already liked?
2. Did I search for a reason this setup could fail as hard as I searched for
   why it works?
3. Would I describe this setup the same way if the ticker's recent
   performance were flat instead of impressive?

If any answer is "no," say so explicitly in the output rather than silently
smoothing over it -- e.g. "note: portfolio context shows this ticker is
already a concentrated position, which cuts against this pick."

## How this composes with quant-persona

`quant-persona` shapes the *language* (evidence, conviction, never
imperative). This skill shapes *what gets included* -- a bias-flagged setup
still gets described accurately, with the flag stated as a fact, not
suppressed to make the pitch cleaner.
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd agent && python -m pytest tests/plutus_ext/test_skill_frontmatter.py -v`
Expected: 2 passed

(if `yaml` import fails, check `pyproject.toml` for `pyyaml`/`PyYAML` in the existing dependency list before adding one -- it is almost certainly already a transitive dependency given the codebase's YAML usage elsewhere; do not add a new dependency without checking first)

- [ ] **Step 6: Commit**

```bash
git add agent/src/skills/quant-persona/ agent/src/skills/trading-psychology/ agent/tests/plutus_ext/test_skill_frontmatter.py
git commit -m "feat: add quant-persona and trading-psychology skills"
```

---

### Task 7: Full-suite regression check

**Files:** none created/modified -- verification only.

- [ ] **Step 1: Run the complete existing + new test suite**

Run: `cd agent && python -m pytest -q`
Expected: all tests pass (existing ~496 files + the new `agent/tests/plutus_ext/` directory + `test_plutus_ut_bot_alpha.py`), zero failures, zero skips introduced by this change.

- [ ] **Step 2: Confirm no existing test file was modified**

Run: `git log --oneline docs/superpowers/plans/2026-08-15-ibkr-strategy-layer.md 2>/dev/null; git diff --stat 4b5ada70..HEAD -- agent/tests/ | grep -v "^ agent/tests/plutus_ext/\|^ agent/tests/factors/test_plutus_ut_bot_alpha.py"`
Expected: empty output -- confirms every touched test-tree path is one of the new files from this plan, nothing pre-existing was edited.

- [ ] **Step 3: Confirm the new tools are actually discoverable (smoke check, not a unit test)**

Run:
```bash
cd agent && python -c "
from src.tools import build_registry
registry = build_registry()
for name in ('sector_exposure', 'portfolio_context', 'trading_bias_check', 'plutus_memory'):
    assert name in registry, f'{name} not registered'
print('all 4 plutus tools registered:', [n for n in registry.tool_names if n.startswith('sector_exposure') or n in ('portfolio_context','trading_bias_check','plutus_memory')])
"
```
Expected: prints all 4 tool names, no `AssertionError`.

- [ ] **Step 4: Commit (if step 3 required any fix)**

Only commit if step 3 uncovered a discovery bug that needed a fix; otherwise this task ends at verification with nothing to commit.

---

## Addendum (2026-08-20): scope change + 2 new tasks

Per the user: trade execution is dropped from this project permanently (too
risky for an AI-driven, VPS-deployed system) — research/analysis/scanning
only, no order placement anywhere, on any broker, ever. The Backpack
connector is not built. This addendum adds two research-only tasks; nothing
above changes.

### Task 8: Heikin Ashi transform + UT Bot on Heikin Ashi

**Files:**
- Create: `agent/src/plutus_ext/heikin_ashi.py`
- Create: `agent/tests/plutus_ext/test_heikin_ashi.py`
- Create: `agent/src/factors/zoo/plutus/ut_bot_heikin_ashi.py`
- Create: `agent/tests/factors/test_plutus_ut_bot_heikin_ashi_alpha.py`

**Interfaces:**
- Produces: `src.plutus_ext.heikin_ashi.to_heikin_ashi(df: pd.DataFrame) -> pd.DataFrame` — `df` needs `open`/`high`/`low`/`close`; returns a new DataFrame (same index) with `ha_open`/`ha_high`/`ha_low`/`ha_close`. Raises `ValueError` on an empty frame.
- Produces: `src.factors.zoo.plutus.ut_bot_heikin_ashi.compute(panel) -> pd.DataFrame` — same shape/NaN convention as `plutus_ut_bot` (Task 1), but the input OHLC is Heikin-Ashi-transformed per ticker before the (already-hand-verified) UT Bot trailing-stop logic runs on it.

**Lesson from Task 1, binding here too:** `agent/tests/factors/test_alpha_purity.py` AST-gates every file under `agent/src/factors/zoo/` — only `pandas`/`numpy`/`scipy`/`__future__`/`typing`/`math`/`dataclasses` imports and exactly one repo import (`src.factors.base`) are allowed; `src.plutus_ext.*` imports are forbidden. Module-level statements are restricted to imports, function defs, `ALPHA_ID`, `__alpha_meta__`, and the docstring — no module-level constants like `_KEY_VALUE = 2.0`. This means `ut_bot_heikin_ashi.py`'s `compute()` must **inline** the Heikin Ashi transform and the UT Bot algorithm as nested functions (exactly how Task 1's `agent/src/factors/zoo/plutus/ut_bot.py` already does it — read that file for the proven pattern), with `key_value`/`atr_period` as local variables inside `compute()`, not module constants.

- [ ] **Step 1: Write the failing Heikin Ashi transform test**

Create `agent/tests/plutus_ext/test_heikin_ashi.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd agent && python -m pytest tests/plutus_ext/test_heikin_ashi.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.plutus_ext.heikin_ashi'`

- [ ] **Step 3: Implement the transform**

Create `agent/src/plutus_ext/heikin_ashi.py`:

```python
"""Heikin Ashi candle transform -- smooths OHLC to reduce noise/whipsaws.

Standard formula: each HA candle is derived from the current raw bar and the
PREVIOUS HA candle, so this is intentionally sequential/causal (ha_open[i]
depends on ha_open[i-1]), not something a single vectorized expression can
produce -- the loop below IS the correct implementation, not a missed
optimization.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def to_heikin_ashi(df: pd.DataFrame) -> pd.DataFrame:
    """Convert a raw OHLC DataFrame (open/high/low/close columns) to Heikin Ashi.

    Returns a new DataFrame with the same index and ha_open/ha_high/ha_low/
    ha_close columns. Raises ValueError on an empty frame.
    """
    if len(df) == 0:
        raise ValueError("need at least 1 bar")

    open_ = df["open"].to_numpy()
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    n = len(df)

    ha_close = (open_ + high + low + close) / 4.0
    ha_open = np.empty(n)
    ha_open[0] = (open_[0] + close[0]) / 2.0
    for i in range(1, n):
        ha_open[i] = (ha_open[i - 1] + ha_close[i - 1]) / 2.0

    ha_high = np.maximum(high, np.maximum(ha_open, ha_close))
    ha_low = np.minimum(low, np.minimum(ha_open, ha_close))

    return pd.DataFrame(
        {"ha_open": ha_open, "ha_high": ha_high, "ha_low": ha_low, "ha_close": ha_close},
        index=df.index,
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd agent && python -m pytest tests/plutus_ext/test_heikin_ashi.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add agent/src/plutus_ext/heikin_ashi.py agent/tests/plutus_ext/test_heikin_ashi.py
git commit -m "feat: add Heikin Ashi candle transform (hand-verified)"
```

- [ ] **Step 6: Write the failing Alpha Zoo wrapper test**

Create `agent/tests/factors/test_plutus_ut_bot_heikin_ashi_alpha.py`:

```python
"""Tests for the plutus_ut_bot_heikin_ashi Alpha Zoo entry -- verifies the
GLUE (HA transform + per-ticker UT Bot application), cross-checked against
directly calling the already-hand-verified to_heikin_ashi + ut_bot_signal
core functions -- not re-deriving hand-traced numbers."""
from __future__ import annotations

import pandas as pd

from src.factors.registry import AlphaMeta
from src.factors.zoo.plutus.ut_bot_heikin_ashi import __alpha_meta__, compute
from src.plutus_ext.heikin_ashi import to_heikin_ashi
from src.plutus_ext.ut_bot_core import ut_bot_signal


def _wide_panel(tickers_ohlc: dict[str, dict[str, list[float]]]) -> dict[str, pd.DataFrame]:
    n = len(next(iter(tickers_ohlc.values()))["close"])
    index = pd.bdate_range("2026-01-01", periods=n)
    return {
        field: pd.DataFrame({ticker: ohlc[field] for ticker, ohlc in tickers_ohlc.items()}, index=index)
        for field in ("open", "high", "low", "close")
    }


def test_alpha_meta_validates_against_registry_schema():
    AlphaMeta.model_validate(__alpha_meta__)


def test_compute_matches_ha_plus_core_signal_after_warmup():
    opens = [100, 102, 106, 104, 108, 105, 103, 107, 111, 109, 106, 110, 113, 108, 112]
    highs = [105, 108, 107, 110, 112, 109, 106, 111, 114, 112, 109, 113, 116, 111, 115]
    lows = [98, 101, 103, 103, 105, 102, 100, 104, 108, 106, 103, 107, 110, 105, 109]
    closes = [102, 106, 104, 109, 106, 103, 107, 108, 110, 107, 110, 112, 108, 110, 113]

    panel = _wide_panel(
        {
            "AAA": {"open": opens, "high": highs, "low": lows, "close": closes},
            "BBB": {
                "open": [v + 5 for v in opens],
                "high": [v + 5 for v in highs],
                "low": [v + 5 for v in lows],
                "close": [v + 5 for v in closes],
            },
        }
    )

    out = compute(panel)

    assert list(out.columns) == ["AAA", "BBB"]
    assert out.index.equals(panel["close"].index)
    for ticker in ("AAA", "BBB"):
        ticker_df = pd.DataFrame(
            {
                "open": panel["open"][ticker],
                "high": panel["high"][ticker],
                "low": panel["low"][ticker],
                "close": panel["close"][ticker],
            },
            index=panel["close"].index,
        )
        ha_df = to_heikin_ashi(ticker_df)
        ha_input = pd.DataFrame(
            {"high": ha_df["ha_high"], "low": ha_df["ha_low"], "close": ha_df["ha_close"]},
            index=ticker_df.index,
        )
        expected = ut_bot_signal(ha_input, key_value=2.0, atr_period=10)
        warm = expected["atr"].notna()
        assert out.loc[warm, ticker].tolist() == expected.loc[warm, "position"].astype(float).tolist()
        assert out.loc[~warm, ticker].isna().all()


def test_compute_skips_ticker_with_too_few_bars():
    panel = _wide_panel(
        {
            "SHORT": {
                "open": [100, 101, 99],
                "high": [101, 102, 100],
                "low": [99, 100, 98],
                "close": [100, 101, 99],
            }
        }
    )
    out = compute(panel)
    assert out["SHORT"].isna().all()
```

- [ ] **Step 7: Run test to verify it fails**

Run: `cd agent && python -m pytest tests/factors/test_plutus_ut_bot_heikin_ashi_alpha.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.factors.zoo.plutus.ut_bot_heikin_ashi'`

- [ ] **Step 8: Write the Alpha Zoo registration**

Read `agent/src/factors/zoo/plutus/ut_bot.py` first (Task 1's output) to match its proven nested-function pattern exactly. Create `agent/src/factors/zoo/plutus/ut_bot_heikin_ashi.py`:

```python
"""UT Bot ATR trailing-stop signal computed on Heikin-Ashi-smoothed candles.

Same trailing-stop algorithm as plutus_ut_bot (src.factors.zoo.plutus.ut_bot),
hand-verified at agent/tests/plutus_ext/test_ut_bot_core.py, but fed
Heikin-Ashi-transformed OHLC (agent/src/plutus_ext/heikin_ashi.py, hand-verified
at agent/tests/plutus_ext/test_heikin_ashi.py) instead of raw price data --
reduces whipsaws, matches a Heikin-Ashi charting style. Inlined here (not
imported) to satisfy the Alpha Zoo purity contract, same as plutus_ut_bot.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

ALPHA_ID = "plutus_ut_bot_heikin_ashi"

__alpha_meta__ = {
    "id": "plutus_ut_bot_heikin_ashi",
    "nickname": "UT Bot on Heikin Ashi",
    "theme": ["momentum"],
    "formula_latex": r"\text{position}_t = \text{UT Bot trailing-stop crossover on Heikin-Ashi OHLC}",
    "columns_required": ["open", "high", "low", "close"],
    "extras_required": [],
    "requires_sector": False,
    "universe": ["equity_us"],
    "frequency": ["1D"],
    "decay_horizon": 10,
    "min_warmup_bars": 10,
    "notes": (
        "key_value=2.0, atr_period=10 (defaults, same as plutus_ut_bot). Input "
        "OHLC is Heikin-Ashi-transformed before the trailing-stop algorithm "
        "runs. +1 long / -1 short / 0 flat once warmed up; NaN before the "
        "10-bar ATR window is satisfied."
    ),
}


def compute(panel: dict) -> pd.DataFrame:
    """Apply Heikin-Ashi UT Bot per-ticker across the wide panel."""

    def to_heikin_ashi_inner(df: pd.DataFrame) -> pd.DataFrame:
        open_arr = df["open"].to_numpy()
        high_arr = df["high"].to_numpy()
        low_arr = df["low"].to_numpy()
        close_arr = df["close"].to_numpy()
        n = len(df)

        ha_close = (open_arr + high_arr + low_arr + close_arr) / 4.0
        ha_open = np.empty(n)
        ha_open[0] = (open_arr[0] + close_arr[0]) / 2.0
        for i in range(1, n):
            ha_open[i] = (ha_open[i - 1] + ha_close[i - 1]) / 2.0

        ha_high = np.maximum(high_arr, np.maximum(ha_open, ha_close))
        ha_low = np.minimum(low_arr, np.minimum(ha_open, ha_close))

        return pd.DataFrame({"high": ha_high, "low": ha_low, "close": ha_close}, index=df.index)

    def compute_true_range(df: pd.DataFrame) -> pd.Series:
        high, low, close_col = df["high"], df["low"], df["close"]
        prev_close = close_col.shift(1)
        tr = pd.concat(
            [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
        ).max(axis=1)
        return tr

    def compute_atr(df: pd.DataFrame, period: int) -> pd.Series:
        tr = compute_true_range(df)
        return tr.rolling(window=period, min_periods=period).mean()

    def ut_bot_signal_inner(df: pd.DataFrame, key_value: float = 2.0, atr_period: int = 10) -> pd.DataFrame:
        if len(df) < atr_period:
            raise ValueError(f"need at least {atr_period} bars, got {len(df)}")

        atr = compute_atr(df, atr_period)
        n_loss = (key_value * atr).to_numpy()
        close_arr = df["close"].to_numpy()

        trailing_stop = np.full(len(df), np.nan)
        first_valid = atr_period - 1
        trailing_stop[first_valid] = close_arr[first_valid] - n_loss[first_valid]

        for i in range(first_valid + 1, len(df)):
            prev_stop = trailing_stop[i - 1]
            prev_close = close_arr[i - 1]
            cur_close = close_arr[i]
            cur_loss = n_loss[i]
            if cur_close > prev_stop and prev_close > prev_stop:
                trailing_stop[i] = max(prev_stop, cur_close - cur_loss)
            elif cur_close < prev_stop and prev_close < prev_stop:
                trailing_stop[i] = min(prev_stop, cur_close + cur_loss)
            elif cur_close > prev_stop:
                trailing_stop[i] = cur_close - cur_loss
            else:
                trailing_stop[i] = cur_close + cur_loss

        signal = np.full(len(df), None, dtype=object)
        for i in range(first_valid + 1, len(df)):
            prev_close, cur_close = close_arr[i - 1], close_arr[i]
            prev_stop, cur_stop = trailing_stop[i - 1], trailing_stop[i]
            if prev_close <= prev_stop and cur_close > cur_stop:
                signal[i] = "buy"
            elif prev_close >= prev_stop and cur_close < cur_stop:
                signal[i] = "sell"

        position = np.zeros(len(df), dtype=int)
        for i in range(first_valid + 1, len(df)):
            if signal[i] == "buy":
                position[i] = 1
            elif signal[i] == "sell":
                position[i] = -1
            else:
                position[i] = position[i - 1]

        out = df.copy()
        out["atr"] = atr
        out["trailing_stop"] = trailing_stop
        out["signal"] = pd.Series(signal, index=df.index, dtype=object)
        out["position"] = position
        return out

    key_value = 2.0
    atr_period = 10

    open_, high, low, close = panel["open"], panel["high"], panel["low"], panel["close"]
    out = pd.DataFrame(np.nan, index=close.index, columns=close.columns, dtype=float)
    for ticker in close.columns:
        ticker_df = pd.DataFrame(
            {
                "open": open_[ticker],
                "high": high[ticker],
                "low": low[ticker],
                "close": close[ticker],
            },
            index=close.index,
        )
        ha_df = to_heikin_ashi_inner(ticker_df)
        try:
            result = ut_bot_signal_inner(ha_df, key_value=key_value, atr_period=atr_period)
        except ValueError:
            continue  # too few bars for this ticker -- stays NaN
        warm = result["atr"].notna()
        out.loc[warm, ticker] = result.loc[warm, "position"].astype(float)
    return out
```

- [ ] **Step 9: Run test to verify it passes**

Run: `cd agent && python -m pytest tests/factors/test_plutus_ut_bot_heikin_ashi_alpha.py -v`
Expected: 3 passed

- [ ] **Step 10: Run the full factors suite to confirm no registry-wide regression**

Run: `cd agent && python -m pytest tests/factors/ -v`
Expected: all pass, including `test_alpha_purity.py` and `test_lookahead.py` picking up the new `plutus_ut_bot_heikin_ashi` alpha with no violation.

- [ ] **Step 11: Fix the count-drift this WILL cause (same class of bug as the earlier cross-cutting fix)**

Adding a 4th file to `agent/src/factors/zoo/plutus/` changes the true Alpha Zoo count from 463 to 464, and the `plutus` zoo's own count from 1 to 2. Run:
```
cd agent && python -m pytest tests/test_distribution_skill_manifest.py tests/test_readme_counts.py -v
```
This WILL fail (same mechanism documented earlier in this plan's progress ledger). Update `agent/SKILL.md`'s alpha count (463→464) and its `**plutus** (1 factors)` bullet (→ `(2 factors)`, and consider whether the description should mention both `ut_bot` and `ut_bot_heikin_ashi` or stay generic — use judgment, this is documentation, not a test-driven exact string), and every `462`/`463`-context alpha-count mention across the 5 READMEs, the same way the earlier fix in this branch's history did it (`git log --oneline | grep "sync skill"` to find that commit and follow the same pattern). Re-run the two test files above until they pass. Do NOT touch `test_governance.py::test_collect_key_package_versions_reflects_real_environment` (pre-existing, unrelated, environment-only).

- [ ] **Step 12: Commit**

```bash
git add agent/src/factors/zoo/plutus/ut_bot_heikin_ashi.py agent/tests/factors/test_plutus_ut_bot_heikin_ashi_alpha.py agent/SKILL.md README.md README_ar.md README_ja.md README_ko.md README_zh.md
git commit -m "feat: add UT Bot on Heikin Ashi as a second plutus Alpha Zoo entry"
```
(only add README files that actually needed a change)

### Task 9: Averaging-down analysis on the portfolio tool

**Files:**
- Modify: `agent/src/plutus_ext/portfolio.py`
- Modify: `agent/tests/plutus_ext/test_portfolio.py` (extend with new test cases per the Global Constraints — this is new coverage for new behavior, not editing an existing test to pass)

**Interfaces:**
- Modifies: `PortfolioContextTool.execute`'s output — each position row gains an `"averaging_down"` key: `None` if the position is not currently at a loss (or P&L can't be computed), else `{"new_avg_cost": float, "breakeven_move_pct_needed": float, "note": str}` describing the scenario of adding an equal number of shares (doubling the position) at the current price. Stated as fact, not a recommendation — matches the tool's existing "never a directive" framing.

- [ ] **Step 1: Write the failing test**

Add to `agent/tests/plutus_ext/test_portfolio.py` (append these two test functions — do not modify the three existing tests):

```python
def test_averaging_down_scenario_present_on_a_losing_position(monkeypatch):
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod,
        "get_positions",
        lambda profile_id: {
            "status": "ok",
            "positions": [{"symbol": "AAPL", "avg_cost": 100.0, "position": 10}],
        },
    )
    monkeypatch.setattr(
        portfolio_mod,
        "get_quote",
        lambda symbol, profile_id: {"status": "ok", "quote": {"last": 92.0, "close": 91.0}},
    )

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    row = result["positions"][0]
    # Hand-computed: new_avg_cost = (100.0 + 92.0) / 2 = 96.0
    # breakeven_move_pct_needed = (96.0 - 92.0) / 92.0 * 100 = 4.3478...%
    assert row["averaging_down"]["new_avg_cost"] == 96.0
    assert row["averaging_down"]["breakeven_move_pct_needed"] == pytest.approx(4.35, abs=0.01)


def test_averaging_down_absent_on_a_winning_position(monkeypatch):
    monkeypatch.setattr(portfolio_mod, "get_account", lambda profile_id: {"status": "ok", "summary": []})
    monkeypatch.setattr(
        portfolio_mod,
        "get_positions",
        lambda profile_id: {
            "status": "ok",
            "positions": [{"symbol": "MSFT", "avg_cost": 100.0, "position": 10}],
        },
    )
    monkeypatch.setattr(
        portfolio_mod,
        "get_quote",
        lambda symbol, profile_id: {"status": "ok", "quote": {"last": 110.0, "close": 109.0}},
    )

    tool = PortfolioContextTool()
    result = json.loads(tool.execute())

    row = result["positions"][0]
    assert row["averaging_down"] is None
```

Also add `import pytest` at the top of the file if it isn't already imported (check first — it's used for `pytest.approx` above).

- [ ] **Step 2: Run test to verify it fails**

Run: `cd agent && python -m pytest tests/plutus_ext/test_portfolio.py -v`
Expected: FAIL on the two new tests — `KeyError: 'averaging_down'`

- [ ] **Step 3: Implement**

In `agent/src/plutus_ext/portfolio.py`, modify the loop inside `PortfolioContextTool.execute` (currently lines 35-48) to compute and attach the averaging-down scenario. Replace:

```python
        rows: list[dict[str, Any]] = []
        for pos in positions.get("positions", []):
            symbol = pos.get("symbol")
            avg_cost = pos.get("avg_cost")
            price = None
            if symbol:
                quote = get_quote(symbol, profile_id)
                if quote.get("status") == "ok":
                    q = quote.get("quote", {})
                    price = q.get("last") or q.get("close")
            unrealized_pct = None
            if avg_cost and price:
                unrealized_pct = round((price - avg_cost) / avg_cost * 100, 2)
            rows.append({**pos, "current_price": price, "unrealized_pct": unrealized_pct})
```

with:

```python
        rows: list[dict[str, Any]] = []
        for pos in positions.get("positions", []):
            symbol = pos.get("symbol")
            avg_cost = pos.get("avg_cost")
            price = None
            if symbol:
                quote = get_quote(symbol, profile_id)
                if quote.get("status") == "ok":
                    q = quote.get("quote", {})
                    price = q.get("last") or q.get("close")
            unrealized_pct = None
            if avg_cost and price:
                unrealized_pct = round((price - avg_cost) / avg_cost * 100, 2)

            averaging_down = None
            if unrealized_pct is not None and unrealized_pct < 0:
                new_avg_cost = round((avg_cost + price) / 2, 2)
                breakeven_move_pct_needed = round((new_avg_cost - price) / price * 100, 2)
                averaging_down = {
                    "new_avg_cost": new_avg_cost,
                    "breakeven_move_pct_needed": breakeven_move_pct_needed,
                    "note": (
                        "if you added an equal number of shares (doubling this "
                        "position) at the current price"
                    ),
                }

            rows.append(
                {**pos, "current_price": price, "unrealized_pct": unrealized_pct, "averaging_down": averaging_down}
            )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd agent && python -m pytest tests/plutus_ext/test_portfolio.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add agent/src/plutus_ext/portfolio.py agent/tests/plutus_ext/test_portfolio.py
git commit -m "feat: add averaging-down scenario (facts only) to portfolio context tool"
```

### Task 10: Final full-suite regression check (repeat of Task 7, after Tasks 8-9)

- [ ] Run: `cd agent && python -m pytest -q`
- [ ] Expected: zero failures beyond the one pre-existing, unrelated `test_governance.py::test_collect_key_package_versions_reflects_real_environment` (environment-only, not caused by any commit on this branch).

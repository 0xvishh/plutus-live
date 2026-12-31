"""Read-only HTTP routes over the Plutus research tools.

Structural mirror of ``src.api.qveris_routes``: a module-level ``APIRouter``,
auth delegated to ``api_server.require_auth`` via ``_host()`` (avoids an
import cycle -- ``api_server`` imports this module, so this module cannot
import ``api_server`` back at load time), and Pydantic response models so
FastAPI emits real JSON instead of the JSON-encoded strings the underlying
``BaseTool.execute()`` methods return.

GET only. No broker writes, no order placement -- just an HTTP surface over
the read paths the agent already calls, for the Portfolio and Signal Scan UI
pages.

Note that ``PlutusMemoryTool`` itself is no longer ``is_readonly`` (it gained
the journal's ``record``/``mark_due`` write modes, which is what stops the
agent loop batching its calls in parallel onto one SQLite file). Only its
read modes are routed here; the journal is written by the agent during a
scan, never over HTTP.
"""

from __future__ import annotations

import json
import logging
import sys as _sys
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from src.plutus_ext import memory
from src.plutus_ext.memory import PlutusMemoryTool
from src.plutus_ext.portfolio import PortfolioContextTool, snapshot_from_payload
from src.plutus_ext.sector import SectorExposureTool

logger = logging.getLogger(__name__)

plutus_router = APIRouter()
_security = HTTPBearer(auto_error=False)


def _host():
    host = _sys.modules.get("api_server") or _sys.modules.get("agent.api_server")
    if host is None:
        raise RuntimeError("api_server module is not loaded")
    return host


async def _require_auth(
    request: Request,
    cred: HTTPAuthorizationCredentials | None = Security(_security),
) -> None:
    """Delegate read auth to api_server.require_auth."""
    await _host().require_auth(request, cred)


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class PlutusPortfolioResponse(BaseModel):
    """Positions with sign-aware unrealized P&L, or a clean empty state."""

    ok: bool
    account: Any = None
    positions: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


class PortfolioHistoryResponse(BaseModel):
    """Recorded portfolio-value snapshots, oldest first.

    An empty list is a valid, successful state -- it means no snapshot has
    been recorded yet, not that anything failed. Nothing here is back-filled
    or interpolated; see plutus_ext/memory.py's portfolio_snapshots table.
    """

    ok: bool
    snapshots: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


class SectorExposureResponse(BaseModel):
    """GICS sector grouping for candidate tickers, vs. currently-held ones."""

    ok: bool
    by_sector: dict[str, dict[str, Any]] = Field(default_factory=dict)
    unclassified: list[str] = Field(default_factory=list)
    error: str | None = None


class MemoryHitRateResponse(BaseModel):
    """A hit rate never travels alone.

    ``sample_count`` is always present, and ``caveat`` carries a
    plain-language warning whenever the sample is too thin for the rate to
    mean anything -- so a rate over 3 signals cannot be rendered like one over
    300. See memory.sample_caveat.
    """

    ok: bool
    sample_count: int = 0
    hit_rate: float | None = None
    caveat: str | None = None
    error: str | None = None


class MemoryAvoidListResponse(BaseModel):
    ok: bool
    avoid_list: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


class MemoryCalibrationResponse(BaseModel):
    ok: bool
    calibration_curve: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_tool_result(raw: str) -> dict[str, Any]:
    """Parse a BaseTool.execute() JSON string. Never raises -- a malformed
    payload degrades to a clean not-ok result instead of a 500."""
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {"ok": False, "error": "tool returned a non-JSON result"}
    return parsed if isinstance(parsed, dict) else {"ok": False, "error": "tool returned a non-object result"}


def _error_from_status_payload(payload: Any) -> str | None:
    """Pull a human-readable error out of a get_account/get_positions-style
    {"status": "error", "error": ...} dict, if there is one."""
    if isinstance(payload, dict):
        return payload.get("error") or payload.get("status")
    return None


# ---------------------------------------------------------------------------
# /plutus/portfolio
# ---------------------------------------------------------------------------


@plutus_router.get(
    "/plutus/portfolio",
    response_model=PlutusPortfolioResponse,
    dependencies=[Depends(_require_auth)],
)
async def get_plutus_portfolio(profile_id: str | None = Query(default=None)) -> PlutusPortfolioResponse:
    """Positions with sign-aware unrealized P&L and the averaging-down scenario.

    Backed by PortfolioContextTool. A disconnected/uncredentialed broker is a
    normal, typed ``ok: false`` response -- never a 500.
    """
    try:
        result = _parse_tool_result(PortfolioContextTool().execute(profile_id=profile_id))
    except Exception as exc:  # noqa: BLE001 - broker reads must never 500 this route.
        return PlutusPortfolioResponse(ok=False, error=str(exc))

    if not result.get("ok", False):
        error = (
            _error_from_status_payload(result.get("account"))
            or _error_from_status_payload(result.get("positions"))
            or "portfolio data is unavailable -- check the broker connection"
        )
        return PlutusPortfolioResponse(ok=False, error=error)

    _record_snapshot(result)

    return PlutusPortfolioResponse(
        ok=True,
        account=result.get("account"),
        positions=result.get("positions") or [],
    )


# ---------------------------------------------------------------------------
# /plutus/portfolio/history
# ---------------------------------------------------------------------------


def _record_snapshot(result: dict[str, Any]) -> None:
    """Persist today's portfolio value, if this read produced one.

    WHY HERE, and not on a timer: this codebase has no general-purpose daily
    task runner. The only scheduler is src/scheduled_research -- user-created
    jobs that dispatch an LLM agent prompt through the session runtime, off by
    default behind VIBE_TRADING_ENABLE_SCHEDULER. Hooking a numeric snapshot
    into that would mean fabricating a fake research job and paying for an
    agent turn to do a database write.

    So the read fills the curve. The real limitation this carries: history
    only accumulates on days the operator (or the agent) actually loads the
    portfolio -- gaps are days nobody looked, not days nothing happened. That
    is honest as an equity curve; it is not a substitute for a daily job, and
    a cron/scheduler hook should replace this when one exists.

    Failures are swallowed on purpose: /plutus/portfolio is a read-only route
    and an unwritable memory DB must not cost the operator their positions.
    """
    snapshot = snapshot_from_payload(result)
    if snapshot is None:
        return  # failed broker read -- never enters the curve. See snapshot_from_payload.
    try:
        conn = memory.connect(memory._default_db_path())
        try:
            memory.record_portfolio_snapshot(conn, **snapshot)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - recording is a side effect; the read still stands.
        logger.warning("could not record a portfolio snapshot", exc_info=True)


@plutus_router.get(
    "/plutus/portfolio/history",
    response_model=PortfolioHistoryResponse,
    dependencies=[Depends(_require_auth)],
)
async def get_plutus_portfolio_history(
    days: int | None = Query(default=None, ge=1, le=3650),
) -> PortfolioHistoryResponse:
    """Portfolio value over time, oldest first. Read-only.

    No history is a clean ``ok: true`` with an empty list -- the curve starts
    the first day a successful read is recorded.
    """
    try:
        conn = memory.connect(memory._default_db_path())
        try:
            snapshots = memory.portfolio_history(conn, days=days)
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - a missing/corrupt memory DB must never 500.
        return PortfolioHistoryResponse(ok=False, error=str(exc))
    return PortfolioHistoryResponse(ok=True, snapshots=snapshots)


# ---------------------------------------------------------------------------
# /plutus/sector-exposure
# ---------------------------------------------------------------------------


@plutus_router.get(
    "/plutus/sector-exposure",
    response_model=SectorExposureResponse,
    dependencies=[Depends(_require_auth)],
)
async def get_plutus_sector_exposure(
    candidate_tickers: list[str] = Query(default_factory=list),
    held_tickers: list[str] = Query(default_factory=list),
) -> SectorExposureResponse:
    """GICS sector classification/exposure. Backed by SectorExposureTool."""
    try:
        result = _parse_tool_result(
            SectorExposureTool().execute(candidate_tickers=candidate_tickers, held_tickers=held_tickers)
        )
    except Exception as exc:  # noqa: BLE001
        return SectorExposureResponse(ok=False, error=str(exc))

    if not result.get("ok", False):
        return SectorExposureResponse(ok=False, error=result.get("error") or "sector exposure lookup failed")

    return SectorExposureResponse(
        ok=True,
        by_sector=result.get("by_sector") or {},
        unclassified=result.get("unclassified") or [],
    )


# ---------------------------------------------------------------------------
# /plutus/memory/* -- three sub-paths rather than one mode-switch endpoint.
#
# qveris_routes.py names each endpoint after what it returns (/config,
# /status) rather than folding both behind one endpoint with a switch param.
# The three PlutusMemoryTool modes are just as distinct in shape (a scalar
# hit rate vs. a flagged-ticker list vs. a binned curve) and in required
# params (hit_rate needs setup_type; the other two don't), so the same
# per-purpose-endpoint style reads better here too -- and it's what shows up
# cleanly in OpenAPI docs instead of one endpoint with a runtime-dependent
# response shape.
# ---------------------------------------------------------------------------


def _memory_tool_result(mode: str, horizon_days: int, **kwargs: Any) -> dict[str, Any]:
    try:
        return _parse_tool_result(PlutusMemoryTool().execute(mode=mode, horizon_days=horizon_days, **kwargs))
    except Exception as exc:  # noqa: BLE001 - a missing/corrupt memory DB must never 500 this route.
        return {"ok": False, "error": str(exc)}


@plutus_router.get(
    "/plutus/memory/hit-rate",
    response_model=MemoryHitRateResponse,
    dependencies=[Depends(_require_auth)],
)
async def get_plutus_memory_hit_rate(
    setup_type: str = Query(...),
    horizon_days: int = Query(...),
    ticker: str | None = Query(default=None),
    sector: str | None = Query(default=None),
) -> MemoryHitRateResponse:
    """Historical hit rate for a setup type. A fresh/missing memory DB
    returns sample_count=0, hit_rate=None -- not an error."""
    result = _memory_tool_result(
        "hit_rate", horizon_days, setup_type=setup_type, ticker=ticker, sector=sector
    )
    if not result.get("ok", False):
        return MemoryHitRateResponse(ok=False, error=result.get("error"))
    return MemoryHitRateResponse(
        ok=True,
        sample_count=result.get("sample_count", 0),
        hit_rate=result.get("hit_rate"),
        caveat=result.get("caveat"),
    )


class OpenSignalsResponse(BaseModel):
    ok: bool
    signals: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


@plutus_router.get(
    "/plutus/memory/open-signals",
    response_model=OpenSignalsResponse,
    dependencies=[Depends(_require_auth)],
)
async def get_plutus_memory_open_signals(limit: int = Query(default=200)) -> OpenSignalsResponse:
    """Calls already journalled whose horizons have not all settled.

    Without this the Journal page had nothing to show until the first outcome
    landed, so a day's real work looked like an empty journal.
    """
    try:
        conn = memory.connect(memory._default_db_path())
        try:
            return OpenSignalsResponse(ok=True, signals=memory.open_signals(conn, limit=limit))
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - a missing DB must not 500 this route.
        return OpenSignalsResponse(ok=False, error=str(exc))


@plutus_router.get(
    "/plutus/memory/avoid-list",
    response_model=MemoryAvoidListResponse,
    dependencies=[Depends(_require_auth)],
)
async def get_plutus_memory_avoid_list(horizon_days: int = Query(...)) -> MemoryAvoidListResponse:
    """Tickers/setups with a poor forward hit rate. Empty on a fresh DB."""
    result = _memory_tool_result("avoid_list", horizon_days)
    if not result.get("ok", False):
        return MemoryAvoidListResponse(ok=False, error=result.get("error"))
    return MemoryAvoidListResponse(ok=True, avoid_list=result.get("avoid_list") or [])


@plutus_router.get(
    "/plutus/memory/calibration",
    response_model=MemoryCalibrationResponse,
    dependencies=[Depends(_require_auth)],
)
async def get_plutus_memory_calibration(horizon_days: int = Query(...)) -> MemoryCalibrationResponse:
    """Predicted conviction vs. realized win rate, binned. Empty bins on a
    fresh DB, not an error."""
    result = _memory_tool_result("calibration", horizon_days)
    if not result.get("ok", False):
        return MemoryCalibrationResponse(ok=False, error=result.get("error"))
    return MemoryCalibrationResponse(ok=True, calibration_curve=result.get("calibration_curve") or [])

"""Every Plutus tool must tolerate the loop's framework kwargs.

The agent loop calls `tool.execute(**args, run_dir=...)`. Built-in tools all
declare `execute(self, **kwargs)` for exactly this reason. Three Plutus tools
declared narrow signatures instead, so in production every call raised
TypeError before the tool body ran — the Signal Scan died 22 steps in with
`SectorExposureTool.execute() got an unexpected keyword argument 'run_dir'`.

This pins the contract for all of them, including the ones that were already
correct, so the next tool added here cannot reintroduce it.
"""
from __future__ import annotations

import inspect
import json

import pytest

from src.plutus_ext.portfolio import PortfolioContextTool
from src.plutus_ext.psychology import BiasCheckTool
from src.plutus_ext.sector import SectorExposureTool
from src.plutus_ext.memory import PlutusMemoryTool

# Minimum viable arguments per tool, so execute() reaches its own body.
CASES = [
    (SectorExposureTool, {"candidate_tickers": ["AAPL"]}),
    (BiasCheckTool, {"recent_move_pct": 2.0}),
    (PlutusMemoryTool, {"mode": "avoid_list", "horizon_days": 5}),
]


@pytest.mark.parametrize("tool_cls,args", CASES, ids=lambda v: getattr(v, "__name__", ""))
def test_execute_tolerates_run_dir(tool_cls, args, tmp_path):
    """The loop passes run_dir to every tool; none may reject it."""
    result = tool_cls().execute(**args, run_dir=str(tmp_path))
    # Must return the tool's own JSON payload, not raise TypeError.
    assert json.loads(result) is not None


@pytest.mark.parametrize(
    "tool_cls",
    [PortfolioContextTool, SectorExposureTool, BiasCheckTool, PlutusMemoryTool],
    ids=lambda c: c.__name__,
)
def test_execute_declares_a_kwargs_catch_all(tool_cls):
    """Structural guard: the signature itself must absorb unknown keywords.

    Stronger than the call test above, which only proves `run_dir` works.
    The loop is free to add another framework argument tomorrow.
    """
    params = inspect.signature(tool_cls.execute).parameters.values()
    assert any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params), (
        f"{tool_cls.__name__}.execute() has no **kwargs; a framework argument "
        "will raise TypeError before the tool body runs"
    )


def test_portfolio_reports_a_missing_broker_instead_of_raising(monkeypatch):
    """No broker connected is the normal state here, not a crash.

    The connector raises IBKRConnectionError when TWS is not listening. If
    that propagates, the agent's whole turn dies — even though the Signal
    Scan playbook explicitly handles "no holdings" by skipping two sections.
    The tool must hand back the failure as data so the turn survives.
    """
    from src.plutus_ext import portfolio as portfolio_mod

    def boom(*_a, **_k):
        raise RuntimeError("No TWS / IB Gateway socket is listening at 127.0.0.1:7497.")

    monkeypatch.setattr(portfolio_mod, "get_account", boom)

    payload = json.loads(PortfolioContextTool().execute(run_dir="/tmp"))

    assert payload["ok"] is False
    assert payload["positions"] == []
    # The reason must survive — a silent empty book is worse than an error.
    assert "TWS" in payload["error"]

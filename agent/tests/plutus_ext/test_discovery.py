"""Confirms all four new tools and both new alphas are simultaneously
discoverable via this codebase's real auto-discovery mechanisms -- each
was tested in isolation by its own task, but nothing pinned that they
all register together without colliding or masking each other."""
from __future__ import annotations

from src.factors.registry import Registry
from src.tools import build_registry


def test_all_plutus_tools_are_discoverable_together():
    registry = build_registry()
    for name in ("sector_exposure", "portfolio_context", "trading_bias_check", "vish_journal"):
        assert name in registry, f"{name} not registered"


def test_all_plutus_alphas_are_discoverable_together():
    registry = Registry()
    alpha_ids = registry.list()
    assert "plutus_ut_bot" in alpha_ids
    assert "plutus_ut_bot_heikin_ashi" in alpha_ids

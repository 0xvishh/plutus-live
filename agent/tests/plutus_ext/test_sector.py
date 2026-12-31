"""Tests for the GICS sector-exposure tool -- informational grouping only."""
from __future__ import annotations

import json
import time

from src.plutus_ext import sector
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


def test_held_only_sector_still_appears_with_no_candidates():
    """A sector with zero current candidates but heavy concentration in
    holdings must not be invisible -- that's exactly the concentration-risk
    case this tool exists to surface."""
    tool = SectorExposureTool()
    result = json.loads(
        tool.execute(candidate_tickers=["AAPL"], held_tickers=["JPM", "BAC"])
    )
    assert result["by_sector"]["Financials"] == {"candidates": [], "held_count": 2}
    assert result["by_sector"]["Information Technology"]["candidates"] == ["AAPL"]
    assert result["by_sector"]["Information Technology"]["held_count"] == 0


# --- S&P 500 GICS fetch/cache: sector_for's new fallback behaviour --------
# The autouse fixture in conftest.py already keeps these tests off the
# network and off the real ~/.vibe-trading cache; each test below layers its
# own monkeypatch on top for the specific scenario under test.


def test_sector_for_uses_fetched_sp500_mapping_when_present(monkeypatch):
    monkeypatch.setattr(sector, "_fetch_sp500_gics_sectors", lambda: {"ZZZZ_UNKNOWN": "Utilities"})
    assert sector.sector_for("ZZZZ_UNKNOWN") == "Utilities"


def test_sector_for_prefers_fetched_mapping_over_static_dict_on_overlap(monkeypatch):
    # Static dict says AAPL -> Information Technology; the fetched mapping
    # must win when both have an entry for the same ticker.
    monkeypatch.setattr(sector, "_fetch_sp500_gics_sectors", lambda: {"AAPL": "Reclassified Sector"})
    assert sector.sector_for("AAPL") == "Reclassified Sector"


def test_sector_for_falls_back_to_static_dict_when_fetch_returns_empty(monkeypatch):
    monkeypatch.setattr(sector, "_fetch_sp500_gics_sectors", lambda: {})
    assert sector.sector_for("JPM") == "Financials"
    assert sector.sector_for("ZZZZ_UNKNOWN") is None


def test_get_sp500_sectors_reads_fresh_cache_without_fetching(monkeypatch, tmp_path):
    cache_path = tmp_path / "sp500_gics_sectors.json"
    cache_path.write_text(
        json.dumps({"fetched_at": time.time(), "sectors": {"FAKE": "Fake Sector"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(sector, "_sp500_gics_cache_path", lambda: cache_path)

    def _boom():
        raise AssertionError("must not fetch when a fresh cache exists")

    monkeypatch.setattr(sector, "_fetch_sp500_gics_sectors", _boom)
    assert sector.sector_for("FAKE") == "Fake Sector"


def test_get_sp500_sectors_refetches_when_cache_is_stale(monkeypatch, tmp_path):
    cache_path = tmp_path / "sp500_gics_sectors.json"
    stale_ts = time.time() - (sector._SP500_GICS_CACHE_TTL_SECONDS + 3600)  # just past the TTL
    cache_path.write_text(
        json.dumps({"fetched_at": stale_ts, "sectors": {"FAKE": "Stale Sector"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(sector, "_sp500_gics_cache_path", lambda: cache_path)
    monkeypatch.setattr(sector, "_fetch_sp500_gics_sectors", lambda: {"FAKE": "Fresh Sector"})
    assert sector.sector_for("FAKE") == "Fresh Sector"


def test_get_sp500_sectors_writes_cache_after_a_fetch(monkeypatch, tmp_path):
    cache_path = tmp_path / "sp500_gics_sectors.json"
    monkeypatch.setattr(sector, "_sp500_gics_cache_path", lambda: cache_path)
    monkeypatch.setattr(sector, "_fetch_sp500_gics_sectors", lambda: {"FAKE": "Fresh Sector"})

    assert sector.sector_for("FAKE") == "Fresh Sector"

    assert cache_path.exists()
    blob = json.loads(cache_path.read_text(encoding="utf-8"))
    assert blob["sectors"]["FAKE"] == "Fresh Sector"

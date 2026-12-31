"""Test isolation for ``agent/tests/plutus_ext/``.

``sector.py`` fetches S&P 500 GICS data from Wikipedia, cached to disk (see
``src/plutus_ext/sector.py``). Unlike ``agent/tests/factors/`` (network killed
globally via ``pytest-socket``), this directory has no socket-disabling
fixture -- so left unpatched, the very first call to ``sector_for`` in this
suite would try a real Wikipedia fetch and/or read whatever happens to sit at
the real ``~/.vibe-trading/cache`` path on the machine running the tests.

Default every test here to the "no cache, fetch fails" path so the suite
never touches the network or the real cache file. Tests that want to exercise
the actual fetch/cache behaviour override these with their own
``monkeypatch.setattr`` calls (layered on top of this fixture, since both use
the same function-scoped ``monkeypatch`` fixture).
"""

from __future__ import annotations

import pytest

from src.plutus_ext import sector


@pytest.fixture(autouse=True)
def _no_network_sp500_sectors(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(sector, "_fetch_sp500_gics_sectors", lambda: {})
    monkeypatch.setattr(sector, "_sp500_gics_cache_path", lambda: tmp_path / "sp500_gics_sectors.json")

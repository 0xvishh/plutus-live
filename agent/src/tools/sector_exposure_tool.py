"""Discovery shim -- src/tools/ is pkgutil-scanned; real logic lives in
src.plutus_ext.sector (see agent/src/tools/__init__.py:1-9)."""

from src.plutus_ext.sector import SectorExposureTool

__all__ = ["SectorExposureTool"]

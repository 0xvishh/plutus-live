"""Discovery shim -- src/tools/ is pkgutil-scanned; real logic lives in
src.plutus_ext.vish_scan (see agent/src/tools/__init__.py:1-9)."""

from src.plutus_ext.vish_scan import VishScanTool

__all__ = ["VishScanTool"]

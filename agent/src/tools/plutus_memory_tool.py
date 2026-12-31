"""Discovery shim -- src/tools/ is pkgutil-scanned; real logic lives in
src.plutus_ext.memory (see agent/src/tools/__init__.py:1-9)."""

from src.plutus_ext.memory import PlutusMemoryTool

__all__ = ["PlutusMemoryTool"]

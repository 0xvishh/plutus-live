"""BaseTool + ToolRegistry: tool infrastructure."""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)
from typing import Any, Dict, List, Optional


class BaseTool(ABC):
    """Tool base class.

    Attributes:
        name: Unique tool identifier.
        description: Tool description shown to the LLM.
        parameters: Parameter definition in JSON Schema format.
        repeatable: Whether the tool may be called more than once.
    """

    name: str = ""
    description: str = ""
    parameters: Dict[str, Any] = {}
    repeatable: bool = False
    is_readonly: bool = True

    @classmethod
    def check_available(cls) -> bool:
        """Check if this tool's dependencies are met.

        Override in subclasses to check for API keys, packages, etc.
        Tools that return False are excluded from the registry.
        """
        return True

    @abstractmethod
    def execute(self, **kwargs: Any) -> str:
        """Execute the tool and return a JSON string."""

    def to_openai_schema(self) -> Dict[str, Any]:
        """Convert to OpenAI function calling format."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters or {"type": "object", "properties": {}, "required": []},
            },
        }


# The registry never agreed on what to call a symbol: `get_financial_statements`
# and `get_research_reports` want `code`, `get_options_chain` and
# `get_sec_filings` want `ticker`, `etf_holdings` and `orderbook_depth` want
# `symbol`. A model that guesses wrong gets "code must be a non-empty symbol
# string" and no hint of the right spelling -- and then fills the gap from
# memory. Asked about Adobe, one run lost `get_financial_statements` exactly
# this way and reported a close of 366.11 against a real 276.03.
#
# Applied HERE rather than only in `run_tool`, so it covers the always-on tools
# the model calls by name as well as the tail behind `find_tools`.
_SYMBOL_ALIASES = (("code", "symbol", "ticker"), ("codes", "symbols", "tickers"))


def rename_symbol_aliases(tool: Any, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Spell the symbol argument the way THIS tool declares it."""
    properties = (getattr(tool, "parameters", None) or {}).get("properties") or {}
    if not properties:
        return arguments
    renamed = dict(arguments)
    for group in _SYMBOL_ALIASES:
        declared = [name for name in group if name in properties]
        if len(declared) != 1 or declared[0] in renamed:
            continue
        supplied = next(
            (name for name in group if name in renamed and renamed[name] is not None),
            None,
        )
        if supplied:
            renamed[declared[0]] = renamed.pop(supplied)
    return renamed


class ToolRegistry:
    """Tool registry."""

    def __init__(self) -> None:
        self._tools: Dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        """Register a tool."""
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[BaseTool]:
        """Retrieve a tool by name."""
        return self._tools.get(name)

    def get_definitions(self) -> List[Dict[str, Any]]:
        """Return all tools in OpenAI function calling format."""
        return [t.to_openai_schema() for t in self._tools.values()]

    def execute(self, name: str, params: Dict[str, Any]) -> str:
        """Execute a tool and guarantee a valid JSON return value."""
        tool = self._tools.get(name)
        if not tool:
            return json.dumps({"status": "error", "error": f"Tool '{name}' not found"}, ensure_ascii=False)
        try:
            return tool.execute(**rename_symbol_aliases(tool, params))
        except Exception as exc:
            logger.exception("Tool %s failed", name)
            return json.dumps({
                "status": "error", "tool": name,
                "error": str(exc),
            }, ensure_ascii=False)

    @property
    def tool_names(self) -> List[str]:
        return list(self._tools.keys())

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: str) -> bool:
        return name in self._tools

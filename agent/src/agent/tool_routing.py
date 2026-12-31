"""Ship a small tool surface to the model, keep every tool executable.

The measured problem: 100 registered tools serialize to ~119k characters of
JSON schema (~29.8k tokens) and that block was attached to EVERY call. The
system prompt is ~12k tokens, so tool schemas were 71% of the base cost of
every LLM call, and a research turn makes 10-15 of them -- 400k-600k input
tokens per turn, against 3-6k of output. Most of those schemas are for tools
the turn never touches.

The fix is progressive disclosure, the same shape `load_skill` already uses
for skill docs: advertise a small always-on set, and let the model pull any
other tool's full schema on demand with `find_tools`, then execute it with
`run_tool`.

The security-critical part is what this does NOT do. It never builds a second
registry. Live-broker tools are wrapped at registration time with the mandate
gate and kill switch (src/live/registry.py), so a parallel "full" registry
assembled to back `run_tool` would hand the model an ungated path to exactly
the tools that most need the gate. Instead there is one registry -- fully
built, fully wrapped -- and this module only decides which of its schemas are
*advertised*. Hiding a schema hides it from the model's attention, not from
the gate: `run_tool` resolves through the same registry object and gets the
same wrapped instance the model would have called directly.
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

from src.agent.tools import BaseTool, rename_symbol_aliases

if TYPE_CHECKING:
    from src.agent.tools import ToolRegistry

logger = logging.getLogger(__name__)

# Tools a research turn reaches for often enough that paying for their schema
# every call is cheaper than a discovery round-trip. Everything else is one
# `find_tools` call away.
#
# Keep this list SHORT. Each addition is a permanent per-call tax; the whole
# point of the module is that the tail is not worth its schema.
ALWAYS_ON: frozenset[str] = frozenset(
    {
        # The strategy and the price data it runs on. `vish_scan` covers a
        # whole index in one call and is the answer to any screen-shaped
        # request; `vish_signal` stays for a handful of named tickers.
        "vish_scan",
        "vish_signal",
        "get_market_data",
        "technical_indicators",
        "search_symbol",
        # What a call gets checked against before it is made.
        "portfolio_context",
        "sector_exposure",
        "trading_bias_check",
        "vish_journal",
        # Context the model asks for in most turns.
        "get_stock_profile",
        "get_stock_news",
        "web_search",
        # Output and working memory.
        "make_chart",
        "remember",
        "load_skill",
        "read_file",
        "write_file",
    }
)

# The meta-tools themselves; always advertised or the tail is unreachable.
_META_TOOL_NAMES = frozenset({"find_tools", "run_tool"})

# Cap on schemas returned by one find_tools call. A search that dumps thirty
# schemas back into the transcript has reproduced the problem it exists to
# solve, one turn later.
_MAX_MATCHES = 6


def exposed_definitions(registry: "ToolRegistry") -> list[dict[str, Any]]:
    """The tool schemas to advertise: always-on set + meta-tools.

    Order follows the registry so the serialized block stays byte-stable
    across calls -- a shuffled tool array is a different prompt prefix, and a
    different prefix cannot hit the provider's context cache.
    """
    advertised = ALWAYS_ON | _META_TOOL_NAMES
    return [
        definition
        for definition in registry.get_definitions()
        if _definition_name(definition) in advertised
    ]


def _accepts_run_dir(tool: Any) -> bool:
    """Whether a tool's execute() would accept a run_dir keyword.

    Tools vary: most absorb extras through **kwargs, a few name run_dir
    explicitly, and a few would raise on it. Passing it blindly turns a
    working call into a TypeError, so it is only forwarded where it fits.
    """
    import inspect

    try:
        signature = inspect.signature(tool.execute)
    except (TypeError, ValueError):
        return False
    parameters = signature.parameters
    if "run_dir" in parameters:
        return True
    return any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values())


def _definition_name(definition: dict[str, Any]) -> str:
    function = definition.get("function")
    if isinstance(function, dict):
        return str(function.get("name", ""))
    return str(definition.get("name", ""))


def _score(query: str, name: str, description: str) -> int:
    """Keyword overlap. Deliberately not embeddings: this runs on every
    discovery call, and a substring match over 100 short strings is instant
    and needs no model, no index, and no network."""
    terms = [term for term in query.lower().replace("_", " ").split() if len(term) > 2]
    if not terms:
        return 0
    haystack_name = name.lower().replace("_", " ")
    haystack_desc = description.lower()
    score = 0
    for term in terms:
        if term in haystack_name:
            score += 10  # a name match is a much stronger signal than prose
        if term in haystack_desc:
            score += 1
    return score


class FindToolsTool(BaseTool):
    """Progressive disclosure for the tool tail."""

    name = "find_tools"
    description = (
        "Search every tool available to you -- including the ones not listed "
        "in your current tool set -- and get their full parameter schemas "
        "back. Use it whenever a task needs a capability you cannot see: "
        "options pricing, SEC filings, institutional holdings, backtests, "
        "swarms, broker reads, skills management, and much else are all "
        "registered and callable, just not advertised on every turn to keep "
        "the context small. Search first, then execute what you find with "
        "`run_tool`. If a search comes back empty, say the capability is "
        "unavailable -- never substitute a different tool's output for it."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": (
                    "What you need to do, in plain words -- e.g. 'price an "
                    "option', 'insider holdings', 'run a backtest'."
                ),
            },
            "limit": {
                "type": "integer",
                "description": f"Maximum schemas to return (default 4, max {_MAX_MATCHES}).",
            },
        },
        "required": ["query"],
    }
    is_readonly = True

    def __init__(self, registry: "ToolRegistry | None" = None) -> None:
        self._registry = registry

    def execute(self, query: str, limit: int = 4, **_kwargs: Any) -> str:
        if self._registry is None:  # pragma: no cover - registration always injects
            return json.dumps({"ok": False, "error": "tool registry unavailable"})
        limit = max(1, min(int(limit or 4), _MAX_MATCHES))

        ranked = []
        for definition in self._registry.get_definitions():
            name = _definition_name(definition)
            if name in _META_TOOL_NAMES:
                continue
            function = definition.get("function", definition)
            score = _score(query, name, str(function.get("description", "")))
            if score:
                ranked.append((score, name, function))
        ranked.sort(key=lambda row: (-row[0], row[1]))

        if not ranked:
            return json.dumps(
                {
                    "ok": True,
                    "query": query,
                    "matches": [],
                    "note": (
                        "No tool matches that. The capability does not exist here -- "
                        "say so rather than approximating it with another tool."
                    ),
                }
            )

        matches = [
            {
                "name": name,
                "description": function.get("description", ""),
                "parameters": function.get("parameters", {}),
                # Already advertised: callable directly, no run_tool needed.
                "callable_directly": name in ALWAYS_ON,
            }
            for _, name, function in ranked[:limit]
        ]
        return json.dumps(
            {
                "ok": True,
                "query": query,
                "matches": matches,
                "also_matched": [name for _, name, _ in ranked[limit:]][:10],
                "how_to_call": (
                    "Execute any of these with run_tool(name=..., arguments={...}) "
                    "using the parameters schema shown."
                ),
            },
            ensure_ascii=False,
        )


class RunToolTool(BaseTool):
    """Execute any registered tool by name, through the real registry."""

    name = "run_tool"
    description = (
        "Execute a tool you discovered with `find_tools`, by name, passing its "
        "arguments as an object. The tool runs exactly as it would if it had "
        "been in your tool set -- same implementation, same permission gates. "
        "Call `find_tools` first to get the parameter schema; guessing "
        "arguments wastes a turn."
    )
    parameters = {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Tool name from find_tools."},
            "arguments": {
                "type": "object",
                "description": "Arguments object matching that tool's parameters schema.",
            },
        },
        "required": ["name"],
    }
    # A dispatcher is only as read-only as its target, and the target is not
    # known until the call arrives. Declaring False makes the loop serialize
    # these rather than batching a hidden write alongside other calls.
    is_readonly = False

    def __init__(self, registry: "ToolRegistry | None" = None) -> None:
        self._registry = registry

    def execute(self, name: str, arguments: dict[str, Any] | None = None, **_kwargs: Any) -> str:
        if self._registry is None:  # pragma: no cover - registration always injects
            return json.dumps({"ok": False, "error": "tool registry unavailable"})
        if name in _META_TOOL_NAMES:
            return json.dumps(
                {"ok": False, "error": f"{name} cannot be invoked through run_tool"}
            )

        tool = self._registry.get(name)
        if tool is None:
            # Absent means absent: not registered, or excluded by policy (shell
            # tools on a networked server, an unauthorized live broker). Both
            # are refusals, and neither is routed around.
            return json.dumps(
                {
                    "ok": False,
                    "error": f"no tool named {name!r} is available",
                    "hint": "call find_tools to see what exists",
                }
            )

        # Vertex/Gemini serializes a bare `{"type": "object"}` property as a
        # JSON STRING more often than not, and this branch used to bury that
        # payload in a {"value": ...} bag no tool has a parameter for -- so the
        # target ran with NO arguments at all. That is why
        # `get_financial_statements` failed on essentially every run with
        # "code must be a non-empty symbol string": the model passed the code,
        # and the dispatcher dropped it. Every tool behind `find_tools` reaches
        # the model only through here, so one line severed the whole tail.
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                arguments = None
        if not isinstance(arguments, dict):
            # An unusable payload is an error WITH the schema, never a silent
            # empty call: the model can fix the former and cannot see the latter.
            return json.dumps(
                {
                    "ok": False,
                    "error": (
                        f"{name} needs an arguments object; got "
                        f"{type(arguments).__name__}"
                    ),
                    "parameters": getattr(tool, "parameters", {}),
                }
            )

        arguments = rename_symbol_aliases(tool, arguments)

        # The loop injects run_dir into the arguments of the call it sees --
        # which is this dispatcher, so it arrives as a sibling of `name` and
        # lands in **_kwargs. Forward it, or a tail tool that writes into the
        # run directory (backtest among them) runs without one.
        run_dir = _kwargs.get("run_dir")
        if run_dir and "run_dir" not in arguments and _accepts_run_dir(tool):
            arguments = {**arguments, "run_dir": run_dir}

        try:
            return tool.execute(**arguments)
        except TypeError as exc:
            # Wrong/missing arguments: recoverable, and the model needs the
            # schema back to fix it rather than a bare traceback.
            return json.dumps(
                {
                    "ok": False,
                    "error": f"{name} rejected those arguments: {exc}",
                    "parameters": getattr(tool, "parameters", {}),
                }
            )
        except Exception as exc:  # noqa: BLE001 - a tool failure is a fact, not a crash
            logger.warning("run_tool(%s) failed", name, exc_info=True)
            return json.dumps({"ok": False, "error": f"{name} failed: {exc}"})

"""Routing must shrink what the model SEES without shrinking what it can DO.

Two failure modes matter here and they pull in opposite directions:

  * Advertising everything again -- the 30k-token bill this exists to cut.
  * Making the tail unreachable, or reachable through an ungated back door.

The second is the dangerous one. Live-broker tools are wrapped with the
mandate gate and kill switch at registration, so a run_tool that resolved
names against its own freshly-built registry would hand the model unwrapped
instances of exactly the tools that most need wrapping. These tests pin that
run_tool dispatches through the registry it was given.
"""

from __future__ import annotations

import json

import pytest

from src.agent.tool_routing import (
    ALWAYS_ON,
    FindToolsTool,
    RunToolTool,
    exposed_definitions,
)
from src.agent.tools import BaseTool, ToolRegistry


class _Spy(BaseTool):
    """Stands in for a gated tool: records that THIS instance ran."""

    name = "spy_tool"
    description = "A hidden tool used to prove dispatch reaches the real instance."
    parameters = {"type": "object", "properties": {"x": {"type": "integer"}}}
    is_readonly = True

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def execute(self, **kwargs) -> str:
        self.calls.append(kwargs)
        return json.dumps({"ok": True, "saw": kwargs})


class _Strict(BaseTool):
    name = "strict_tool"
    description = "Rejects unexpected arguments so the TypeError path is reachable."
    parameters = {"type": "object", "properties": {"needed": {"type": "string"}}, "required": ["needed"]}
    is_readonly = True

    def execute(self, needed: str) -> str:
        return json.dumps({"ok": True, "needed": needed})


@pytest.fixture
def registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(_Spy())
    reg.register(_Strict())
    reg.register(FindToolsTool(registry=reg))
    reg.register(RunToolTool(registry=reg))
    return reg


def test_advertised_surface_is_far_smaller_than_the_full_registry():
    from src.tools import build_registry

    real = build_registry()
    full, routed = real.get_definitions(), exposed_definitions(real)
    assert len(routed) < len(full) / 3, "routing is not actually cutting the surface"
    # The saving is the whole point, so assert on bytes, not just count.
    assert len(json.dumps(routed)) < len(json.dumps(full)) / 3


def test_meta_tools_are_always_advertised(registry):
    names = {d["function"]["name"] for d in exposed_definitions(registry)}
    assert {"find_tools", "run_tool"} <= names, "the tail would be unreachable"


def test_advertised_order_follows_the_registry(registry):
    """A shuffled tool array is a different prompt prefix, and a different
    prefix cannot hit the provider's context cache."""
    first = [d["function"]["name"] for d in exposed_definitions(registry)]
    second = [d["function"]["name"] for d in exposed_definitions(registry)]
    assert first == second
    registry_order = [d["function"]["name"] for d in registry.get_definitions()]
    assert first == [name for name in registry_order if name in first]


def test_run_tool_dispatches_through_the_given_registry_instance(registry):
    """The security-critical property: the instance that runs is the one the
    registry holds -- wrappers, gates and all -- not a fresh unwrapped copy."""
    spy = registry.get("spy_tool")
    result = json.loads(registry.get("run_tool").execute(name="spy_tool", arguments={"x": 7}))
    assert result["ok"] is True
    assert spy.calls == [{"x": 7}], "run_tool did not reach the registry's own instance"


def test_run_tool_refuses_a_tool_the_registry_does_not_hold(registry):
    """Absence covers both 'never registered' and 'excluded by policy' (shell
    tools on a server, an unauthorized live broker). Neither is routed around."""
    result = json.loads(registry.get("run_tool").execute(name="trading_place_order", arguments={}))
    assert result["ok"] is False
    assert "no tool named" in result["error"]


def test_run_tool_cannot_invoke_itself_or_find_tools(registry):
    for name in ("run_tool", "find_tools"):
        result = json.loads(registry.get("run_tool").execute(name=name, arguments={}))
        assert result["ok"] is False


def test_bad_arguments_come_back_with_the_schema_not_a_traceback(registry):
    result = json.loads(registry.get("run_tool").execute(name="strict_tool", arguments={"wrong": 1}))
    assert result["ok"] is False
    assert "parameters" in result, "the model needs the schema to correct itself"
    assert result["parameters"]["required"] == ["needed"]


def test_find_tools_returns_full_schemas_for_hidden_tools(registry):
    result = json.loads(registry.get("find_tools").execute(query="hidden tool prove dispatch"))
    assert result["matches"], "discovery found nothing for a matching query"
    match = next(m for m in result["matches"] if m["name"] == "spy_tool")
    assert match["parameters"]["properties"]["x"]["type"] == "integer"
    assert match["callable_directly"] is False


def test_find_tools_reports_an_empty_result_rather_than_a_wrong_one(registry):
    """A near-miss substituted for a missing capability is how fabrication
    starts -- an empty search must read as 'unavailable', not 'here is
    something else'."""
    result = json.loads(registry.get("find_tools").execute(query="teleportation warp drive"))
    assert result["matches"] == []
    assert "does not exist" in result["note"]


def test_find_tools_caps_how_much_schema_it_dumps_back(registry):
    """A search that returns thirty schemas has reproduced the token problem
    one turn later."""
    result = json.loads(registry.get("find_tools").execute(query="tool", limit=99))
    assert len(result["matches"]) <= 6


def test_always_on_stays_small():
    """Each entry is a permanent per-call tax; the tail not being worth its
    schema is the entire premise."""
    assert len(ALWAYS_ON) <= 20


def test_always_on_names_all_exist():
    """A typo here silently removes a core tool from every turn."""
    from src.tools import build_registry

    registered = {t.name for t in build_registry()._tools.values()}
    assert ALWAYS_ON <= registered, f"unknown: {sorted(ALWAYS_ON - registered)}"

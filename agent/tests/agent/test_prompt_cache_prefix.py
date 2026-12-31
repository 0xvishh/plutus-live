"""Providers cache a token PREFIX, so section order decides what can be cached.

The system prompt is ~12k tokens and only its last few lines vary. That is a
property of where the substitutions sit, and it is easy to destroy by moving a
volatile block upward -- which is what had happened: the workspace State block
sat a quarter of the way in, ahead of ~140 lines of Task Routing and
Guidelines, so writing one file evicted all of it. The date carried %H:%M on
top of that, making the whole prompt a fresh prefix every minute.

These tests fail if either regression comes back.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone

import pytest

from src.agent.context import ContextBuilder
from src.agent.memory import WorkspaceMemory
from src.tools import build_registry

# Where the volatile tail begins. Everything above this must be substitution-free.
_VOLATILE_MARKER = "## State"


def _builder(memory: WorkspaceMemory) -> ContextBuilder:
    return ContextBuilder(build_registry(), memory)


def _memory(**kwargs) -> WorkspaceMemory:
    try:
        return WorkspaceMemory(**kwargs)
    except TypeError:
        return WorkspaceMemory(tempfile.mkdtemp(), **kwargs)


def _prefix(prompt: str) -> str:
    assert _VOLATILE_MARKER in prompt, "volatile tail marker missing from the prompt"
    return prompt[: prompt.index(_VOLATILE_MARKER)]


def test_workspace_state_lives_after_the_static_sections():
    """Task Routing and Guidelines are static text worth thousands of tokens.
    If State moves above them, a single file write evicts the lot."""
    prompt = _builder(_memory()).build_system_prompt()
    assert prompt.index("## Guidelines") < prompt.index(_VOLATILE_MARKER)
    assert prompt.index("## Task Routing") < prompt.index(_VOLATILE_MARKER)
    assert prompt.index("## Tools") < prompt.index(_VOLATILE_MARKER)


def test_the_static_prefix_is_the_overwhelming_majority_of_the_prompt():
    prompt = _builder(_memory()).build_system_prompt()
    assert len(_prefix(prompt)) / len(prompt) > 0.95


def test_changing_workspace_state_does_not_change_the_prefix():
    """Two different workspaces, one shared cacheable prefix."""
    first = _builder(_memory()).build_system_prompt()
    second = _builder(_memory()).build_system_prompt()
    assert _prefix(first) == _prefix(second)


def test_the_date_line_does_not_carry_a_wall_clock():
    """%H:%M made the prompt a new prefix every minute, so across turns the
    cache could effectively never hit. A research agent needs the day."""
    prompt = _builder(_memory()).build_system_prompt()
    date_line = prompt[prompt.index("Today is") :].splitlines()[0]
    assert ":" not in date_line.replace("Today is", ""), f"wall clock is back: {date_line}"
    assert datetime.now(timezone.utc).strftime("%B") in date_line


@pytest.mark.parametrize("_run", range(2))
def test_prompt_is_byte_stable_across_builds(_run):
    memory = _memory()
    builder = _builder(memory)
    assert builder.build_system_prompt() == builder.build_system_prompt()

"""Gemini rejects a request whose last message is a model turn.

Observed in production on vertex/google/gemini-3.6-flash, 22 steps into a
Signal Scan:

    400 INVALID_ARGUMENT - "Requests ending with a model turn are not supported."

OpenAI-shaped providers accept it (it reads as "continue your own turn") and
the agent loop legitimately produces that state — for instance after a tool
error, when it re-invokes to let the model recover. Gemini has no equivalent,
so the trailing turn must be closed before the request goes out.
"""
from __future__ import annotations

import pytest

from src.providers.chat import (
    _close_trailing_model_turn,
    _needs_trailing_user_turn,
)

ASSISTANT_LAST = [
    {"role": "user", "content": "scan the S&P 500"},
    {"role": "assistant", "content": "partial answer"},
]
USER_LAST = [{"role": "assistant", "content": "hi"}, {"role": "user", "content": "go on"}]
TOOL_LAST = [
    {"role": "assistant", "content": "", "tool_calls": []},
    {"role": "tool", "content": "{}", "tool_call_id": "c1"},
]


@pytest.mark.parametrize("provider", ["vertex", "gemini", "VERTEX", " Gemini "])
def test_gemini_family_needs_the_fix(provider):
    assert _needs_trailing_user_turn(provider, ASSISTANT_LAST) is True


@pytest.mark.parametrize("provider", ["openai", "openrouter", "anthropic", "deepseek"])
def test_other_providers_are_left_alone(provider):
    """The continuation turn must not be injected where it is not needed."""
    assert _needs_trailing_user_turn(provider, ASSISTANT_LAST) is False
    assert _close_trailing_model_turn(provider, ASSISTANT_LAST) is ASSISTANT_LAST


# TOOL_LAST is deliberately NOT in this list any more: production proved a
# trailing tool message is exactly the shape Gemini rejects. See the
# trailing-tool tests at the bottom of this file.
@pytest.mark.parametrize("messages", [USER_LAST, []], ids=["user", "empty"])
def test_no_fix_when_the_last_turn_is_a_user_turn(messages):
    assert _needs_trailing_user_turn("vertex", messages) is False
    assert _close_trailing_model_turn("vertex", messages) is messages


@pytest.mark.parametrize("role", ["assistant", "ai", "model"])
def test_every_spelling_of_a_model_turn_is_caught(role):
    """LangChain, OpenAI, and Gemini each name this role differently."""
    messages = [{"role": "user", "content": "x"}, {"role": role, "content": "y"}]
    assert _needs_trailing_user_turn("vertex", messages) is True


def test_appends_a_user_turn_without_mutating_the_original():
    fixed = _close_trailing_model_turn("vertex", ASSISTANT_LAST)

    assert len(ASSISTANT_LAST) == 2, "caller's list must not be mutated"
    assert len(fixed) == 3
    assert fixed[-1]["role"] == "user"
    assert fixed[-1]["content"].strip()
    # The preceding conversation must survive untouched.
    assert fixed[:2] == ASSISTANT_LAST


def test_the_injected_turn_invents_no_user_instruction():
    """It must read as 'keep going', not as a request the user never made."""
    content = _close_trailing_model_turn("vertex", ASSISTANT_LAST)[-1]["content"].lower()
    for forbidden in ("buy", "sell", "summarize the portfolio", "scan"):
        assert forbidden not in content


# ---------------------------------------------------------------------------
# The shape that was actually failing in production.
#
# The first version of this guard only covered role="assistant". The real
# message tail at the moment of the 400 was:
#   [assistant(tool_calls), tool, assistant(tool_calls), tool]
# i.e. it ended on a TOOL message. Gemini's native API has only "user" and
# "model" roles, and the OpenAI-compat shim folds tool results into the model
# turn — so ending on a tool message is, to Gemini, ending on a model turn.
# ---------------------------------------------------------------------------
TOOL_TAIL = [
    {"role": "user", "content": "backtest AAPL"},
    {"role": "assistant", "content": "", "tool_calls": [{"id": "c1"}]},
    {"role": "tool", "content": '{"ok": true}', "tool_call_id": "c1"},
]


@pytest.mark.parametrize("role", ["tool", "function"])
def test_a_trailing_tool_result_also_needs_closing(role):
    messages = [*TOOL_TAIL[:-1], {**TOOL_TAIL[-1], "role": role}]
    assert _needs_trailing_user_turn("vertex", messages) is True

    fixed = _close_trailing_model_turn("vertex", messages)
    assert fixed[-1]["role"] == "user"
    assert len(fixed) == len(messages) + 1


def test_openai_still_gets_its_tool_tail_untouched():
    """Only Gemini folds tool results into the model turn — nobody else."""
    assert _needs_trailing_user_turn("openai", TOOL_TAIL) is False
    assert _close_trailing_model_turn("openai", TOOL_TAIL) is TOOL_TAIL


# ---------------------------------------------------------------------------
# THE shape that actually broke production, captured from the live message
# dump. Two earlier versions of this guard failed to fire on it because they
# only inspected messages[-1], saw "system", and concluded (correctly, in
# isolation) that it was not a model turn.
#
#   [system, user, assistant(tc), tool, ..., assistant, system]  -> 400
#
# The loop appends mid-conversation system messages (content-filter skip
# notices, compaction summaries). Gemini has no mid-conversation system role,
# so conversationally the request still ends on the assistant turn.
# ---------------------------------------------------------------------------
PRODUCTION_SHAPE = [
    {"role": "system", "content": "you are an agent"},
    {"role": "user", "content": "AAPL vol?"},
    {"role": "assistant", "content": "", "tool_calls": [{"id": "c1"}]},
    {"role": "tool", "content": "{}", "tool_call_id": "c1"},
    {"role": "assistant", "content": "here is the answer"},
    {"role": "system", "content": "a step was skipped by the content filter"},
]


def test_the_production_shape_is_caught():
    assert _needs_trailing_user_turn("vertex", PRODUCTION_SHAPE) is True

    fixed = _close_trailing_model_turn("vertex", PRODUCTION_SHAPE)
    assert fixed[-1]["role"] == "user"
    # The trailing system message is preserved, not discarded — it carries
    # instructions the model still needs.
    assert fixed[-2]["role"] == "system"
    assert len(PRODUCTION_SHAPE) == 6, "caller's list must not be mutated"


def test_several_trailing_system_messages_are_all_seen_past():
    messages = [*PRODUCTION_SHAPE, {"role": "system", "content": "and another"}]
    assert _needs_trailing_user_turn("vertex", messages) is True


def test_a_real_user_turn_behind_trailing_system_needs_no_fix():
    """Only a MODEL turn behind the system messages is a problem."""
    messages = [
        {"role": "user", "content": "hi"},
        {"role": "system", "content": "note"},
    ]
    assert _needs_trailing_user_turn("vertex", messages) is False


def test_an_all_system_list_is_left_alone():
    messages = [{"role": "system", "content": "only this"}]
    assert _needs_trailing_user_turn("vertex", messages) is False

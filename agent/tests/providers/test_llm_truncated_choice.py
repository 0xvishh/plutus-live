"""Regression: a choice with no ``message`` key must not crash.

Gemini 2.5 Flash on Vertex AI spends reasoning tokens *before* content. When
the reasoning-token budget is exhausted before any content is emitted, the
chat-completions response for that choice carries only ``finish_reason``/
``index`` — no ``message`` key at all:

    {"choices": [{"finish_reason": "length", "index": 0, "logprobs": null}], ...}

Both stock ``langchain_openai``'s ``_create_chat_result`` (via
``_convert_dict_to_message(res["message"])``) and this repo's own
``ChatOpenAIWithReasoning._create_chat_result`` override (via
``choice["message"]``) index that key unconditionally, so a truncated choice
raised an uncaught ``KeyError: 'message'`` instead of surfacing as a
legitimate (if content-free) turn.
"""

from __future__ import annotations

import os
from typing import Any

import pytest

from src.providers.llm import ChatOpenAIWithReasoning


def _instance(model: str = "gemini-2.5-flash") -> Any:
    if ChatOpenAIWithReasoning is None:
        pytest.skip("langchain-openai is not installed")
    os.environ.setdefault("OPENAI_API_KEY", "sk-test")
    return ChatOpenAIWithReasoning(model=model, api_key="sk-test")


def _truncated_response() -> dict:
    return {
        "id": "chatcmpl-test",
        "model": "gemini-2.5-flash",
        "choices": [{"finish_reason": "length", "index": 0, "logprobs": None}],
        "usage": {"prompt_tokens": 900, "completion_tokens": 0, "total_tokens": 900},
    }


def test_message_less_choice_does_not_raise() -> None:
    instance = _instance()

    result = instance._create_chat_result(_truncated_response())

    assert result.generations[0].message.content == ""


def test_message_less_choice_preserves_finish_reason() -> None:
    instance = _instance()

    result = instance._create_chat_result(_truncated_response())

    assert result.generations[0].generation_info["finish_reason"] == "length"

"""Duplicate suppression must key on arguments, not on the tool name alone.

A multi-mode tool makes several genuinely different calls in one turn. The
scan playbook has vish_journal read a setup's historical hit rate and then,
later, WRITE that scan's calls. Under a name-only guard the write was blocked
as a duplicate of the read -- with no error, the run reported "completed",
and the journal stayed empty. That is the silent-failure shape: the work did
not happen and nothing said so.
"""

from __future__ import annotations

from src.agent.loop import _call_signature


class _Call:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


def test_same_tool_different_arguments_are_different_calls():
    read = _Call("vish_journal", {"mode": "hit_rate", "setup_type": "vish_short", "horizon_days": 5})
    write = _Call("vish_journal", {"mode": "record_batch", "signals": [{"ticker": "NVDA.US"}]})
    assert _call_signature(read) != _call_signature(write)


def test_identical_calls_share_one_signature():
    """The loop this guard exists to break: the same call, over and over."""
    args = {"tickers": ["NVDA.US"], "candles": "heikin_ashi"}
    assert _call_signature(_Call("vish_signal", args)) == _call_signature(_Call("vish_signal", dict(args)))


def test_key_order_does_not_split_one_call_into_two():
    a = _Call("vish_signal", {"tickers": ["NVDA"], "end_date": "2026-08-20"})
    b = _Call("vish_signal", {"end_date": "2026-08-20", "tickers": ["NVDA"]})
    assert _call_signature(a) == _call_signature(b)


def test_different_tickers_are_not_a_duplicate():
    """A scan calls the strategy for several batches of names."""
    first = _Call("vish_signal", {"tickers": ["NVDA", "AAPL"]})
    second = _Call("vish_signal", {"tickers": ["JPM", "BAC"]})
    assert _call_signature(first) != _call_signature(second)


def test_unserializable_arguments_do_not_block_the_call():
    """Arguments that cannot be compared are treated as distinct: running a
    tool twice is far cheaper than silently refusing to run it at all."""
    first = _Call("some_tool", {"fn": object()})
    second = _Call("some_tool", {"fn": object()})
    assert _call_signature(first) != _call_signature(second)


def test_empty_and_missing_arguments_agree():
    assert _call_signature(_Call("t", {})) == _call_signature(_Call("t", None))

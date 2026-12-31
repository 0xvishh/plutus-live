"""Regression coverage for identity and numeric grounding (#887, #886)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from src.agent.context import ContextBuilder
from src.agent.grounding import (
    GroundingLedger,
    _infer_currency,
    _infer_venue,
    _price_field_for_path,
    _scan_symbols,
    ValidationResult,
    IdentityRecord,
)
from src.agent.loop import AgentLoop, _is_tool_success
from src.agent.tools import BaseTool, ToolRegistry
from src.agent.trace import TraceWriter


def _resolver_payload(
    symbol: str = "562500.SS",
    *,
    candidates: list[dict[str, Any]] | None = None,
    query: str = "机器人ETF",
) -> str:
    rows = candidates
    if rows is None:
        rows = [
            {
                "symbol": symbol,
                "name": "机器人ETF",
                "market": "cn",
                "type": "ETF",
                "source": "yahoo",
                "also_from": ["eastmoney"],
            }
        ]
    return json.dumps(
        {
            "ok": True,
            "source": "symbol_search",
            "data": {
                "query": query,
                "count": len(rows),
                "candidates": rows,
                "sources": {"eastmoney": "ok", "yahoo": "ok"},
            },
        },
        ensure_ascii=False,
    )


def _market_payload(symbol: str = "562500.SS") -> str:
    return json.dumps(
        {
            symbol: [
                {
                    "trade_date": "2026-06-23",
                    "open": 1.141,
                    "high": 1.164,
                    "low": 1.121,
                    "close": 1.137,
                    "volume": 123456,
                },
                {
                    "trade_date": "2026-06-24",
                    "open": 1.137,
                    "high": 1.180,
                    "low": 1.110,
                    "close": 1.171,
                    "volume": 234567,
                },
            ],
            "_provenance": {
                symbol: {
                    "source": "yahoo",
                    "requested_source": "auto",
                    "detected_source": "yahoo",
                    "fallback_used": False,
                    "currency_conversion": "none",
                }
            },
        }
    )


class _ResolverTool(BaseTool):
    name = "search_symbol"
    description = "Resolve a company or instrument name."
    parameters = {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    }
    repeatable = True

    def __init__(self, result: str) -> None:
        self.result = result
        self.calls = 0

    def execute(self, **kwargs: Any) -> str:
        self.calls += 1
        return self.result


class _MarketTool(BaseTool):
    name = "get_market_data"
    description = "Fetch OHLCV bars."
    parameters = {
        "type": "object",
        "properties": {"codes": {"type": "array", "items": {"type": "string"}}},
        "required": ["codes"],
    }
    repeatable = True

    def __init__(self, result: str) -> None:
        self.result = result
        self.calls = 0

    def execute(self, **kwargs: Any) -> str:
        self.calls += 1
        return self.result


class _PrivateCompanySkillTool(BaseTool):
    name = "load_skill"
    description = "Load a skill."
    parameters = {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    }
    repeatable = True

    def __init__(self) -> None:
        self.calls = 0

    def execute(self, **kwargs: Any) -> str:
        self.calls += 1
        return json.dumps({"status": "ok", "content": "private company workflow"})


def _tool_call(call_id: str, tool_name: str, **arguments: Any) -> SimpleNamespace:
    return SimpleNamespace(id=call_id, name=tool_name, arguments=arguments)


def _build_direct_agent(
    tmp_path: Path,
    resolver_result: str,
) -> tuple[AgentLoop, _ResolverTool, _MarketTool, _PrivateCompanySkillTool, TraceWriter]:
    resolver = _ResolverTool(resolver_result)
    market = _MarketTool(_market_payload())
    private_skill = _PrivateCompanySkillTool()
    registry = ToolRegistry()
    for tool in (resolver, market, private_skill):
        registry.register(tool)
    agent = AgentLoop(registry=registry, llm=SimpleNamespace(), max_iterations=5)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    agent.memory.run_dir = str(run_dir)
    agent._grounding = GroundingLedger(
        run_dir=run_dir,
        user_message="分析机器人ETF并给出买入价",
    )
    return agent, resolver, market, private_skill, TraceWriter(run_dir)


def test_canadian_symbols_have_grounding_identity() -> None:
    """TSX and TSXV symbols retain venue and CAD identity."""
    assert _scan_symbols("Compare TD.TO with PNG.V") == {"TD.TO", "PNG.V"}
    assert _infer_venue("TD.TO") == "toronto"
    assert _infer_venue("PNG.V") == "tsx_venture"
    assert _infer_currency("TD.TO") == "CAD"
    assert _infer_currency("PNG.V") == "CAD"


def test_ok_false_tool_envelope_is_failure() -> None:
    """Business failures must not be recorded as successful tool calls (#886)."""
    assert _is_tool_success('{"ok": false, "error": "upstream failed"}') is False
    assert _is_tool_success('{"success": false, "message": "denied"}') is False
    assert _is_tool_success('{"status": "failed"}') is False
    assert _is_tool_success('{"ok": true, "data": {}}') is True


def test_resolver_and_consumer_in_same_batch_cannot_race(
    tmp_path: Path,
) -> None:
    """A consumer sees the identity snapshot from before its whole LLM batch."""
    agent, resolver, market, _, trace = _build_direct_agent(
        tmp_path,
        _resolver_payload(),
    )
    messages: list[dict[str, Any]] = []
    react_trace: list[dict[str, Any]] = []

    agent._process_tool_calls(
        [
            _tool_call("resolve", "search_symbol", query="机器人ETF"),
            _tool_call(
                "prices-too-early",
                "get_market_data",
                codes=["562500.SH"],
                start_date="2026-06-23",
                end_date="2026-06-24",
            ),
        ],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        1,
    )

    assert resolver.calls == 1
    assert market.calls == 0
    assert agent._grounding.authorized_symbols == {"562500.SH"}
    blocked = [json.loads(message["content"]) for message in messages]
    assert any(item.get("error_code") == "identity_required" for item in blocked)

    agent._process_tool_calls(
        [
            _tool_call(
                "prices-after-lock",
                "get_market_data",
                codes=["562500.SS"],
                start_date="2026-06-23",
                end_date="2026-06-24",
                source="auto",
            )
        ],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        2,
    )
    trace.close()

    assert market.calls == 1
    artifact = json.loads(
        (tmp_path / "run" / "artifacts" / "grounding_evidence.json").read_text(
            encoding="utf-8"
        )
    )
    assert artifact["identity"]["status"] == "locked"
    assert any(
        record["field"] == "close"
        and record["value"] == 1.137
        and record["source"] == "yahoo"
        and record["currency"] == "CNY"
        and record["currency_conversion"] == "none"
        for record in artifact["evidence"]
    )


def test_market_sensitive_skill_waits_for_prior_identity_batch(
    tmp_path: Path,
) -> None:
    """Workflow selection cannot race the resolver in the same assistant turn."""
    agent, resolver, _, skill, trace = _build_direct_agent(tmp_path, _resolver_payload())
    messages: list[dict[str, Any]] = []
    react_trace: list[dict[str, Any]] = []

    agent._process_tool_calls(
        [
            _tool_call("resolve", "search_symbol", query="机器人ETF"),
            _tool_call("workflow-too-early", "load_skill", name="valuation-model"),
        ],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        1,
    )

    assert resolver.calls == 1
    assert skill.calls == 0
    assert json.loads(messages[-1]["content"])["error_code"] == "identity_required"

    agent._process_tool_calls(
        [_tool_call("workflow-after-lock", "load_skill", name="valuation-model")],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        2,
    )
    trace.close()

    assert skill.calls == 1


@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        ("get_sec_filings", {"ticker": "AAPL"}),
        ("get_market_data", {"codes": ["AAPL"]}),
        ("get_fundamentals", {"symbols": ["AAPL"]}),
        ("technical_indicators", {"symbol": "AAPL"}),
        ("portfolio_risk_xray", {"symbols": ["AAPL"]}),
        ("trading_history", {"symbol": "AAPL"}),
    ],
)
def test_bare_ticker_is_allowed_whenever_it_names_one_locked_identity(
    tmp_path: Path,
    tool_name: str,
    arguments: dict[str, Any],
) -> None:
    """A bare ticker is safe by uniqueness, not by a hand-maintained tool list.

    Every spelling here is the first example in that tool's own parameter
    schema. The list this replaced named nine tools, so the other five were
    rejected for using their documented contract.
    """
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="请分析 AAPL.US 的价格",
    )

    authorization = ledger.authorize_tool_call(
        tool_name,
        arguments,
        batch_authorized_symbols=ledger.authorized_symbols,
        call_id="consumer",
    )

    assert authorization.allowed is True


def test_bare_ticker_stays_blocked_when_it_names_more_than_one_identity(
    tmp_path: Path,
) -> None:
    """Uniqueness is the whole guarantee, so a shared base must not resolve."""
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="对比 600519.SH 与 600519.SZ 的价格",
    )

    authorization = ledger.authorize_tool_call(
        "get_market_data",
        {"codes": ["600519"]},
        batch_authorized_symbols=ledger.authorized_symbols,
        call_id="prices",
    )

    assert ledger.authorized_symbols == {"600519.SH", "600519.SZ"}
    assert authorization.allowed is False
    assert authorization.error_code == "identity_mismatch"


@pytest.mark.parametrize(
    ("locked", "requested"),
    [
        ("600519.SH", "600519.SS"),
        ("600519.SH", "sh600519"),
        ("00700.HK", "700.HK"),
        ("00700.HK", "0700.HK"),
        ("BTC-USDT", "BTC/USDT"),
    ],
)
def test_provider_spellings_of_one_instrument_are_one_identity(
    tmp_path: Path,
    locked: str,
    requested: str,
) -> None:
    """A suffix convention, an exchange prefix, or a separator is not a venue."""
    ledger = GroundingLedger(run_dir=tmp_path, user_message=f"{locked} 现价多少")

    authorization = ledger.authorize_tool_call(
        "get_market_data",
        {"codes": [requested]},
        batch_authorized_symbols=ledger.authorized_symbols,
        call_id="prices",
    )

    assert ledger.authorized_symbols == {locked}
    assert authorization.allowed is True


def test_stale_history_identity_does_not_unlock_new_subject(tmp_path: Path) -> None:
    """A previous turn's AAPL identity cannot authorize a SpaceX price request."""
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="SpaceX 在什么价格买入比较合适？",
        history=[{"role": "user", "content": "请分析 AAPL.US"}],
    )

    authorization = ledger.authorize_tool_call(
        "get_market_data",
        {"codes": ["AAPL.US"]},
        batch_authorized_symbols=ledger.authorized_symbols,
        call_id="stale-price",
    )

    assert ledger.authorized_symbols == set()
    assert authorization.allowed is False
    assert authorization.error_code == "identity_required"


def test_single_clean_not_found_source_is_not_enough_for_private_routing(
    tmp_path: Path,
) -> None:
    """A partial resolver outage cannot turn a public entity into private research."""
    resolver_result = json.dumps(
        {
            "ok": True,
            "source": "symbol_search",
            "data": {
                "query": "Acme",
                "count": 0,
                "candidates": [],
                "sources": {
                    "eastmoney": "ok",
                    "yahoo": "HTTP 429",
                },
            },
        }
    )
    agent, _, _, private_skill, trace = _build_direct_agent(tmp_path, resolver_result)
    messages: list[dict[str, Any]] = []
    react_trace: list[dict[str, Any]] = []

    agent._process_tool_calls(
        [_tool_call("resolve", "search_symbol", query="Acme")],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        1,
    )
    agent._process_tool_calls(
        [_tool_call("private", "load_skill", name="private-company-research")],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        2,
    )
    trace.close()

    assert agent._grounding.identity_status == "invalidated"
    assert private_skill.calls == 0
    assert json.loads(messages[-1]["content"])["error_code"] == "identity_required"


def test_explicit_symbol_and_resolver_suffix_alias_are_one_identity(
    tmp_path: Path,
) -> None:
    """``.SS`` and ``.SH`` name the same Shanghai listing, not a contradiction.

    Reading them as rivals is what made every Shanghai query unusable: the two
    sources publish one listing under both spellings, so no tie-break existed.
    """
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="请分析 562500.SS 并给出买入价",
    )
    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": "机器人ETF"},
        result=_resolver_payload("562500.SH"),
        call_id="resolver-alias",
        success=True,
    )

    authorization = ledger.authorize_tool_call(
        "get_market_data",
        {"codes": ["562500.SS"]},
        batch_authorized_symbols=ledger.authorized_symbols,
        batch_identity_status=ledger.identity_status,
        call_id="prices",
    )

    assert ledger.identity_status == "locked"
    assert ledger.authorized_symbols == {"562500.SH"}
    assert authorization.allowed is True


def test_resolver_answering_a_different_venue_is_still_conflicting(
    tmp_path: Path,
) -> None:
    """Folding a suffix alias must not fold a genuinely different exchange."""
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="请分析 600519.SH 并给出买入价",
    )
    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": "600519.SH"},
        result=_resolver_payload("600519.SZ", query="600519.SH"),
        call_id="resolver-venue",
        success=True,
    )

    authorization = ledger.authorize_tool_call(
        "get_market_data",
        {"codes": ["600519.SZ"]},
        batch_authorized_symbols=ledger.authorized_symbols,
        batch_identity_status=ledger.identity_status,
        call_id="prices",
    )

    assert ledger.identity_status == "conflicting"
    assert authorization.allowed is False
    assert authorization.error_code == "identity_conflict"


def test_locked_symbol_rejects_silent_exchange_rewrite(
    tmp_path: Path,
) -> None:
    """The consumer may not move the locked listing to another exchange."""
    agent, _, market, _, trace = _build_direct_agent(tmp_path, _resolver_payload())
    messages: list[dict[str, Any]] = []
    react_trace: list[dict[str, Any]] = []

    agent._process_tool_calls(
        [_tool_call("resolve", "search_symbol", query="机器人ETF")],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        1,
    )
    agent._process_tool_calls(
        [_tool_call("wrong-venue", "get_market_data", codes=["562500.SZ"])],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        2,
    )
    trace.close()

    assert market.calls == 0
    assert json.loads(messages[-1]["content"])["error_code"] == "identity_mismatch"


def test_listed_identity_blocks_private_company_workflow(
    tmp_path: Path,
) -> None:
    """Model memory cannot relabel a strongly resolved listing as private."""
    candidates = [
        {
            "symbol": "SPCX.US",
            "name": "SpaceX",
            "market": "us",
            "type": "equity",
            "exchange": "NMS",
            "source": "eastmoney",
            "also_from": ["yahoo"],
            "cik": "0001181412",
        }
    ]
    agent, _, _, private_skill, trace = _build_direct_agent(
        tmp_path,
        _resolver_payload("SPCX.US", candidates=candidates, query="SpaceX"),
    )
    messages: list[dict[str, Any]] = []
    react_trace: list[dict[str, Any]] = []

    agent._process_tool_calls(
        [_tool_call("resolve", "search_symbol", query="SpaceX")],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        1,
    )
    agent._process_tool_calls(
        [_tool_call("private", "load_skill", name="private-company-research")],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        2,
    )
    trace.close()

    assert private_skill.calls == 0
    assert json.loads(messages[-1]["content"])["error_code"] == "identity_conflict"
    validation = agent._grounding.validate_final_answer(
        "SpaceX is a private company and is not publicly traded."
    )
    assert validation.valid is False
    assert any(issue["code"] == "listed_identity_relabelled_private" for issue in validation.issues)


def test_not_found_identity_allows_private_company_workflow(
    tmp_path: Path,
) -> None:
    """A clean multi-source not-found result keeps genuine private research usable."""
    agent, _, _, private_skill, trace = _build_direct_agent(
        tmp_path,
        _resolver_payload(candidates=[], query="Acme Private Labs"),
    )
    messages: list[dict[str, Any]] = []
    react_trace: list[dict[str, Any]] = []

    agent._process_tool_calls(
        [_tool_call("resolve", "search_symbol", query="Acme Private Labs")],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        1,
    )
    agent._process_tool_calls(
        [_tool_call("private", "load_skill", name="private-company-research")],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        2,
    )
    trace.close()

    assert private_skill.calls == 1
    assert agent._grounding.identity_status == "not_found"


def test_ambiguous_resolution_keeps_consumers_blocked(tmp_path: Path) -> None:
    """Multiple weak candidates must become first-class ambiguous state."""
    candidates = [
        {"symbol": "ABC.US", "name": "ABC Holdings", "source": "yahoo"},
        {"symbol": "ABC.HK", "name": "ABC Group", "source": "eastmoney"},
    ]
    agent, _, market, _, trace = _build_direct_agent(
        tmp_path,
        _resolver_payload(candidates=candidates, query="ABC"),
    )
    messages: list[dict[str, Any]] = []
    react_trace: list[dict[str, Any]] = []

    agent._process_tool_calls(
        [_tool_call("resolve", "search_symbol", query="ABC")],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        1,
    )
    agent._process_tool_calls(
        [_tool_call("prices", "get_market_data", codes=["ABC.US"])],
        ContextBuilder,
        messages,
        trace,
        react_trace,
        2,
    )
    trace.close()

    assert agent._grounding.identity_status == "ambiguous"
    assert market.calls == 0
    assert json.loads(messages[-1]["content"])["error_code"] == "identity_conflict"


def test_final_numeric_gate_rejects_known_trace_contradiction(tmp_path: Path) -> None:
    """Known 1.11-1.18 evidence cannot become 0.88-0.91 in the answer."""
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="请分析 562500.SS 并给出买入价",
    )
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={
            "codes": ["562500.SS"],
            "source": "auto",
        },
        result=_market_payload(),
        call_id="prices",
        success=True,
    )

    bad = ledger.validate_final_answer(
        """| 日期 | 开盘 | 最高 | 最低 | 收盘 |
|---|---:|---:|---:|---:|
| 2026-06-23 | 0.895 | 0.907 | 0.892 | 0.903 |

建议重仓买入价为 0.881。"""
    )
    good = ledger.validate_final_answer(
        "562500.SS（Yahoo，CNY）在 2026-06-23 的已观测开盘价为 1.141，收盘价为 1.137。"
    )

    assert bad.valid is False
    assert any(issue["code"] == "numeric_claim_conflict" for issue in bad.issues)
    assert good.valid is True


def test_run_dir_ohlc_csv_is_observed_evidence(tmp_path: Path) -> None:
    """A bash-written OHLC CSV grounds the prices the answer quotes.

    The bash+yfinance workaround writes per-symbol CSVs into the run directory
    (e.g. ``data/raw/BYN_V.csv``) instead of returning bars through
    ``get_market_data``. Those prices are real observed output, so the final
    answer may cite them; a price outside the file must still be rejected.
    """
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    (raw / "BYN_V.csv").write_text(
        "Date,Open,High,Low,Close,Adj Close,Volume\n"
        "2026-08-06,0.35,0.37,0.34,0.36,0.36,500000\n"
        "2026-08-07,0.36,0.38,0.355,0.375,0.375,600000\n",
        encoding="utf-8",
    )
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="请分析 BYN.V 并推荐买入价",
    )

    inside = ledger.validate_final_answer(
        "BYN.V（yfinance，CAD）在 2026-08-07 的已观测收盘价为 0.375。"
    )
    fabricated = ledger.validate_final_answer(
        "BYN.V（yfinance，CAD）在 2026-08-07 的已观测收盘价为 0.88。"
    )

    assert inside.valid is True, inside.issues
    assert fabricated.valid is False
    assert any(issue["code"] == "numeric_claim_conflict" for issue in fabricated.issues)


def test_run_dir_ohlc_csv_tsx_filename_maps_symbol(tmp_path: Path) -> None:
    """PDI_TO.csv maps to PDI.TO and grounds its CAD price."""
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    (raw / "PDI_TO.csv").write_text(
        "Date,Open,High,Low,Close\n"
        "2026-08-07,10.0,10.5,9.9,10.2\n",
        encoding="utf-8",
    )
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="请分析 PDI.TO 并推荐买入价",
    )

    good = ledger.validate_final_answer(
        "PDI.TO（yfinance，CAD）在 2026-08-07 的已观测收盘价为 10.2。"
    )

    assert good.valid is True, good.issues


def test_run_dir_ohlc_csv_stray_symbol_is_ignored(tmp_path: Path) -> None:
    """A CSV for a symbol the run never handled does not mint identity."""
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    (raw / "ZZZ_US.csv").write_text(
        "Date,Open,High,Low,Close\n"
        "2026-08-07,100.0,100.0,100.0,100.0\n",
        encoding="utf-8",
    )
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="请分析 BYN.V 并推荐买入价",
    )

    result = ledger.validate_final_answer(
        "ZZZ.US（yfinance，USD）在 2026-08-07 的已观测收盘价为 100.0。"
    )

    # The symbol is not entitled, so the price cannot be grounded.
    assert result.valid is False
    assert any(
        issue["code"] in {"numeric_claim_unavailable", "canonical_symbol_not_surfaced"}
        for issue in result.issues
    )


def test_numeric_gate_validates_derived_formula_and_provenance(tmp_path: Path) -> None:
    """A derived entry level must calculate correctly from observed evidence."""
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="请分析 562500.SS 并给出买入价",
    )
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={"codes": ["562500.SS"], "source": "auto"},
        result=_market_payload(),
        call_id="prices",
        success=True,
    )

    bad_math = ledger.validate_final_answer(
        "562500.SS（Yahoo，CNY）的推导买入价：(1.141 + 1.137) / 2 = 0.881。"
    )
    no_observed_input = ledger.validate_final_answer(
        "562500.SS（Yahoo，CNY）的推导买入价：(0.88 + 0.90) / 2 = 0.89。"
    )
    good = ledger.validate_final_answer(
        "562500.SS（Yahoo，CNY）的推导买入价：(1.141 + 1.137) / 2 = 1.139。"
    )
    missing_provenance = ledger.validate_final_answer(
        "2026-06-23 的已观测收盘价为 1.137。"
    )

    assert bad_math.valid is False
    assert no_observed_input.valid is False
    assert good.valid is True
    assert missing_provenance.valid is False
    assert {
        issue["code"] for issue in missing_provenance.issues
    } >= {
        "canonical_symbol_not_surfaced",
        "data_source_not_surfaced",
        "currency_not_surfaced",
    }


class _Response:
    def __init__(
        self,
        *,
        content: str = "",
        tool_calls: list[SimpleNamespace] | None = None,
    ) -> None:
        self.content = content
        self.tool_calls = tool_calls or []
        self.reasoning_content = None
        self.has_tool_calls = bool(self.tool_calls)


class _CorrectingLLM:
    model_name = "grounding-test"

    def __init__(self) -> None:
        self.responses = [
            _Response(
                tool_calls=[
                    _tool_call("resolve", "search_symbol", query="机器人ETF"),
                    _tool_call(
                        "too-early",
                        "get_market_data",
                        codes=["562500.SH"],
                        start_date="2026-06-23",
                        end_date="2026-06-24",
                    ),
                ]
            ),
            _Response(
                tool_calls=[
                    _tool_call(
                        "prices",
                        "get_market_data",
                        codes=["562500.SS"],
                        start_date="2026-06-23",
                        end_date="2026-06-24",
                        source="auto",
                    )
                ]
            ),
            _Response(content="建议买入价为 0.881。"),
            _Response(
                content=(
                    "562500.SS（Yahoo，CNY）在 2026-06-23 的已观测收盘价为 1.137。"
                )
            ),
        ]

    def stream_chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[Any] | None = None,
        on_text_chunk: Callable[[str], None] | None = None,
        on_reasoning_chunk: Callable[[str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> _Response:
        response = self.responses.pop(0)
        if response.content and on_text_chunk:
            on_text_chunk(response.content)
        return response

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> _Response:
        return _Response()


def test_agent_loop_rejects_then_corrects_ungrounded_final_answer(
    tmp_path: Path,
) -> None:
    """Rejected numeric drafts never become the returned or streamed answer."""
    resolver = _ResolverTool(_resolver_payload())
    market = _MarketTool(_market_payload())
    registry = ToolRegistry()
    registry.register(resolver)
    registry.register(market)
    events: list[tuple[str, dict[str, Any]]] = []
    agent = AgentLoop(
        registry=registry,
        llm=_CorrectingLLM(),
        max_iterations=4,
        event_callback=lambda event, data: events.append((event, data)),
    )
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    agent.memory.run_dir = str(run_dir)

    result = agent.run("请分析机器人ETF并给出买入价")

    assert result["status"] == "success"
    assert "1.137" in result["content"]
    assert "0.881" not in result["content"]
    assert market.calls == 1
    streamed = "".join(
        data.get("delta", "") for event, data in events if event == "text_delta"
    )
    assert "0.881" not in streamed
    assert "1.137" in streamed
    completed_thinking = "".join(
        data.get("content", "")
        for event, data in events
        if event == "thinking_done"
    )
    assert "0.881" not in completed_thinking
    artifact = json.loads(
        (run_dir / "artifacts" / "grounding_evidence.json").read_text(encoding="utf-8")
    )
    assert artifact["validations"][0]["valid"] is False
    assert artifact["validations"][-1]["valid"] is True


_SHORTLIST_QUERY = "A股低价高增长股票"
_SHORTLIST_PAYLOAD = _resolver_payload(
    candidates=[
        {"symbol": "000543.SZ", "name": "皖能电力", "market": "cn", "source": "eastmoney"},
        {"symbol": "000727.SZ", "name": "冠捷科技", "market": "cn", "source": "eastmoney"},
    ],
    query=_SHORTLIST_QUERY,
)
_NARROWED_PAYLOAD = _resolver_payload(
    candidates=[
        {"symbol": "000543.SZ", "name": "皖能电力", "market": "cn", "source": "eastmoney"},
    ],
    query="000543.SZ",
)
_SCREENED_MARKET_PAYLOAD = json.dumps(
    {
        "000543.SZ": [
            {
                "trade_date": "2026-08-01",
                "open": 7.9,
                "high": 8.5,
                "low": 7.9,
                "close": 8.2,
                "volume": 100000,
            }
        ],
        "_provenance": {
            "000543.SZ": {
                "source": "tencent",
                "requested_source": "auto",
                "detected_source": "tencent",
                "fallback_used": False,
                "currency_conversion": "none",
            }
        },
    }
)


def _screened_ledger(tmp_path: Path) -> GroundingLedger:
    """Return a ledger that screened broadly, then locked one candidate."""
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="推荐A股低价高增长股票并给出买入价",
    )
    for call_id, query, payload in (
        ("shortlist", _SHORTLIST_QUERY, _SHORTLIST_PAYLOAD),
        ("narrow", "000543.SZ", _NARROWED_PAYLOAD),
    ):
        ledger.authorize_tool_call(
            "search_symbol",
            {"query": query},
            batch_authorized_symbols=ledger.authorized_symbols,
            call_id=call_id,
        )
        ledger.ingest_tool_result(
            tool_name="search_symbol",
            arguments={"query": query},
            result=payload,
            call_id=call_id,
            success=True,
        )
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={"codes": ["000543.SZ"]},
        result=_SCREENED_MARKET_PAYLOAD,
        call_id="prices",
        success=True,
    )
    return ledger


def test_screening_shortlist_does_not_block_workflow_selection(tmp_path: Path) -> None:
    """A many-candidate screening result is an answer, not a stalled resolution (#955)."""
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="推荐A股低价高增长股票并给出买入价",
    )
    ledger.authorize_tool_call(
        "search_symbol",
        {"query": _SHORTLIST_QUERY},
        batch_authorized_symbols=ledger.authorized_symbols,
        call_id="shortlist",
    )
    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": _SHORTLIST_QUERY},
        result=_SHORTLIST_PAYLOAD,
        call_id="shortlist",
        success=True,
    )

    assert ledger.identity_status == "ambiguous"
    skill = ledger.authorize_tool_call(
        "load_skill",
        {"name": "stock-selection"},
        batch_authorized_symbols=ledger.authorized_symbols,
        call_id="skill",
        batch_identity_status=ledger.identity_status,
    )

    assert skill.allowed is True


def test_narrowed_lock_retires_the_screening_shortlist(tmp_path: Path) -> None:
    """Locking a shortlisted candidate must unblock the run's final answer (#955)."""
    ledger = _screened_ledger(tmp_path)

    assert ledger.identity_status == "locked"
    assert ledger.authorized_symbols == {"000543.SZ"}
    prices = ledger.authorize_tool_call(
        "get_market_data",
        {"codes": ["000543.SZ"]},
        batch_authorized_symbols=ledger.authorized_symbols,
        call_id="prices",
        batch_identity_status=ledger.identity_status,
    )

    assert prices.allowed is True


def test_price_validation_ignores_symbol_date_and_quantity_digits(tmp_path: Path) -> None:
    """Ticker, calendar, holding-period, and position-cost digits are not prices (#955)."""
    ledger = _screened_ledger(tmp_path)

    for draft in (
        "000543.SZ 截至 8 月 3 日收盘价 8.20 CNY（source: tencent）",
        "000543.SZ 买入价 8.20 CNY（100 股成本 820 CNY；source: tencent）",
        "000543.SZ 建议持有 1–4 周，买入价 8.20 CNY（source: tencent）",
    ):
        result = ledger.validate_final_answer(draft)
        assert result.valid is True, (draft, result.issues)


def test_price_validation_still_rejects_a_quote_outside_observed_range(
    tmp_path: Path,
) -> None:
    """Masking non-price digits must not weaken the contradiction check (#955)."""
    ledger = _screened_ledger(tmp_path)

    result = ledger.validate_final_answer("000543.SZ 收盘价 42.00 CNY（source: tencent）")

    assert result.valid is False
    assert [issue["code"] for issue in result.issues] == ["numeric_claim_conflict"]


def test_price_validation_ignores_score_indicator_and_window_digits(
    tmp_path: Path,
) -> None:
    """Confidence scores, indicator readings, and lookback windows are not prices (#1001).

    A well-formed verdict line carries a conviction score, the moving-average
    windows it cites, and an oscillator reading. Compared against an OHLC range
    every one of them contradicts it, which rejected drafts that were correct.
    """
    ledger = _screened_ledger(tmp_path)

    for draft in (
        # The reported shape: a labelled score on a 1-10 scale.
        "000543.SZ VERDICT: FLAT CONFIDENCE: 6 REASON: 收盘价 8.20 CNY（source: tencent）",
        "000543.SZ CONFIDENCE: 6/10，收盘价 8.20 CNY（source: tencent）",
        # The hyphenated English compound the quantity mask used to stall on.
        "000543.SZ 现价 8.20 CNY 距 52-week high 有距离（source: tencent）",
        "000543.SZ 收盘价 8.20 CNY 低于其 20/50/200-day 均线（source: tencent）",
        # An indicator reading sharing a clause with a genuine quote.
        "000543.SZ 现价 8.20 CNY 而 RSI 46.7（source: tencent）",
    ):
        result = ledger.validate_final_answer(draft)
        assert result.valid is True, (draft, result.issues)


def test_price_validation_ignores_short_dates_and_percent_ranges(
    tmp_path: Path,
) -> None:
    """A year-less date and a percentage range are not prices (#983).

    Taken from the trace attached to #983: "8/5 收盘 5.97" contributed 8 and 5,
    and "1–2%" contributed its lower bound, because the percent tail check only
    masks the number the sign touches.
    """
    ledger = _screened_ledger(tmp_path)

    for draft in (
        "000543.SZ 8/5 收盘价 8.20 CNY（source: tencent）",
        "000543.SZ 现价 8.20 CNY，距阻力位仅 1–2%（source: tencent）",
        "000543.SZ 现价 8.20 CNY，距阻力位仅 1-2%（source: tencent）",
    ):
        result = ledger.validate_final_answer(draft)
        assert result.valid is True, (draft, result.issues)


def test_short_date_mask_does_not_swallow_a_plain_ratio(tmp_path: Path) -> None:
    """The month/day mask is bounded, so an ordinary ratio still reads (#983).

    "P/E 15" and the window enumeration "20/50/200-day" both contain slashes.
    Neither may be consumed as a date, or the mask would hide real figures.
    """
    ledger = _screened_ledger(tmp_path)

    result = ledger.validate_final_answer("000543.SZ 收盘价 42.00 CNY，P/E 15（source: tencent）")

    assert result.valid is False
    assert [issue["code"] for issue in result.issues] == ["numeric_claim_conflict"]
    assert [issue["value"] for issue in result.issues] == [42.0]


def test_masked_window_does_not_shield_a_wrong_quote_in_the_same_clause(
    tmp_path: Path,
) -> None:
    """The new masks are span-local: a bad quote beside one is still caught (#1001).

    This is the lower side of the guard. Masking ``52-week`` must remove only
    the window length; a contradicted price in the same clause has to survive
    the mask and reject the draft, or the fix would have bought precision by
    silencing the check it exists to run.
    """
    ledger = _screened_ledger(tmp_path)

    for draft in (
        "000543.SZ 52-week high 之下，收盘价 42.00 CNY（source: tencent）",
        "000543.SZ CONFIDENCE: 6 REASON: 收盘价 42.00 CNY（source: tencent）",
        "000543.SZ RSI 46.7，收盘价 42.00 CNY（source: tencent）",
    ):
        result = ledger.validate_final_answer(draft)
        assert result.valid is False, draft
        assert [issue["code"] for issue in result.issues] == ["numeric_claim_conflict"], draft


def test_screening_run_reaches_a_final_answer_through_the_agent_loop(
    tmp_path: Path,
) -> None:
    """End-to-end: screen, load a workflow skill, narrow, quote, and answer (#955)."""
    agent, resolver, market, skill, trace = _build_direct_agent(tmp_path, _SHORTLIST_PAYLOAD)
    market.result = _SCREENED_MARKET_PAYLOAD
    agent._grounding = GroundingLedger(
        run_dir=Path(agent.memory.run_dir),
        user_message="推荐A股低价高增长股票并给出买入价",
    )
    messages: list[dict[str, Any]] = []
    react_trace: list[dict[str, Any]] = []

    def batch(*calls: SimpleNamespace, iteration: int) -> None:
        agent._process_tool_calls(
            list(calls), ContextBuilder, messages, trace, react_trace, iteration
        )

    batch(_tool_call("shortlist", "search_symbol", query=_SHORTLIST_QUERY), iteration=1)
    batch(_tool_call("workflow", "load_skill", name="stock-selection"), iteration=2)
    assert skill.calls == 1

    resolver.result = _NARROWED_PAYLOAD
    batch(_tool_call("narrow", "search_symbol", query="000543.SZ"), iteration=3)
    batch(_tool_call("prices", "get_market_data", codes=["000543.SZ"]), iteration=4)
    trace.close()

    assert market.calls == 1
    validation = agent._grounding.validate_final_answer(
        "000543.SZ 买入价 8.20 CNY（100 股成本 820 CNY；source: tencent）"
    )
    assert validation.valid is True, validation.issues


def test_price_table_with_a_year_less_date_matches_its_evidence(tmp_path: Path) -> None:
    """A table dated ``08-01`` must find the evidence stamped ``2026-08-01`` (#983).

    The date filter was ``timestamp.startswith(date_value)``, which can only
    succeed when the answer repeats the year. A report writing the trading day
    the ordinary way matched nothing, so every cell in the row came back as
    having no supporting evidence — 79 such rejections in the trace attached to
    #983, every value sitting inside the observed range.
    """
    ledger = _screened_ledger(tmp_path)

    for date_cell in ("08-01", "8/1", "8月1日", "2026-08-01"):
        draft = (
            "000543.SZ 行情（source: tencent; currency: CNY）\n\n"
            "| 日期 | 开盘 | 最高 | 最低 | 收盘 |\n"
            "| --- | --- | --- | --- | --- |\n"
            f"| {date_cell} | 7.90 | 8.50 | 7.90 | 8.20 |\n"
        )
        result = ledger.validate_final_answer(draft)
        assert result.valid is True, (date_cell, result.issues)


def test_year_less_date_still_rejects_a_wrong_quote(tmp_path: Path) -> None:
    """Matching the day must not stop the value from being checked (#983).

    Resolving the date is what lets the comparison happen at all; it must not
    become a way to pass without one.
    """
    ledger = _screened_ledger(tmp_path)

    draft = (
        "000543.SZ 行情（source: tencent; currency: CNY）\n\n"
        "| 日期 | 开盘 | 最高 | 最低 | 收盘 |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| 08-01 | 7.90 | 8.50 | 7.90 | 42.00 |\n"
    )
    result = ledger.validate_final_answer(draft)

    assert result.valid is False
    assert "numeric_claim_conflict" in {issue["code"] for issue in result.issues}


def test_a_date_that_names_a_different_day_is_still_unavailable(tmp_path: Path) -> None:
    """Loosening the year must not collapse distinct trading days together."""
    ledger = _screened_ledger(tmp_path)

    draft = (
        "000543.SZ 行情（source: tencent; currency: CNY）\n\n"
        "| 日期 | 开盘 | 最高 | 最低 | 收盘 |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| 07-15 | 7.90 | 8.50 | 7.90 | 8.20 |\n"
    )
    result = ledger.validate_final_answer(draft)

    assert result.valid is False
    assert "numeric_claim_unavailable" in {issue["code"] for issue in result.issues}


# ---------------------------------------------------------------------------
# #983: a trading plan quotes levels it does not claim to have observed.
#
# The committee report attached to that issue was refused for its own entry
# triggers and target zones. With no price evidence yet in the parent session
# they came back as numeric_claim_unavailable; once the run fetched prices the
# same numbers came back as numeric_claim_conflict. One false positive, two
# codes.
# ---------------------------------------------------------------------------

_PLAN_LEVELS_FROM_983 = [
    "- **转多信号：** 收盘 ≥6.45 且量 ≥35M手",
    "- **转空强化：** 收盘 <5.36 且 3 日不收复 → 年线 4.63 成目标区",
    "| B 破位空 | 任意收盘 <5.36 | 收盘 ≥5.75 且量 ≥20M手 |",
    "目标位 6.80，止损 5.20",
    "若收盘 5.36 则减仓",
    "target price 6.80 with stop-loss 5.20",
]


@pytest.mark.parametrize("segment", _PLAN_LEVELS_FROM_983, ids=range(len(_PLAN_LEVELS_FROM_983)))
def test_plan_levels_are_not_read_as_observed_price_claims(segment: str) -> None:
    """A trigger, a target and a hypothesis assert nothing about observed data."""
    assert GroundingLedger._numbers_without_dates_or_percent(segment) == []


# The other side of the same guard. Every entry here is an assertion about what
# the instrument did, and each must survive the mask above — otherwise the
# relaxation is a way to state a price without being checked.
_ASSERTIONS_THAT_MUST_STAY_CHECKED = [
    ("8/5 收盘 5.97", [5.97]),
    ("现价 5.97", [5.97]),
    ("收盘价为 6.03", [6.03]),
    ("the close was 6.03", [6.03]),
    # Span-local: the target is masked, the quote beside it is not.
    ("现价 5.97，目标位 6.45", [5.97]),
    # A conditional opener must not reach back over a quote already made.
    ("收盘 6.03，若跌破 5.36 减仓", [6.03]),
    ("开盘 6.80 最高 7.18 最低 6.68", [6.80, 7.18, 6.68]),
]


@pytest.mark.parametrize(
    "segment,expected",
    _ASSERTIONS_THAT_MUST_STAY_CHECKED,
    ids=[c[0][:24] for c in _ASSERTIONS_THAT_MUST_STAY_CHECKED],
)
def test_plan_level_mask_leaves_observed_quotes_checked(
    segment: str, expected: list[float],
) -> None:
    assert GroundingLedger._numbers_without_dates_or_percent(segment) == expected


# A currency token between the anchor and the number used to break every
# prospective branch: "收盘 <$2.86" left 2.86 to be compared against observed
# OHLC, "目标位 $6.80" left 6.8, and "trigger at $119.68" left 119.68. These
# are levels, not observed quotes, so each must mask entirely.
_CURRENCY_PREFIXED_PLAN_LEVELS = [
    "收盘 <$2.86",
    "目标位 $6.80，止损位 C$5.20",
    "trigger at $119.68",
    "支撑位 $190.12",
    "target price of $6.80",
    "收盘 ≥ $135 且低点 > $119.68",
]


@pytest.mark.parametrize(
    "segment", _CURRENCY_PREFIXED_PLAN_LEVELS, ids=range(len(_CURRENCY_PREFIXED_PLAN_LEVELS))
)
def test_currency_prefixed_plan_levels_are_not_read_as_observed_prices(segment: str) -> None:
    """A currency-prefixed trigger or target is prospective, not observed."""
    assert GroundingLedger._numbers_without_dates_or_percent(segment) == []


# A historical reference names a price the instrument once traded at. The
# SPCX.US weekly plan quoted "6/16 ATH 225.64" next to the 8/12 high 149.60;
# 225.64 fell outside the session's observed OHLC range (105.11–149.6) and was
# rejected as a conflict even though it is a reference, not a current quote.
_REFERENCE_LEVEL_SEGMENTS = [
    ("8/12 高 149.60 为 6/16 ATH 225.64 以来最高", [149.60]),
    ("8/12 高 149.60 为 6/16 历史高点 225.64 以来最高", [149.60]),
    ("8/12 高 149.60 为 6/16 all-time high 225.64 以来最高", [149.60]),
    ("52W 高 543.14", []),
    ("52-week low of $190.12", []),
    ("52W low (C$7.27)", []),
    ("历史最低 $60.82", []),
    ("ATH (C$7.31)", []),
]


@pytest.mark.parametrize(
    "segment,expected",
    _REFERENCE_LEVEL_SEGMENTS,
    ids=[c[0][:28] for c in _REFERENCE_LEVEL_SEGMENTS],
)
def test_reference_levels_are_not_read_as_observed_price_claims(
    segment: str, expected: list[float],
) -> None:
    """An ATH/52-week/historical extreme is a reference, not a current quote."""
    assert GroundingLedger._numbers_without_dates_or_percent(segment) == expected


# A validation report cites a plan file by line number ("~line 206",
# "第 206 行"). The number is a document location, not a price, and was
# compared against observed OHLC as a claim before this mask existed.
_LINE_REFERENCE_SEGMENTS = [
    "**文档 ~line 206「8/12 高 149.60 为 6/16 ATH 225.64 以来最高」不成立",
    "line 206",
    "lines 206-208",
    "第 206 行",
    "第 206–208 行",
    "行 206",
]


@pytest.mark.parametrize(
    "segment", _LINE_REFERENCE_SEGMENTS, ids=range(len(_LINE_REFERENCE_SEGMENTS))
)
def test_line_number_references_are_not_read_as_price_claims(segment: str) -> None:
    """A line citation is a document location, not an observed price."""
    if segment.startswith("**文档"):
        # The quoted 149.60 beside the line citation stays checked.
        assert GroundingLedger._numbers_without_dates_or_percent(segment) == [149.6]
    else:
        assert GroundingLedger._numbers_without_dates_or_percent(segment) == []


# Validation summaries count findings: "1 项事实错误", "2 项不一致", and
# "16 个交易日" are count nouns, not prices. The count survived extraction
# and was rejected against the observed OHLC range before 项/个交易日 joined
# the quantity units.
_COUNT_NOUN_SEGMENTS = [
    ("- ❌ **1 项事实错误**:", []),
    ("⚠️ **2 项不一致**", []),
    ("3 项", []),
    ("16 个交易日", []),
    # 149.60 is masked here too: "高点高于 149.60" is a comparison level.
    ("6/17–7/10 有 16 个交易日高点高于 149.60", []),
]


@pytest.mark.parametrize(
    "segment,expected",
    _COUNT_NOUN_SEGMENTS,
    ids=[c[0][:22] for c in _COUNT_NOUN_SEGMENTS],
)
def test_count_nouns_are_not_read_as_price_claims(
    segment: str, expected: list[float],
) -> None:
    """项/个交易日 counts are quantities, not prices."""
    assert GroundingLedger._numbers_without_dates_or_percent(segment) == expected


_SINCE_REFERENCE_SEGMENTS = [
    ("正确为 7/10(150.57)以来最高", []),
    ("收 146.15 为 7/9(收 152.16)以来最高", [146.15]),
    ("highest since 7/10 (150.57)", []),
    # The current bar's own high is not a since-reference and stays checked.
    ("8/12 高 149.60 为 6/16 ATH 225.64 以来最高", [149.6]),
]


@pytest.mark.parametrize(
    "segment,expected",
    _SINCE_REFERENCE_SEGMENTS,
    ids=[c[0][:24] for c in _SINCE_REFERENCE_SEGMENTS],
)
def test_since_references_are_not_read_as_observed_price_claims(
    segment: str, expected: list[float],
) -> None:
    """A date-anchored "highest since" value is a reference, not a quote."""
    assert GroundingLedger._numbers_without_dates_or_percent(segment) == expected


_NUMBERED_HEADING_SEGMENTS = [
    "### 6. 关键价位/旁证核验",
    "## 12. 结论",
    "# 3. 身份与数据源",
    "### 8/13 周中判定",
    # The section number masks; the observed quote beside it stays checked.
    ("### 6. 8/12 高 149.60 为 6/16 ATH 以来最高", [149.6]),
]


@pytest.mark.parametrize(
    "segment", _NUMBERED_HEADING_SEGMENTS, ids=range(len(_NUMBERED_HEADING_SEGMENTS))
)
def test_numbered_headings_are_not_read_as_price_claims(segment: str) -> None:
    """A markdown heading number is a section index, not a price."""
    if isinstance(segment, tuple):
        segment, expected = segment
        assert GroundingLedger._numbers_without_dates_or_percent(segment) == expected
    else:
        assert GroundingLedger._numbers_without_dates_or_percent(segment) == []


_RATIO_AND_FX_SEGMENTS = [
    ("TO 报价实际是按 6:1 平价锚定的", []),
    ("25/25 行 OHLCV、25/25 项派生百分比、7/7 日 CDR 6:1 折算", []),
    ("远小于当前 USD/CAD≈1.36 的量级", []),
    ("汇率 1.36", []),
    # `EUR/USD` is this project's canonical forex symbol, so an asserted pair
    # rate is a quote and stays checked; only an approximated conversion basis
    # is masked. Masking both would let an invented FX rate through the gate.
    ("usd/cad=1.36", [1.36]),
    ("USD/CAD 1.36", [1.36]),
    ("USD/CAD ≈ 1.36", []),
]


@pytest.mark.parametrize(
    "segment,expected",
    _RATIO_AND_FX_SEGMENTS,
    ids=[c[0][:24] for c in _RATIO_AND_FX_SEGMENTS],
)
def test_ratios_and_fx_rates_are_not_read_as_price_claims(
    segment: str, expected: list[float],
) -> None:
    """A conversion ratio or forex rate is not an instrument quote."""
    assert GroundingLedger._numbers_without_dates_or_percent(segment) == expected


def test_plan_level_mask_does_not_shield_a_wrong_quote_end_to_end(tmp_path: Path) -> None:
    """The end-to-end gate still rejects a fabricated quote beside a plan level."""
    ledger = _screened_ledger(tmp_path)

    result = ledger.validate_final_answer(
        "000543.SZ 收盘价 42.00 CNY，目标位 45.00（source: tencent）"
    )

    assert result.valid is False
    assert "numeric_claim_conflict" in {issue["code"] for issue in result.issues}


def test_plan_level_alone_reaches_a_valid_answer(tmp_path: Path) -> None:
    """A plan stated without quoting an observed price passes the numeric gate."""
    ledger = _screened_ledger(tmp_path)

    result = ledger.validate_final_answer(
        "000543.SZ 收盘价 8.20 CNY（source: tencent）。"
        "转多信号：收盘 ≥9.10；转空强化：收盘 <7.40 且 3 日不收复 → 目标位 6.90。"
    )

    assert result.valid is True, result.issues


def _spcx_us_ledger(tmp_path: Path) -> GroundingLedger:
    """A ledger that locked SPCX.US and observed 8/7–8/12 OHLC bars."""
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="以 SPCX.US（纳斯达克，SpaceX 本体）作为美股侧参考",
    )
    query = "SPCX.US"
    ledger.authorize_tool_call(
        "search_symbol",
        {"query": query},
        batch_authorized_symbols=ledger.authorized_symbols,
        call_id="resolve",
    )
    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": query},
        result=_resolver_payload(symbol="SPCX.US", query=query),
        call_id="resolve",
        success=True,
    )
    payload = json.dumps(
        {
            "SPCX.US": [
                {
                    "trade_date": "2026-08-07",
                    "open": 114.97,
                    "high": 133.48,
                    "low": 114.53,
                    "close": 133.11,
                    "volume": 242130700,
                },
                {
                    "trade_date": "2026-08-10",
                    "open": 134.95,
                    "high": 139.26,
                    "low": 130.17,
                    "close": 138.74,
                    "volume": 169934300,
                },
                {
                    "trade_date": "2026-08-11",
                    "open": 138.66,
                    "high": 139.98,
                    "low": 130.50,
                    "close": 133.29,
                    "volume": 108900600,
                },
                {
                    "trade_date": "2026-08-12",
                    "open": 135.05,
                    "high": 149.60,
                    "low": 134.01,
                    "close": 146.15,
                    "volume": 165771792,
                },
            ],
            "_provenance": {
                "SPCX.US": {
                    "source": "yahoo",
                    "requested_source": "auto",
                    "detected_source": "yahoo",
                    "fallback_used": False,
                    "currency_conversion": "none",
                }
            },
        },
        ensure_ascii=False,
    )
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={"codes": ["SPCX.US"]},
        result=payload,
        call_id="prices",
        success=True,
    )
    return ledger


def test_reference_level_and_currency_thresholds_pass_end_to_end(tmp_path: Path) -> None:
    """The SPCX.US verdict prose passes once references and thresholds mask."""
    ledger = _spcx_us_ledger(tmp_path)

    result = ledger.validate_final_answer(
        "SPCX.US 8/10 收 138.74 USD、8/12 高 149.60 USD（source: yahoo）。"
        "8/12 高 149.60 为 6/16 ATH 225.64 以来最高；"
        "8/10 收盘 138.74 ≥ $135 且 ≥ $119.68 触发成立。"
    )

    assert result.valid is True, result.issues


def test_validation_summary_with_counts_and_line_cites_passes_end_to_end(
    tmp_path: Path,
) -> None:
    """A validation verdict naming counts and line citations passes the gate."""
    ledger = _spcx_us_ledger(tmp_path)

    result = ledger.validate_final_answer(
        "SPCX.US 核验(USD, source: yahoo):❌ 1 项事实错误 — "
        "文档 ~line 206「8/12 高 149.60 为 6/16 ATH 以来最高」不成立,"
        "6/17–7/10 有 16 个交易日高点高于 149.60,正确为 7/10(150.57)以来最高。"
    )

    assert result.valid is True, result.issues


def _shanghai_shortlist() -> str:
    """One Shanghai listing as the two sources actually publish it."""
    return _resolver_payload(
        candidates=[
            {
                "symbol": "600519.SH",
                "name": "贵州茅台",
                "market": "cn",
                "type": "沪A",
                "source": "eastmoney",
            },
            {
                "symbol": "600519.SS",
                "name": "Kweichow Moutai Co Ltd",
                "market": "cn",
                "type": "EQUITY",
                "source": "yahoo",
            },
        ],
        query="600519",
    )


def test_shanghai_ticker_resolves_to_one_locked_identity(tmp_path: Path) -> None:
    """Eastmoney's .SH and Yahoo's .SS describe one listing, so one lock."""
    ledger = GroundingLedger(run_dir=tmp_path, user_message="600519 现价多少")
    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": "600519"},
        result=_shanghai_shortlist(),
        call_id="resolve",
        success=True,
    )

    assert ledger.identity_status == "locked"
    assert ledger.authorized_symbols == {"600519.SH"}


def test_shanghai_lock_depends_on_symbol_canonicalization(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mutation guard: drop canonicalization and Shanghai dead-ends again."""
    monkeypatch.setattr(
        "src.agent.grounding._normalize_symbol",
        lambda value: str(value or "").strip().upper(),
    )
    ledger = GroundingLedger(run_dir=tmp_path, user_message="600519 现价多少")
    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": "600519"},
        result=_shanghai_shortlist(),
        call_id="resolve",
        success=True,
    )

    assert ledger.identity_status == "ambiguous"
    assert ledger.authorized_symbols == set()


def test_zero_candidates_with_a_skipped_source_are_not_found(tmp_path: Path) -> None:
    """A source that cannot serve the query shape does not block the answer.

    The counterpart — a source that actually failed — is covered by
    ``test_single_clean_not_found_source_is_not_enough_for_private_routing``,
    which must keep reporting ``invalidated``.
    """
    ledger = GroundingLedger(run_dir=tmp_path, user_message="这家公司现在股价多少")
    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": "某某不存在公司"},
        result=json.dumps(
            {
                "ok": True,
                "source": "symbol_search",
                "data": {
                    "query": "某某不存在公司",
                    "count": 0,
                    "candidates": [],
                    "sources": {
                        "eastmoney": "ok",
                        "yahoo": "skipped: non-ASCII query is not supported",
                    },
                },
            },
            ensure_ascii=False,
        ),
        call_id="resolve",
        success=True,
    )

    assert ledger.identity_status == "not_found"
    assert ledger.validate_final_answer("没有查到这家公司，无法给出结论。").valid is True


def test_a_failed_side_query_does_not_retract_a_locked_identity(
    tmp_path: Path,
) -> None:
    """One flaky resolver call must not end the run's ability to answer."""
    ledger = GroundingLedger(run_dir=tmp_path, user_message="茅台现价多少")
    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": "茅台"},
        result=json.dumps({"ok": False, "error": "timeout"}),
        call_id="flaky",
        success=False,
    )
    assert ledger.identity_status == "invalidated"

    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": "贵州茅台"},
        result=_resolver_payload("600519.SH", query="贵州茅台"),
        call_id="retry",
        success=True,
    )

    assert ledger.identity_status == "locked"
    assert ledger.authorize_tool_call(
        "get_market_data",
        {"codes": ["600519.SH"]},
        batch_authorized_symbols=ledger.authorized_symbols,
        batch_identity_status=ledger.identity_status,
        call_id="prices",
    ).allowed is True


def test_a_conflict_outranks_a_lock_from_another_query(tmp_path: Path) -> None:
    """A contradiction is a fact about the data, so a lock cannot mask it."""
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="对比 600519.SH 和 AAPL.US 的现价",
    )
    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": "600519.SH"},
        result=_resolver_payload("600519.SZ", query="600519.SH"),
        call_id="venue-swap",
        success=True,
    )

    assert ledger.identity_status == "conflicting"


def _cny_ledger(tmp_path: Path) -> GroundingLedger:
    """A ledger holding one Shanghai quote sourced from yahoo, priced in CNY."""
    ledger = GroundingLedger(run_dir=tmp_path, user_message="562500.SH 现价多少")
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={"codes": ["562500.SH"]},
        result=_market_payload(),
        call_id="prices",
        success=True,
    )
    return ledger


def test_a_chinese_answer_may_name_its_source_and_currency_in_chinese(
    tmp_path: Path,
) -> None:
    """The answer follows the user's language; the gate must read that language."""
    result = _cny_ledger(tmp_path).validate_final_answer(
        "562500.SH 最新收盘价 1.171 元，数据来源：雅虎财经。"
    )

    assert result.valid is True, result.issues


def test_another_currencys_yuan_does_not_satisfy_a_cny_requirement(
    tmp_path: Path,
) -> None:
    """A bare 元 counts for CNY only when no other currency's character owns it."""
    result = _cny_ledger(tmp_path).validate_final_answer(
        "562500.SH 最新收盘价 1.171 港元，数据来源：雅虎财经。"
    )

    assert result.valid is False
    assert "currency_not_surfaced" in {issue["code"] for issue in result.issues}


def test_an_unnamed_source_is_still_reported(tmp_path: Path) -> None:
    """Accepting a localized provider name is not accepting no provider name."""
    result = _cny_ledger(tmp_path).validate_final_answer("562500.SH 最新收盘价 1.171 元。")

    assert result.valid is False
    assert "data_source_not_surfaced" in {issue["code"] for issue in result.issues}


def _comparison_ledger(tmp_path: Path) -> GroundingLedger:
    """A ledger holding quotes for two instruments, as a comparison run does."""
    ledger = GroundingLedger(
        run_dir=tmp_path,
        user_message="对比 562500.SH 与 AAPL.US 现价",
    )
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={"codes": ["562500.SH"]},
        result=_market_payload(),
        call_id="cn-prices",
        success=True,
    )
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={"codes": ["AAPL.US"]},
        result=_market_payload("AAPL.US"),
        call_id="us-prices",
        success=True,
    )
    return ledger


def test_a_comparison_naming_its_subject_by_name_is_valid(tmp_path: Path) -> None:
    """Prose that identifies its subject in words must not be refused."""
    result = _comparison_ledger(tmp_path).validate_final_answer(
        "## 562500.SH vs AAPL.US（来源 yahoo）\n"
        "562500.SH 收盘价 1.171 元。\n"
        "苹果的收盘价是 1.171 美元，两者收在同一水平。"
    )

    assert result.valid is True, result.issues


def test_a_comparison_with_an_invented_quote_is_still_rejected(
    tmp_path: Path,
) -> None:
    """Checking against the union of observed quotes is not checking nothing."""
    result = _comparison_ledger(tmp_path).validate_final_answer(
        "## 562500.SH vs AAPL.US（来源 yahoo）\n"
        "562500.SH 收盘价 1.171 元。\n"
        "苹果的收盘价是 999.99 美元。"
    )

    assert result.valid is False
    assert {"numeric_claim_conflict", "numeric_claim_unavailable"} & {
        issue["code"] for issue in result.issues
    }


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (
            "什么是市盈率估值法？请解释一下原理",
            "市盈率是市值与净利润的比值，用于横向比较同行业公司的相对贵贱。",
        ),
        (
            "explain how to trade using RSI",
            "RSI above 70 is conventionally read as overbought, below 30 as oversold.",
        ),
    ],
)
def test_a_conceptual_question_reaches_its_answer(
    tmp_path: Path,
    question: str,
    answer: str,
) -> None:
    """A run that never named an instrument has no identity to get wrong.

    The trigger phrase is matched against the user message, so these questions
    demanded a locked identity that no correct answer could ever supply.
    """
    ledger = GroundingLedger(run_dir=tmp_path, user_message=question)

    assert ledger.validate_final_answer(answer).valid is True


@pytest.mark.parametrize(
    "answer",
    [
        "贵州茅台现价约 1300 元，建议买入。",
        "600519.SH 收盘价 1300.00 元（source: tencent），建议买入。",
    ],
)
def test_an_unevidenced_price_is_still_rejected_without_any_tool_call(
    tmp_path: Path,
    answer: str,
) -> None:
    """Relaxing the identity check must not license a remembered quote."""
    ledger = GroundingLedger(run_dir=tmp_path, user_message="茅台适合买入吗")

    result = ledger.validate_final_answer(answer)

    assert result.valid is False
    assert {"numeric_claim_unavailable", "unsourced_symbol_figures"} & {
        issue["code"] for issue in result.issues
    }


def test_a_shortlist_answers_the_user_but_still_cannot_fetch_a_quote(
    tmp_path: Path,
) -> None:
    """#955 closed half of this: the skill loaded, the answer stayed blocked."""
    ledger = GroundingLedger(run_dir=tmp_path, user_message="推荐几只低估值的高股息A股")
    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": "高股息"},
        result=_resolver_payload(
            candidates=[
                {"symbol": "601398.SH", "name": "工商银行", "source": "eastmoney"},
                {"symbol": "600028.SH", "name": "中国石化", "source": "eastmoney"},
            ],
            query="高股息",
        ),
        call_id="screen",
        success=True,
    )

    assert ledger.identity_status == "ambiguous"
    assert ledger.validate_final_answer(
        "候选清单命中多个标的，请确认你要看哪一只，我再去取行情。"
    ).valid is True
    assert ledger.authorize_tool_call(
        "get_market_data",
        {"codes": ["601398.SH"]},
        batch_authorized_symbols=ledger.authorized_symbols,
        batch_identity_status=ledger.identity_status,
        call_id="prices",
    ).allowed is False


def _large_cap_ledger(tmp_path: Path) -> GroundingLedger:
    """A ledger holding a quote large enough to be written with separators."""
    ledger = GroundingLedger(run_dir=tmp_path, user_message="600519.SH 收盘价多少")
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={"codes": ["600519.SH"]},
        result=json.dumps(
            {
                "600519.SH": [
                    {
                        "trade_date": "2026-08-07",
                        "open": 1308.66,
                        "high": 1315.28,
                        "low": 1301.00,
                        "close": 1309.22,
                        "volume": 24976.0,
                    }
                ],
                "_provenance": {
                    "600519.SH": {
                        "source": "tencent",
                        "requested_source": "auto",
                        "currency_conversion": "none",
                    }
                },
            }
        ),
        call_id="prices",
        success=True,
    )
    return ledger


def test_a_grouped_price_is_not_split_into_a_bogus_claim(tmp_path: Path) -> None:
    """"¥1,309.22" must stay one number when the clause is split.

    The comma is both a clause separator and a thousands separator, and the
    split ran first, leaving a clause ending in "¥1". That 1 was compared
    against the observed 1300.01–1363.35 range and rejected — which is every
    price above 999 written the ordinary way.
    """
    result = _large_cap_ledger(tmp_path).validate_final_answer(
        "贵州茅台 600519.SH 最近一个交易日的收盘价为 ¥1,309.22，数据来源：腾讯行情。"
    )

    assert result.valid is True, result.issues


def test_a_grouped_price_that_contradicts_evidence_is_still_rejected(
    tmp_path: Path,
) -> None:
    """Keeping the group together is not the same as skipping the check."""
    result = _large_cap_ledger(tmp_path).validate_final_answer(
        "贵州茅台 600519.SH 最近一个交易日的收盘价为 ¥1,888.88，数据来源：腾讯行情。"
    )

    assert result.valid is False
    assert "numeric_claim_conflict" in {issue["code"] for issue in result.issues}


def test_a_clause_comma_still_separates_clauses(tmp_path: Path) -> None:
    """Only a real thousands group is protected, not every comma."""
    result = _large_cap_ledger(tmp_path).validate_final_answer(
        "600519.SH 数据来源：腾讯行情, 收盘价 ¥1,888.88 元。"
    )

    assert result.valid is False
    assert "numeric_claim_conflict" in {issue["code"] for issue in result.issues}


@pytest.mark.parametrize("query", ["贵州茅台", "ZZZZ.V"])
def test_every_resolver_skip_marker_is_understood_as_a_non_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    query: str,
) -> None:
    """Lock the cross-module contract for "this source cannot serve this query".

    The resolver skips Yahoo for a non-ASCII query and Eastmoney for a Canadian
    one. This ledger recognizes a non-failure only by the status prefix, so a
    second spelling on the tool side silently turns "not listed" into a blocking
    ``invalidated`` identity — which is exactly what an "unsupported: ..." status
    did before the two were unified.
    """
    from src.tools import symbol_search_tool as resolver

    monkeypatch.setattr(resolver.eastmoney_client, "get_json", lambda *a, **k: {})
    monkeypatch.setattr(resolver.yahoo_client, "search", lambda *a, **k: [])

    result = resolver.SymbolSearchTool().execute(query=query)
    statuses = json.loads(result)["data"]["sources"]
    assert any(value.startswith("skipped:") for value in statuses.values()), statuses

    ledger = GroundingLedger(run_dir=tmp_path, user_message="这家公司现在股价多少")
    ledger.ingest_tool_result(
        tool_name="search_symbol",
        arguments={"query": query},
        result=result,
        call_id="resolve",
        success=True,
    )

    assert ledger.identity_status == "not_found"
    assert ledger.validate_final_answer("没有查到这家公司，无法给出结论。").valid is True


@pytest.mark.parametrize(
    ("symbol", "written"),
    [("562500.SH", "¥1.171"), ("PDI.TO", "C$1.171")],
)
def test_a_currency_symbol_counts_as_naming_the_currency(
    tmp_path: Path,
    symbol: str,
    written: str,
) -> None:
    """A model writes a quote as ¥ or C$, not as the ISO code."""
    ledger = GroundingLedger(run_dir=tmp_path, user_message=f"{symbol} 现价多少")
    ledger.ingest_tool_result(
        tool_name="get_market_data",
        arguments={"codes": [symbol]},
        result=_market_payload(symbol),
        call_id="prices",
        success=True,
    )

    result = ledger.validate_final_answer(
        f"{symbol} 最新收盘价 {written}，数据来源：雅虎财经。"
    )

    assert result.valid is True, result.issues


def test_price_validation_ignores_markdown_ordered_list_markers(
    tmp_path: Path,
) -> None:
    """Line-leading ordered-list numbers are prose, not prices (#BUGS-1).

    A verdict written as a numbered Markdown list ("1. **原料药价格持续低迷**")
    must not let the marker "1." be parsed as a float and rejected against the
    observed OHLC range as a numeric_claim_conflict.
    """
    ledger = _screened_ledger(tmp_path)
    symbol = "000543.SZ"  # populated by _screened_ledger

    for draft in (
        f"1. **原料药价格持续低迷**，{symbol} 现价 8.20 CNY（source: tencent）",
        f"1. 原料药价格持续低迷\n2. 板块持续走强\n3. 建议关注 {symbol} 收盘价 8.20 CNY（source: tencent）",
        f"  1. 第一项描述\n  2. 第二项描述，{symbol} 收盘价 8.20 CNY（source: tencent）",
        f"结论如下：\n1) 原料药承压，{symbol} 8.20 CNY 可建仓（source: tencent）",
    ):
        result = ledger.validate_final_answer(draft)
        assert result.valid is True, (draft, result.issues)


def test_markdown_list_marker_mask_does_not_weaken_contradiction_check(
    tmp_path: Path,
) -> None:
    """Masking list markers must not shield a genuinely out-of-range quote (#BUGS-1).

    A wrong quote sitting in a numbered list item is still caught, so the mask is
    span-local: it removes only the marker, not a contradicted price that follows.
    """
    ledger = _screened_ledger(tmp_path)
    symbol = "000543.SZ"

    result = ledger.validate_final_answer(
        f"1. 原料药价格持续低迷，{symbol} 收盘价 42.00 CNY（source: tencent）"
    )

    codes = [issue["code"] for issue in result.issues]
    assert "numeric_claim_conflict" in codes
    assert [issue["value"] for issue in result.issues if issue["code"] == "numeric_claim_conflict"] == [42.0]


@pytest.mark.parametrize(
    "segment",
    [
        "买入股数 = 初始资金 × (1 - 单边成本率) / 期初收盘价",
        "期末市值 = 买入股数 × 期末收盘价 × (1 - fee_rate)",
        "net proceeds = shares * closing price * (1 - transaction_rate)",
    ],
)
def test_rate_formula_identity_is_not_read_as_a_price(segment: str) -> None:
    """The identity in ``1 - rate`` is arithmetic, not a one-unit quote."""
    assert GroundingLedger._numbers_without_dates_or_percent(segment) == []


def test_rate_formula_mask_does_not_hide_an_observed_one_unit_quote() -> None:
    """A genuine price of 1 remains checked outside a rate expression."""
    assert GroundingLedger._numbers_without_dates_or_percent("closing price = 1 CNY") == [1.0]


def test_in_text_decimal_survives_list_marker_mask(
    tmp_path: Path,
) -> None:
    """An ordinary decimal like 1.5 (digit after the dot) is never a list marker (#BUGS-1).

    The mask only matches a digit run at line start followed by "." or ")" and
    whitespace, so a genuine in-text decimal must remain a candidate price.
    """
    ledger = _screened_ledger(tmp_path)
    symbol = "000543.SZ"

    for draft in (
        f"{symbol} 目标价 1.5 CNY，收盘价 8.20 CNY（source: tencent）",
        f"{symbol} 变动 0.03 CNY，收盘价 8.20 CNY（source: tencent）",
    ):
        result = ledger.validate_final_answer(draft)
        assert result.valid is True, (draft, result.issues)


class TestTheResolverPicksTheListingTheUserMeans:
    """"What's the situation with walmart stock?" locked a Milan listing.

    `search_symbol("walmart")` resolved to `1WMT.MI` on Borsa Italiana, so
    `get_stock_news`, `get_market_data`, `get_stock_profile` and
    `technical_indicators` were all refused as venue rewrites when the model
    asked for WMT, and the answer collapsed to the fail-closed summary.
    Run 20260821_181219_68_43a3e7.

    The cause was a string technicality: the Milan listing is named exactly
    "Walmart", while the NMS primary is "Walmart Inc." — so the foreign line
    was the ONLY exact name match and won outright, ahead of the candidate
    carrying Walmart's SEC registrant id.
    """

    CANDIDATES = [
        {"symbol": "GJO.US", "name": "STRATS Trust For Wal-Mart Store",
         "cik": "0001340909", "market": "us", "source": "eastmoney"},
        {"symbol": "WMT.US", "name": "Walmart Inc.", "cik": "0000104169",
         "exchange": "NMS", "market": "us", "source": "yahoo"},
        {"symbol": "WMT.MU", "name": "Walmart Inc.                  R",
         "exchange": "MUN", "market": "global", "source": "yahoo"},
        {"symbol": "WMT.MX", "name": "WALMART INC", "exchange": "MEX",
         "market": "global", "source": "yahoo"},
        {"symbol": "1WMT.MI", "name": "Walmart", "exchange": "MIL",
         "market": "global", "source": "yahoo"},
    ]

    @pytest.mark.parametrize("query", ["walmart", "Walmart Inc", "WMT"])
    def test_a_us_mega_cap_resolves_to_its_home_listing(self, query: str) -> None:
        chosen = GroundingLedger._choose_candidate(query, self.CANDIDATES)
        assert chosen is not None, "left unresolved, so every consumer call stays blocked"
        assert chosen["symbol"] == "WMT.US"

    def test_a_foreign_only_query_still_resolves(self) -> None:
        """The US preference is a filter, not a hardcode: with no US candidate
        on offer the resolver behaves exactly as before."""
        foreign = [c for c in self.CANDIDATES if c["symbol"] == "1WMT.MI"]
        assert GroundingLedger._choose_candidate("walmart", foreign)["symbol"] == "1WMT.MI"

    def test_a_genuine_ambiguity_is_still_refused(self) -> None:
        """The protection the name rule must not cost: where the query really
        does name two listings, neither is guessed at.

        Alphabet's two share classes are both registrant-corroborated and both
        named "Alphabet Inc." -- nothing in the evidence separates them, so
        refusing is the honest answer. Confirmed against the live resolver:
        `google` and `alphabet` both still return no lock.
        """
        rivals = [
            {"symbol": "GOOG.US", "name": "Alphabet Inc.", "cik": "0001652044", "market": "us"},
            {"symbol": "GOOGL.US", "name": "Alphabet Inc.", "cik": "0001652044", "market": "us"},
        ]
        assert GroundingLedger._choose_candidate("alphabet", rivals) is None

    def test_a_namesake_is_not_an_ambiguity(self) -> None:
        """A company that merely SHARES A FIRST WORD is not a rival.

        This is what a prefix test cannot do and stripping corporate forms can:
        "Apple Inc." reduces to `apple` while "Apple Hospitality REIT" reduces
        to `applehospitalityreit`. Refusing here was a real cost -- the operator
        asked about Apple and got a disambiguation prompt naming a hotel REIT.
        """
        rivals = [
            {"symbol": "AAPL.US", "name": "Apple Inc.", "cik": "0000320193", "market": "us"},
            {"symbol": "APLE.US", "name": "Apple Hospitality REIT", "cik": "0001418121", "market": "us"},
        ]
        assert GroundingLedger._choose_candidate("apple", rivals)["symbol"] == "AAPL.US"

    @pytest.mark.parametrize(
        ("query", "expected", "rivals"),
        [
            # Eastmoney answers a brand name with every fund carrying it. The
            # issuer's own listing is the one whose name is JUST the brand once
            # "Corporation"/"Group"/"Inc" are removed.
            ("target", "TGT.US", [
                {"symbol": "TH.US", "name": "Target Hospitality Corp",
                 "cik": "0001712189", "market": "us"},
                {"symbol": "TGT.US", "name": "Target Corporation",
                 "cik": "0000027419", "market": "us"},
            ]),
            ("intel", "INTC.US", [
                {"symbol": "IDN.US", "name": "Intellicheck Inc",
                 "cik": "0001040896", "market": "us"},
                {"symbol": "NTLA.US", "name": "Intellia Therapeutics Inc",
                 "cik": "0001652130", "market": "us"},
                {"symbol": "INTC.US", "name": "Intel Corporation",
                 "cik": "0000050863", "market": "us"},
            ]),
            ("goldman sachs", "GS.US", [
                {"symbol": "AAAU.US", "name": "Goldman Sachs Physical Gold ETF",
                 "cik": "0001708646", "market": "us"},
                {"symbol": "GSBD.US", "name": "Goldman Sachs BDC Inc",
                 "cik": "0001572694", "market": "us"},
                {"symbol": "GS.US", "name": "Goldman Sachs Group, Inc. (The)",
                 "cik": "0000886982", "market": "us"},
            ]),
        ],
    )
    def test_the_issuer_wins_over_products_carrying_its_brand(
        self, query: str, expected: str, rivals: list[dict[str, object]]
    ) -> None:
        chosen = GroundingLedger._choose_candidate(query, rivals)
        assert chosen is not None, "left unresolved, so every consumer call stays blocked"
        assert chosen["symbol"] == expected

    def test_a_translated_name_still_resolves_by_its_english_one(self) -> None:
        """Eastmoney names AAPL.US "苹果"; the merge keeps Yahoo's spelling too.

        Without `also_named` the only name on the row was the Chinese one, so
        an English query could not match the very symbol both sources agreed
        on.
        """
        rivals = [
            {"symbol": "AAPL.US", "name": "苹果", "also_named": ["Apple Inc."],
             "cik": "0000320193", "also_from": ["yahoo"], "market": "us"},
            {"symbol": "AAPL26.US", "name": "Apple Inc Notes 2026", "market": "us"},
        ]
        assert GroundingLedger._choose_candidate("apple", rivals)["symbol"] == "AAPL.US"


class TestARichAnswerIsNotRejectedFigureByFigure:
    """"why walmart stock went down?" collapsed to the fail-closed fallback.

    Three drafts were rejected. Every rejected claim was a number a tool in
    that same run had returned — analyst counts, option strikes, open
    interest, a revenue line, an analyst target — each compared against WMT's
    observed quote band and called a conflict, because the price comparison is
    the only one the ledger had. Run 20260821_181307_65_15c285.
    """

    @staticmethod
    def _ledger(tmp_path):
        ledger = GroundingLedger(run_dir=tmp_path, user_message="why did walmart stock go down?")
        ledger.ingest_tool_result(
            tool_name="get_market_data",
            arguments={"symbol": "WMT.US"},
            result=json.dumps({
                "WMT.US": [{"date": "2026-08-21", "open": 104.0, "high": 106.0,
                            "low": 102.99, "close": 103.5}],
                "_provenance": {"WMT.US": {"source": "yahoo", "currency": "USD"}},
            }),
            call_id="c1", success=True,
        )
        ledger.ingest_tool_result(
            tool_name="get_options_chain",
            arguments={"symbol": "WMT.US"},
            result=json.dumps({"symbol": "WMT.US", "analysts": 34, "sell_ratings": 1,
                               "mean_target": 137.95, "revenue": 36499920315,
                               "strikes": [100.0, 105.0, 120.0, 130.0],
                               "put_open_interest": 37964}),
            call_id="c2", success=True,
        )
        return ledger

    @pytest.mark.parametrize("claim", [
        "**Strong Buy / Buy:** 34 analysts",
        "**Sell:** 1 analyst",
        "**Mean Target Price:** $137.95 USD",
        "Strike (USD): $120.00",
        "The heaviest Put Open Interest clusters at $105.00 (37964 contracts)",
        "Reported Value (USD): $36,499,920,315",
    ])
    def test_a_figure_a_tool_returned_is_not_a_conflict(self, tmp_path, claim: str) -> None:
        draft = f"WMT.US analysis (source: yahoo, quoted in USD).\n\n{claim}\n"
        result = self._ledger(tmp_path).validate_final_answer(draft)
        assert result.valid, result.issues

    def test_an_invented_quote_is_still_caught(self, tmp_path) -> None:
        """The protection this must not cost."""
        draft = "WMT.US (source: yahoo) current price is 366.19 USD.\n"
        result = self._ledger(tmp_path).validate_final_answer(draft)
        assert not result.valid

    def test_a_non_price_figure_cannot_license_a_quote(self, tmp_path) -> None:
        """34 is a real analyst count in this run; it is not a Walmart price."""
        draft = "WMT.US (source: yahoo) current price is 34 USD.\n"
        result = self._ledger(tmp_path).validate_final_answer(draft)
        assert not result.valid


class TestAnOptionPremiumIsNotTheUnderlyingsQuote:
    """The fail-closed answer read "WMT.US: 0.01-135.16 USD".

    `get_options_chain` returns one row per contract, each with a `last_price`
    -- and that leaf aliases straight onto the underlying's price scale. On run
    20260821_183306, 104 premia spanning 0.01-66.61 were filed as observed
    prices for WMT.US alongside a real quote band of 129-135.

    The visible cost is a band no reader can act on. The dangerous cost is that
    those 104 values sit on the SAME symbol's number line, so a fabricated
    figure anywhere in the low range can find a match within the contradiction
    check's tolerance. Excluding them tightens the gate.
    """

    @pytest.mark.parametrize(
        "path",
        [
            "data.calls[0].last_price",
            "data.puts[12].last_price",
            "data.options[3].price",
            "data.contracts[7].settle",
        ],
    )
    def test_a_contract_leg_is_not_comparable_price_evidence(self, path: str) -> None:
        assert _price_field_for_path(path) is None

    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            ("data.quote.last_price", "price"),
            ("data.quote[0].close", "close"),
            ("close", "close"),
            ("sma_200", "indicator_level"),
            ("trailing_stop", "trailing_stop"),
        ],
    )
    def test_the_underlyings_own_quote_is_untouched(
        self, path: str, expected: str
    ) -> None:
        """The exclusion is keyed on the contract container, not on the leaf --
        a quote that happens to be named `last_price` still counts."""
        assert _price_field_for_path(path) == expected


class TestAQueryThatOnlyMatchesTheTicker:
    """"What's the situation with google stock?" fired four blocked calls.

    `search_symbol("google")` locked nothing, so `get_market_data`,
    `get_stock_profile`, `get_stock_news` and `technical_indicators` were each
    refused in under a tenth of a second until the model re-searched "GOOGL".
    Name matching could not help: the resolver returns Alphabet as 谷歌-A and
    谷歌-C, and an English query cannot match a Chinese name.
    Run 20260821_184941_95_110446.
    """

    ALPHABET = [
        {"symbol": "GOOG.US", "name": "谷歌-C", "cik": "0001652044", "market": "us"},
        {"symbol": "GOOGL.US", "name": "谷歌-A", "cik": "0001652044", "market": "us"},
        {"symbol": "DEPW.US", "name": "Google DeepMind AI Lab Ecosystem", "market": "us"},
        {"symbol": "GGLL.US", "name": "Direxion Daily GOOGL Bull 2X", "market": "us"},
    ]

    @pytest.mark.parametrize("query,expected", [
        ("google", "GOOGL.US"),   # longest ticker prefix: GOOGL beats GOOG
        ("googl", "GOOGL.US"),
        ("goog", "GOOG.US"),      # and the shorter query still takes Class C
    ])
    def test_a_ticker_prefix_resolves_when_the_name_cannot(self, query, expected) -> None:
        chosen = GroundingLedger._choose_candidate(query, self.ALPHABET)
        assert chosen is not None, "unresolved, so every consumer call stays blocked"
        assert chosen["symbol"] == expected

    def test_an_uncorroborated_lookalike_cannot_win_on_its_ticker(self) -> None:
        """"Direxion Daily GOOGL Bull 2X" shares the root and is not Alphabet.
        Only a CIK-carrying candidate is eligible, so the ETF never competes."""
        etf_only = [c for c in self.ALPHABET if c["symbol"] in {"GGLL.US", "DEPW.US"}]
        assert GroundingLedger._choose_candidate("google", etf_only) is None

    def test_a_name_the_ticker_does_not_spell_stays_ambiguous(self) -> None:
        """"alphabet" prefixes neither ticker; guessing a share class off a
        name the tickers do not contain would be a coin flip."""
        assert GroundingLedger._choose_candidate("alphabet", self.ALPHABET) is None


class TestAggregatesAreNotSharePrices:
    """"What's the situation with google stock?" fell back on its fundamentals.

    Three drafts rejected, then the fail-closed summary, on figures like
    "$445.87B", "$121.68B" and "$4.06 Trillion" — each compared against GOOGL's
    PER-SHARE range. Worse, `_NUMBER_RE` backtracks on a magnitude suffix: the
    trailing letter fails its lookahead, so it re-matches the integer part and
    "445.87B" was read as the number 445. Run 20260821_185937_63_98d717.

    A figure in millions or billions has nothing to compare against in a ledger
    of quotes, so it is masked rather than scaled — inventing a conversion
    would only move the error.
    """

    @pytest.mark.parametrize("text", [
        "Observed Value: $445.87B USD",
        "Net cash position of ~$121.68B USD",
        "Enterprise Value of $4.06 Trillion USD",
        "Revenue 96.4M",
        "Free cash flow 72.76BN",
        "总市值 3.2万亿",
    ])
    def test_a_magnitude_suffixed_figure_is_not_a_price_claim(self, text: str) -> None:
        assert GroundingLedger._numbers_without_dates_or_percent(text) == []

    @pytest.mark.parametrize("text,expected", [
        ("close 103.84 USD", [103.84]),
        ("WMT.US current price is 366.19 USD", [366.19]),
        ("opening price 114.30", [114.30]),
    ])
    def test_a_real_quote_still_reaches_the_comparison(self, text, expected) -> None:
        """The protection this must not cost: an invented per-share figure is
        still extracted and checked."""
        assert GroundingLedger._numbers_without_dates_or_percent(text) == expected


class TestARejectedDraftKeepsItsAnswer:
    """The fail-closed path threw away the answer along with the bad figure.

    Asked "what do you think of metals? gold and silver?", the reader got
    "GLD.US: 358.86-426.48 USD (source: technical_indicators/vish_signal)" and
    nothing else — a range dump in place of an analysis. Every rejection names
    the exact claim it refused, so only those lines need to go.
    Run 20260821_192350_82_71f160.
    """

    DRAFT = (
        "## Gold and silver\n\n"
        "Gold has been the stronger of the two this quarter, and the miners have\n"
        "lagged the metal itself — a divergence that usually closes one way or the\n"
        "other rather than persisting. Silver carries more industrial demand, so it\n"
        "tends to move with manufacturing sentiment rather than with the safe-haven bid.\n\n"
        "GLD.US closed at 358.86 USD (source: yahoo).\n"
        "The mean analyst target is 9999.99 USD.\n\n"
        "On balance the setup favours patience over a new position here.\n"
    )

    def test_only_the_refused_line_is_dropped(self, tmp_path) -> None:
        ledger = GroundingLedger(run_dir=tmp_path, user_message="what about gold?")
        validation = ValidationResult(
            valid=False,
            issues=[{"code": "numeric_claim_conflict",
                     "claim": "The mean analyst target is 9999.99 USD."}],
        )
        salvaged = ledger.redact_unverified(self.DRAFT, validation)
        assert salvaged is not None
        assert "9999.99" not in salvaged
        assert "358.86" in salvaged
        assert "divergence that usually closes" in salvaged
        assert "could not be checked" in salvaged

    def test_a_draft_with_nothing_left_defers_to_the_fallback(self, tmp_path) -> None:
        """When the prose IS the bad figure there is no answer to salvage, and
        the caller must fall through rather than ship an empty page."""
        ledger = GroundingLedger(run_dir=tmp_path, user_message="what about gold?")
        thin = "## Gold\n\nThe mean analyst target is 9999.99 USD.\n"
        validation = ValidationResult(
            valid=False,
            issues=[{"code": "numeric_claim_conflict",
                     "claim": "The mean analyst target is 9999.99 USD."}],
        )
        assert ledger.redact_unverified(thin, validation) is None


class TestFiguresThatAreNotShareprices:
    """Each of these rejected a correct answer and cost a redaction.

    Every one is a number that cannot be a per-share quote, compared against
    one anyway. Collected from live runs on 2026-08-21.
    """

    @pytest.mark.parametrize("text,why", [
        ("Daily Change: +$3.12", "a change, not a level"),
        ("gaining +$4704.90 (+6.50%) in a single session", "a change"),
        ("Value: $20.82B ($20,822,695,936)", "a market cap spelled out in full"),
        ("#### Analyst Price Targets (15 Target Opinions Stated)", "a count of people"),
        ("Consensus estimates among 58 covering analysts", "a count of people"),
        ("The S&P 500 benchmark ETF (`SPY.US`) gained", "an index name"),
        ("The Nasdaq 100 benchmark (`QQQ.US`)", "an index name"),
        ("20.54x EV/Revenue and 26.61x Price/Book", "valuation multiples"),
        ("Enterprise Value of $4.06 Trillion USD", "an aggregate"),
    ])
    def test_it_never_reaches_the_price_comparison(self, text: str, why: str) -> None:
        assert GroundingLedger._numbers_without_dates_or_percent(text) == [], why

    @pytest.mark.parametrize("text,expected", [
        ("close 103.84 USD", [103.84]),
        ("current price is 366.19 USD", [366.19]),
        ("closed at $77137.10", [77137.10]),
        ("mean target $304.12", [304.12]),
        ("opening price 114.30", [114.30]),
    ])
    def test_a_real_quote_still_does(self, text, expected) -> None:
        """The protection none of the masks above may cost."""
        assert GroundingLedger._numbers_without_dates_or_percent(text) == expected


class TestAnAnalystTargetIsNotAQuote:
    """The consensus target was refused on stock after stock.

    "The average analyst target of $304.12 implies upside from the current
    close" asserts a TARGET and merely mentions a close, but the clause read as
    a quote claim so the target was measured against NVDA's price range. The
    pairing that keeps this honest is exact identity: a target the tools did
    not return is still refused, label or no label — BRO's answer carried
    invented targets of $74.50/$85.00/$56.00 against $76.69/$90.00/$60.00.
    """

    @staticmethod
    def _ledger(tmp_path):
        ledger = GroundingLedger(run_dir=tmp_path, user_message="is nvidia overvalued?")
        ledger.ingest_tool_result(
            tool_name="get_market_data", arguments={"symbol": "NVDA.US"},
            result=json.dumps({
                "NVDA.US": [{"date": "2026-08-21", "open": 213.0, "high": 216.0,
                             "low": 212.0, "close": 214.72}],
                "_provenance": {"NVDA.US": {"source": "yahoo", "currency": "USD"}},
            }), call_id="c1", success=True)
        ledger.ingest_tool_result(
            tool_name="get_stock_profile", arguments={"symbol": "NVDA.US"},
            result=json.dumps({"symbol": "NVDA.US",
                               "targetMeanPrice": 304.1207, "targetHighPrice": 500.0}),
            call_id="c2", success=True)
        return ledger

    def test_a_target_the_tool_returned_survives_the_comparison(self, tmp_path) -> None:
        draft = (
            "NVDA.US analysis (source: yahoo, prices in USD).\n\n"
            "The average analyst target of $304.12 implies upside from the current "
            "close of $214.72.\n"
        )
        result = self._ledger(tmp_path).validate_final_answer(draft)
        assert result.valid, result.issues

    def test_an_invented_target_is_still_refused(self, tmp_path) -> None:
        """A label does not make a number true."""
        draft = (
            "NVDA.US analysis (source: yahoo, prices in USD).\n\n"
            "The average analyst target of $74.50 implies downside.\n"
        )
        assert not self._ledger(tmp_path).validate_final_answer(draft).valid


class TestOneContestedNameDoesNotBlockTheRest:
    """"what do you think of gold and silver?" made 36 blocked calls.

    The run locked GLD.US, SLV.US, GOLD.US, GC=F and SI=F, then one side-lookup
    came back contested. `identity_status` lets "conflicting" outrank "locked",
    so every remaining call was refused and the answer fell back to a list of
    ranges. Run 20260821_211333_85_c2eee7.
    """

    @staticmethod
    def _locked_and_contested(tmp_path):
        ledger = GroundingLedger(run_dir=tmp_path, user_message="gold and silver?")
        ledger._identities["explicit:GLD.US"] = IdentityRecord(
            query="GLD", symbol="GLD.US", status="locked", version=1,
            source=["yahoo"],
        )
        ledger._identities["explicit:silver"] = IdentityRecord(
            query="silver", symbol=None, status="conflicting", version=1,
            source=["yahoo", "eastmoney"],
        )
        return ledger

    def _authorize(self, ledger, symbol):
        return ledger.authorize_tool_call(
            "technical_indicators", {"symbol": symbol},
            batch_authorized_symbols=ledger.authorized_symbols, call_id="c1",
            batch_identity_status=ledger.identity_status,
            batch_tool_sourced_symbols=ledger.tool_sourced_symbols,
        )

    def test_a_cleanly_locked_name_still_runs(self, tmp_path) -> None:
        ledger = self._locked_and_contested(tmp_path)
        assert ledger.identity_status == "conflicting"
        auth = self._authorize(ledger, "GLD.US")
        assert auth.allowed, auth.message

    def test_the_contested_name_is_still_blocked(self, tmp_path) -> None:
        """The protection this must not cost: a contested identity is never in
        `authorized_symbols`, so it still fails the per-symbol match."""
        auth = self._authorize(self._locked_and_contested(tmp_path), "SLV.US")
        assert not auth.allowed


class TestPeersDoNotNeedTheirOwnResolverRoundTrip:
    """A peer comparison was impossible: every peer call was refused.

    Peers are named by the model, not resolved one at a time, so MSFT, ORCL and
    CRM alongside a locked ADBE all came back `identity_mismatch` — and the
    answer collapsed to 325 characters of fail-closed summary. A ticker in the
    SEC's company table is a real registrant, not an invention.
    """

    @staticmethod
    def _with_subject(tmp_path, status="locked"):
        ledger = GroundingLedger(run_dir=tmp_path, user_message="should i buy adobe?")
        ledger._identities["explicit:ADBE.US"] = IdentityRecord(
            query="adobe", symbol="ADBE.US", status=status, version=1, source=["sec"],
        )
        return ledger

    def _authorize(self, ledger, codes):
        return ledger.authorize_tool_call(
            "get_market_data", {"codes": codes},
            batch_authorized_symbols=ledger.authorized_symbols, call_id="c1",
            batch_identity_status=ledger.identity_status,
            batch_tool_sourced_symbols=ledger.tool_sourced_symbols,
        )

    def test_real_peers_run_beside_the_locked_subject(self, tmp_path) -> None:
        auth = self._authorize(self._with_subject(tmp_path), ["ADBE.US", "MSFT", "ORCL"])
        assert auth.allowed, auth.message

    def test_an_invented_ticker_is_still_refused(self, tmp_path) -> None:
        auth = self._authorize(self._with_subject(tmp_path), ["ADBE.US", "ACME"])
        assert not auth.allowed

    def test_it_needs_a_locked_subject_first(self, tmp_path) -> None:
        """Nothing locked means no subject: this must not answer a question
        about an unlisted company with some other company's quotes."""
        ledger = GroundingLedger(
            run_dir=tmp_path, user_message="what price should I buy SpaceX at?"
        )
        assert not self._authorize(ledger, ["AAPL.US"]).allowed


def test_a_structured_answer_survives_one_bad_figure(tmp_path) -> None:
    """The range dump kept shipping over answers that should have been kept.

    `redact_unverified` required 200 characters of PROSE, excluding any line
    starting with "#", "|", "-" or "*" — which in a financial answer is the
    tables, the bullets and the headings, i.e. almost all of it. So a rich
    answer with one bad figure failed the "is anything left?" test, redaction
    returned None, and the reader got the fail-closed summary the redaction was
    built to prevent. Observed on "whats with walmart?" and "is nvidia
    overvalued right now?", both of which had fetched their peers fine.
    """
    ledger = GroundingLedger(run_dir=tmp_path, user_message="whats with walmart?")
    draft = (
        "## Walmart (WMT.US)\n\n"
        "| Date | Close | Volume |\n|---|---:|---:|\n"
        "| 2026-08-21 | 103.21 | 30,160,809 |\n"
        "| 2026-08-20 | 103.84 | 83,493,500 |\n\n"
        "- Strategy signal: SHORT since 2026-08-20\n"
        "- Peers: COST, TGT, DG all outperformed over the period\n"
        "- Consensus: Buy, 34 analysts\n\n"
        "The mean analyst target is 9999.99 USD.\n"
    )
    validation = ValidationResult(
        valid=False,
        issues=[{"code": "numeric_claim_conflict",
                 "claim": "The mean analyst target is 9999.99 USD."}],
    )
    salvaged = ledger.redact_unverified(draft, validation)

    assert salvaged is not None, "fell through to the range dump"
    assert "9999.99" not in salvaged
    assert "| 2026-08-21 | 103.21 | 30,160,809 |" in salvaged
    assert "Peers: COST, TGT, DG" in salvaged


class TestTheHeadlineCheckJudgesSubstanceNotStyling:
    """A byte-exact quote test caused the failure it was added to prevent.

    The strategy `headline` must be quoted rather than retold — paraphrased, it
    turned a 2-bar continuation into a "fresh flip" and swapped the traded
    close for the Heikin-Ashi one. But requiring the exact bytes rejected
    answers that HAD quoted it and merely bolded a word or wrapped a line, so
    the draft went round the correction loop and out to the fail-closed
    summary. Run 20260822_073026_68_a1e146.
    """

    HEADLINE = (
        "NKE.US: SHORT since 2026-08-20 (2 bars) — continuation, not a new "
        "signal; settled close 45.20 is below the trailing stop 47.65."
    )

    def _ledger(self, tmp_path):
        ledger = GroundingLedger(run_dir=tmp_path, user_message="im thinking of buying nike")
        ledger._collect_strategy_headlines({"signals": [{"headline": self.HEADLINE}]})
        return ledger

    @pytest.mark.parametrize("restyled", [
        "**{h}**",                      # bolded
        "> `{h}`",                      # blockquoted and code-fenced
        "{h}",                          # untouched
    ])
    def test_a_restyled_quote_is_accepted(self, tmp_path, restyled: str) -> None:
        text = restyled.format(h=self.HEADLINE)
        assert self._ledger(tmp_path)._validate_strategy_headline(text) == []

    def test_a_hyphen_for_an_em_dash_is_still_the_same_sentence(self, tmp_path) -> None:
        assert self._ledger(tmp_path)._validate_strategy_headline(
            self.HEADLINE.replace("—", "-")
        ) == []

    def test_a_changed_direction_is_not(self, tmp_path) -> None:
        """The protection this must not cost: restyling is free, rewriting is not."""
        issues = self._ledger(tmp_path)._validate_strategy_headline(
            self.HEADLINE.replace("SHORT", "LONG")
        )
        assert issues and issues[0]["code"] == "strategy_headline_not_quoted"

    def test_a_retelling_is_not(self, tmp_path) -> None:
        issues = self._ledger(tmp_path)._validate_strategy_headline(
            "NKE.US flipped SHORT on 2026-08-20; trailing stop at 47.65 USD."
        )
        assert issues and issues[0]["code"] == "strategy_headline_not_quoted"

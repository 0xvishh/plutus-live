"""The scan's numbers must survive the trip to the reader intact.

On 2026-08-21 the live agent was handed a correct `vish_scan` result and wrote
a 6,719-character report in which every `close` was right and every DERIVED
column was invented -- JPM's trailing stop reported as 366.19 against a tool
value of 361.43, GS as 1048.24 against 1040.84, plus support/resistance pairs
that appear nowhere in the evidence. The grounding gate recorded the draft as
valid with zero issues, because the table headers those figures sat under were
not price fields it knew how to check.

Real money is traded off these levels. Two defences, both pinned here:
rendering the tables in the tool so nothing is retyped, and teaching the gate
the vocabulary those columns use so a retyped figure is caught anyway.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from src.agent.grounding import GroundingLedger

_SCAN_RESULT = {
    "coverage": {"constituents": 503, "scored": 503, "failed": 0},
    "fresh_flips": [
        {
            "ticker": "JPM", "sector": "Financials", "action": "SHORT", "close": 351.55,
            "trailing_stop_ha": 361.4293, "distance_to_stop_pct": -1.872,
            "support": 343.78, "resistance": 366.5,
        },
        {
            "ticker": "GS", "sector": "Financials", "action": "SHORT", "close": 1001.95,
            "trailing_stop_ha": 1040.8388, "distance_to_stop_pct": -2.794,
            "support": 1000.04, "resistance": 1030.1967,
        },
    ],
}

_HEADER = (
    "| Symbol | Action | Close | HA stop | To stop | Support | Resistance |\n"
    "|---|---|---:|---:|---:|---:|---:|\n"
)


def _ledger(run_dir: Path | None = None) -> GroundingLedger:
    ledger = GroundingLedger(
        run_dir=run_dir or Path(tempfile.mkdtemp()),
        user_message="scan the S&P 500 with my strategy",
    )
    ledger.ingest_tool_result(
        tool_name="vish_scan",
        arguments={"universe": "sp500"},
        result=json.dumps(_SCAN_RESULT, indent=1),
        call_id="c1",
        success=True,
    )
    return ledger


def test_a_table_quoting_the_tools_own_levels_is_accepted():
    draft = (
        "## Calls\n\n### Financials\n\n" + _HEADER
        + "| JPM | SHORT | 351.55 | 361.4293 | -1.87% | 343.78 | 366.50 |\n"
        + "| GS | SHORT | 1,001.95 | 1040.8388 | -2.79% | 1,000.04 | 1,030.20 |\n"
    )
    assert _ledger().validate_final_answer(draft).valid


def test_the_2026_08_21_fabricated_report_is_blocked():
    """Verbatim rows from the live report that shipped fabricated levels."""
    draft = (
        "## Calls\n\n### Financials\n\n" + _HEADER
        + "| JPM | SHORT | 351.55 | 366.19 | -4.16% | 341.67 | 372.82 |\n"
        + "| GS | SHORT | 1,001.95 | 1048.24 | -4.62% | 973.93 | 1,068.74 |\n"
    )
    result = _ledger().validate_final_answer(draft)
    assert not result.valid, "a fabricated trailing stop must never validate"
    assert any(i.get("code") == "numeric_claim_conflict" for i in result.issues)


@pytest.mark.parametrize(
    ("column", "fabricated"),
    [("HA stop", "412.60"), ("Support", "298.10"), ("Resistance", "455.00")],
)
def test_each_level_column_is_price_checked_not_just_close(column: str, fabricated: str):
    """Every level column, one at a time: `close` was verified all along, so a
    report could be wrong everywhere else and still validate."""
    cells = {"HA stop": "361.4293", "Support": "343.78", "Resistance": "366.50"}
    cells[column] = fabricated
    draft = (
        "## Calls\n\n### Financials\n\n" + _HEADER
        + f"| JPM | SHORT | 351.55 | {cells['HA stop']} | -1.87% "
        f"| {cells['Support']} | {cells['Resistance']} |\n"
    )
    assert not _ledger().validate_final_answer(draft).valid, f"{column} went unchecked"


def test_the_gate_is_a_range_check_and_cannot_catch_an_in_range_invention():
    """Known ceiling, recorded rather than hidden.

    The gate compares a claim against the RANGE of observed values for that
    field, so a fabricated level that happens to land between two real ones
    still validates: 366.19 sits inside JPM's own 343.78-366.50 evidence and
    passes even though the tool returned 361.43.

    This is why the rendered `markdown` is the primary defence and the gate is
    only the backstop. Tightening to exact-match would need per-symbol,
    per-field identity in the ledger; until then, nothing may retype these
    figures. If this test ever starts FAILING, the gate got stricter and the
    docstring above should be revised.
    """
    draft = (
        "## Calls\n\n### Financials\n\n" + _HEADER
        + "| JPM | SHORT | 351.55 | 366.19 | -1.87% | 343.78 | 366.50 |\n"
    )
    assert _ledger().validate_final_answer(draft).valid


def test_the_tool_renders_the_report_so_nothing_has_to_be_retyped():
    from src.plutus_ext.vish_scan import _render_markdown

    flips = [dict(f, run_started="2026-08-20", bars_in_state=1, state="short")
             for f in _SCAN_RESULT["fresh_flips"]]
    rendered = _render_markdown(
        flips, {"Financials": {"scanned": 76, "fresh": 2}},
        {"long": 222, "short": 281}, 503, 503, 0, "2026-08-20", {},
    )
    # The figures the model must not have to re-derive.
    assert "361.4293" in rendered and "1,040.8388" in rendered
    assert "343.78" in rendered and "366.50" in rendered
    # Coverage stated exactly, so a sample can never be rounded up to the index.
    assert "503 of 503" in rendered
    assert "## Data gaps" in rendered
    # And the caveat that keeps the HA stop off an order ticket.
    assert "not a price to rest an order at" in rendered


# ---------------------------------------------------------------------------
# The defence that does not depend on the model obeying an instruction.
#
# Both prior defences ask the model to behave: the tool renders the report and
# says "quote this verbatim", and the gate catches a retyped figure IF it lands
# outside the observed range. Neither held. Told to quote, the model deleted
# the tables instead (run 20260821_092159_37_adbc7d: a 622-char summary, no
# tables, "8 Bullish / 48 Bearish" that does not sum to its own stated 48).
#
# So the answer stops being where the numbers come from. `_enforce_verbatim`
# puts the tool's own bytes in the answer whether the model cooperated or not.
# ---------------------------------------------------------------------------

from src.agent.loop import _enforce_verbatim, _verbatim_block

_BLOCK = (
    "## Calls\n\n### Financials\n\n"
    "| Symbol | Close | HA stop |\n|---|---:|---:|\n"
    "| JPM | 351.55 | 361.4293 |\n| GS | 1001.95 | 1040.8388 |"
)


def test_a_tool_publishes_a_block_only_by_opting_in_with_both_keys():
    opted_in = json.dumps({"markdown": _BLOCK, "rendering_contract": "verbatim"})
    assert _verbatim_block(opted_in) == _BLOCK
    # `markdown` alone is a common field name; hijacking it would silently
    # replace answers no tool asked us to replace.
    assert _verbatim_block(json.dumps({"markdown": _BLOCK})) is None
    assert _verbatim_block("not json at all") is None


def test_a_fabricated_report_is_replaced_by_the_tools_own_bytes():
    fabricated = (
        "Here are today's calls.\n\n"
        "| Symbol | Close | HA stop |\n|---|---:|---:|\n"
        "| JPM | 351.55 | 366.19 |\n| GS | 1001.95 | 1048.24 |"
    )
    answer = _enforce_verbatim(fabricated, [_BLOCK])
    assert "366.19" not in answer and "1048.24" not in answer
    assert _BLOCK in answer
    # The model's own words survive; only its arithmetic does not.
    assert "Here are today's calls." in answer


def test_an_omitted_report_is_restored():
    # The failure mode the "quote it verbatim" instruction produced.
    answer = _enforce_verbatim("8 Bullish / 48 Bearish across the index.", [_BLOCK])
    assert _BLOCK in answer


def test_an_empty_answer_still_ships_the_report():
    assert _enforce_verbatim("", [_BLOCK]) == _BLOCK


def test_a_correct_quote_is_left_alone_but_a_retyped_table_beside_it_is_not():
    honest = f"Summary line.\n\n{_BLOCK}\n\nNote below."
    kept = _enforce_verbatim(honest, [_BLOCK])
    assert kept.startswith("Summary line.")
    assert _BLOCK in kept
    # The trailing note keeps its words but gains a section boundary, so the
    # block's last section cannot absorb it. See
    # test_appended_prose_cannot_be_swallowed_by_the_blocks_last_section.
    assert kept.endswith("## Analysis\n\nNote below.")

    smuggled = (
        f"{_BLOCK}\n\nAlso worth watching:\n"
        "| Symbol | Close | HA stop |\n|---|---:|---:|\n| COIN | 351.55 | 366.19 |"
    )
    cleaned = _enforce_verbatim(smuggled, [_BLOCK])
    assert _BLOCK in cleaned
    assert "COIN" not in cleaned and "366.19" not in cleaned
    assert "Also worth watching:" in cleaned


def test_no_block_means_no_interference():
    assert _enforce_verbatim("ordinary answer", []) == "ordinary answer"


def test_the_gate_does_not_re_check_the_tools_own_rendering():
    # Checking a tool's numbers against the tool's numbers only invents
    # rejections, and a rejected draft is how the model learned to delete
    # the tables. Registered blocks are blanked before validation.
    with tempfile.TemporaryDirectory() as tmp:
        ledger = _ledger(Path(tmp))
        ledger.register_verbatim_block(_BLOCK)
        assert ledger._blank_verbatim_blocks(f"x\n{_BLOCK}\ny").splitlines()[0] == "x"
        assert "361.4293" not in ledger._blank_verbatim_blocks(_BLOCK)
        result = ledger.validate_final_answer(f"Scan complete.\n\n{_BLOCK}")
        assert result.valid, result.issues
        # And the exact required bytes are persisted for a numeric audit.
        artifact = json.loads(
            (Path(tmp) / "artifacts" / "grounding_evidence.json").read_text()
        )
        assert artifact["verbatim_blocks"] == [_BLOCK]


def test_a_true_stop_is_not_rejected_for_being_spelled_differently():
    """The gate must never reject a number the tool actually produced.

    Evidence files a stop under the name the tool used (`trailing_stop`); an
    answer's "HA stop" header resolves to the generic `indicator_level`. Keyed
    on equality those never met, so a true stop was reported as having no
    matching evidence -- and three rejected drafts collapse to the fallback.
    A gate that blocks true numbers is worse than no gate: it is what taught
    the model to stop printing them.
    """
    draft = (
        "## Calls\n\n### Financials\n\n" + _HEADER
        + "| JPM | SHORT | 351.55 | 361.4293 | -1.87% | 343.78 | 366.50 |\n"
    )
    result = _ledger().validate_final_answer(draft)
    assert "numeric_claim_unavailable" not in [i.get("code") for i in result.issues], result.issues


def test_an_orphan_heading_from_the_replaced_draft_does_not_capture_the_section():
    """The frontend resolves `## Calls` to the FIRST one in the answer.

    Splicing the tool's block in while leaving the fabricated draft's own
    `## Calls` heading above it renders an EMPTY Calls section on the Signal
    Scan page -- the report present in the text but invisible in the UI.
    (frontend/src/components/signals/parseSignalReport.ts, extractSection)
    """
    fabricated = (
        "Here is the scan.\n\n## Calls\n\n### Financials\n\n"
        "| Symbol | Close | HA stop |\n|---|---:|---:|\n| JPM | 351.55 | 366.19 |"
    )
    answer = _enforce_verbatim(fabricated, [_BLOCK])
    assert answer.count("## Calls") == 1
    assert answer.index("## Calls") == answer.index(_BLOCK)
    # The block's own sector heading survives; the draft's duplicate does not.
    assert answer.count("### Financials") == 1
    assert "Here is the scan." in answer


# ---------------------------------------------------------------------------
# From the live verification run 20260821_102012_57_425c00, where the scan was
# correct, the block was rendered and registered, and the operator still got
# nothing: the gate rejected three drafts over numbers the tool had returned,
# and the safe fallback discarded the report along with the prose.
# ---------------------------------------------------------------------------


def test_a_count_the_tool_returned_is_not_read_as_a_price():
    """`fresh_flip_count: 48` written up as "48 fresh flips".

    Every check in the numeric path asks "is this a plausible price?", and 48
    is not -- so it was reported as conflicting with the 21.75-3065.57 range.
    Attempts 1 and 3 of that run died on exactly this, on the summary line.
    """
    with tempfile.TemporaryDirectory() as tmp:
        ledger = GroundingLedger(run_dir=Path(tmp), user_message="scan the S&P 500")
        ledger.ingest_tool_result(
            tool_name="vish_scan",
            arguments={"universe": "sp500"},
            result=json.dumps({**_SCAN_RESULT, "fresh_flip_count": 48}),
            call_id="c1",
            success=True,
        )
        result = ledger.validate_final_answer(
            "**48** fresh flips fired at the settled close."
        )
        assert result.valid, result.issues


def test_a_bare_ticker_the_tool_returned_licenses_its_canonical_spelling():
    """Attempt 2 died on `unsourced_symbol_figures` for COIN.US, GS.US, DE.US...

    `vish_scan` is called as {"universe": "sp500"} and returns 503 bare
    tickers. Roots were harvested from ARGUMENTS only, so the run registered
    none -- and the canonical spelling this module demands everywhere else was
    the one spelling it rejected.
    """
    ledger = _ledger()
    assert {"JPM", "GS"} <= ledger._session_symbol_roots
    result = ledger.validate_final_answer(
        "**`JPM.US`** (Financials): settled close $351.55, stop 361.4293."
    )
    assert "unsourced_symbol_figures" not in [i.get("code") for i in result.issues], result.issues


def test_one_tickers_level_still_cannot_vouch_for_another():
    """The protection the two fixes above must not cost."""
    draft = (
        "## Calls\n\n### Financials\n\n" + _HEADER
        # GS's own stop, quoted under JPM.
        + "| JPM | SHORT | 351.55 | 1040.8388 | -1.87% | 343.78 | 366.50 |\n"
    )
    assert not _ledger().validate_final_answer(draft).valid


def test_the_safe_fallback_still_carries_the_tools_report():
    """A run whose prose the gate could not clear still has a correct scan.

    Withholding it is the omission failure -- and it is the one the operator
    actually saw: a 3,487-character range dump where a 48-row report belonged.
    """
    fallback = (
        "Here is what I could verify from the tool data: "
        "JPM: 343.78-366.5 (source: vish_scan). "
        "I could not confirm the remaining figures against that evidence."
    )
    answer = _enforce_verbatim(fallback, [_BLOCK])
    assert _BLOCK in answer
    assert "361.4293" in answer


def test_appended_prose_cannot_be_swallowed_by_the_blocks_last_section():
    """The Data gaps panel rendered the model's entire commentary.

    `vish_scan`'s block ends inside `## Data gaps`, and markdown closes a
    section only by opening the next one. Prose appended after the block was
    therefore READ as part of Data gaps -- the page's panel showed the charts,
    per-candidate write-ups and the risk checklist as one flat blob under
    "Data gaps:". Observed on run 20260821_112759_50_b973bd.
    """
    block = _BLOCK + "\n\n## Data gaps\n\nScored **503 of 503** — none failed."
    trailing = (
        "### Sector Breakdown of Fresh Signal Flips\n\n"
        "```chart\n{\"type\":\"bar\"}\n```\n\n"
        "### Risk Audit\n\nAvoid over-concentrating short exposure."
    )
    answer = _enforce_verbatim(f"{block}\n\n{trailing}", [block])
    gaps = answer.split("## Data gaps", 1)[1]
    boundary = gaps.index("\n## ")
    assert "Sector Breakdown" not in gaps[:boundary]
    assert "Risk Audit" not in gaps[:boundary]
    assert "none failed" in gaps[:boundary]


def test_prose_that_opens_its_own_section_is_left_alone():
    """The playbook's own `## Bias flags` must not get wrapped in a second heading."""
    answer = _enforce_verbatim(f"{_BLOCK}\n\n## Bias flags\n\nnone", [_BLOCK])
    assert "## Analysis" not in answer
    assert answer.rstrip().endswith("## Bias flags\n\nnone")


def test_the_sector_histogram_is_the_tools_arithmetic_not_the_models():
    """Run 20260821_112759_50_b973bd charted 2 fresh Financials longs.

    Its own tables list 3 (AJG, BRO, COIN), so the chart totalled 8 longs under
    a report headlined 9. A ```chart``` fence is JSON the grounding gate
    deliberately exempts, so nothing downstream catches a miscount there — it
    is the last place a retyped figure could still ship.
    """
    from src.plutus_ext.vish_scan import _render_markdown

    flips = [
        {"ticker": t, "sector": "Financials", "action": a, "state": st,
         "run_started": "2026-08-20", "bars_in_state": 1, "close": 100.0,
         "trailing_stop_ha": 99.0, "distance_to_stop_pct": -1.0,
         "support": 98.0, "resistance": 101.0}
        for t, a, st in [("AJG", "BUY", "long"), ("BRO", "BUY", "long"),
                         ("COIN", "BUY", "long"), ("JPM", "SHORT", "short")]
    ]
    md = _render_markdown(
        flips, {"Financials": {"scanned": 76, "fresh": 4}},
        {"long": 221, "short": 282}, 503, 503, 0, "2026-08-21", {},
    )
    spec = json.loads(md.split("```chart\n", 1)[1].split("\n```", 1)[0])
    longs = dict(zip(spec["x"], spec["series"][0]["data"]))
    shorts = dict(zip(spec["x"], spec["series"][1]["data"]))
    assert longs["Financials"] == 3
    assert shorts["Financials"] == 1
    assert sum(longs.values()) == 3 and sum(shorts.values()) == 1


def test_a_competing_chart_in_the_prose_is_dropped():
    """Two sector histograms disagreeing is worse than one."""
    block = _BLOCK + '\n\n```chart\n{"type":"bar","x":["Financials"]}\n```'
    prose = (
        "Here is the breakdown.\n\n"
        '```chart\n{"type":"bar","title":"hand-counted","x":["Financials"],'
        '"series":[{"name":"long","data":[2]}]}\n```\n\nWatch Financials.'
    )
    answer = _enforce_verbatim(f"{block}\n\n{prose}", [block])
    assert answer.count("```chart") == 1
    assert "hand-counted" not in answer
    assert "Watch Financials." in answer
    assert "Here is the breakdown." in answer


def test_a_ticker_the_scan_returned_can_be_corroborated_without_a_resolver_round_trip():
    """Four `technical_indicators` calls failed as `identity_required`.

    `vish_scan` is called as {"universe": "sp500"} and RETURNS the index's
    constituents, so no resolver ever locked an identity — and the corroboration
    the playbook asks for was refused for every name. The report then narrated
    that corroboration anyway ("cross-referenced with technical indicators"),
    which is worse than the missing data. Run 20260821_112759_50_b973bd.
    """
    ledger = _ledger()
    auth = ledger.authorize_tool_call(
        "technical_indicators",
        {"symbol": "JPM.US"},
        batch_authorized_symbols=set(),
        call_id="c2",
        batch_identity_status=ledger.identity_status,
        batch_tool_sourced_symbols=ledger.tool_sourced_symbols,
    )
    assert auth.allowed, auth.message


def test_a_ticker_no_tool_ever_returned_is_still_refused():
    """The protection this must not cost: an invented instrument stays blocked."""
    ledger = _ledger()
    auth = ledger.authorize_tool_call(
        "technical_indicators",
        {"symbol": "ACME.US"},
        batch_authorized_symbols=set(),
        call_id="c3",
        batch_identity_status=ledger.identity_status,
        batch_tool_sourced_symbols=ledger.tool_sourced_symbols,
    )
    assert not auth.allowed
    assert auth.error_code == "identity_required"


def test_a_second_scan_in_one_run_reuses_the_first_instead_of_refetching(tmp_path, monkeypatch):
    """`_write_cache` was defined and never called, so the cache never hit.

    Run 20260821_114445_35_a77484 therefore made TWO full 503-symbol fetches --
    18 minutes of wall clock -- and the provider's bars moved between them, so
    the two runs disagreed in the 4th decimal of every stop. Both got spliced
    into the answer, which carried the report twice, in two versions.
    """
    from src.plutus_ext import vish_scan as vs

    monkeypatch.setattr(vs, "_cache_path", lambda *a, **k: tmp_path / "scan.json")
    monkeypatch.setattr(vs, "_universe", lambda name: (["JPM"], {"JPM": "Financials"}))
    calls = []

    def _one(code, start, end, key_value, atr_period):
        calls.append(code)
        return code, {
            "state": "short", "is_fresh_flip": True, "as_of": "2026-08-21",
            "real_close": 351.55, "trailing_stop": 361.4293,
            "distance_to_stop_pct": -1.87, "run_started": "2026-08-20",
            "bars_in_state": 1, "levels": {"support": 343.78, "resistance": 366.5},
        }, None

    monkeypatch.setattr(vs, "_score_one", _one)
    first = vs.scan("sp500", end_date="2026-08-21")
    second = vs.scan("sp500", end_date="2026-08-21")

    assert calls == ["JPM"], "the second scan re-fetched instead of reusing the first"
    assert second["from_cache"] is True
    # Byte-identical, so the loop's splice dedupes it to ONE block.
    assert second["markdown"] == first["markdown"]


def test_the_fresh_long_short_totals_are_returned_as_scalars():
    """"39 fresh short flips" was rejected: no tool ever RETURNED 39.

    `per_sector` holds the per-sector split and `book` the whole-index long/short
    count, but nothing held this total — so the report's own headline figure,
    repeated in prose, cost a redraft every run. Observed on
    20260821_120520_68_521c8c.
    """
    from src.plutus_ext.vish_scan import scan
    import src.plutus_ext.vish_scan as vs

    rows = {"AJG": "long", "JPM": "short", "GS": "short"}
    original_universe, original_score = vs._universe, vs._score_one
    try:
        vs._universe = lambda name: (list(rows), {t: "Financials" for t in rows})
        vs._score_one = lambda code, s_, e_, k, a: (code, {
            "state": rows[code], "is_fresh_flip": True, "as_of": "2026-08-21",
            "real_close": 100.0, "trailing_stop": 99.0, "distance_to_stop_pct": -1.0,
            "run_started": "2026-08-20", "bars_in_state": 1,
            "levels": {"support": 98.0, "resistance": 101.0},
        }, None)
        payload = scan("sp500", end_date="2026-08-21", use_cache=False)
    finally:
        vs._universe, vs._score_one = original_universe, original_score

    assert payload["fresh_long_count"] == 1
    assert payload["fresh_short_count"] == 2
    assert payload["fresh_flip_count"] == 3


def test_a_duplicate_report_in_the_prose_does_not_become_empty_banners():
    """Observed on run 20260821_123236_36_879178.

    The model answered by re-rendering the whole report under its own `#`
    headings. Stripping its tables left the headings behind, so the page showed
    "Active Long Positions — Top 10 by Trend Age" and "Fresh Flips Today — 48
    Tickers" as large empty banners, and its `#` outranked the report's `##`.
    """
    prose = (
        "# S&P 500 Daily Signal Scan Report\n\n"
        "## 2. Universal Signal Scan — Verbatim Output\n\n"
        "# Vish ATR Trailing Stop (10, 1.0) — S&P 500 Scan\n"
        "**Date:** 2026-08-21 | **Active long:** 214 (42.5%) | **Active short:** 289\n\n"
        "## Active Long Positions — Top 10 by Trend Age\n\n"
        "| Symbol | Close |\n|---|---:|\n| JPM | 351.55 |\n\n"
        "## Fresh Flips Today — 48 Tickers\n\n---\n\n"
        "## 3. Factor Corroboration\n\nCross-referenced with indicator families.\n"
    )
    answer = _enforce_verbatim(f"{_BLOCK}\n\n{prose}", [_BLOCK])
    # No heading outranks the report's own.
    assert not any(line.startswith("# ") for line in answer.splitlines())
    # Banners whose only content was a stripped table, or a rule, are gone.
    assert "Active Long Positions" not in answer
    assert "Fresh Flips Today" not in answer
    # The retyped header line goes with the tables: 214 contradicts the block.
    assert "214" not in answer and "289" not in answer
    # Real commentary survives.
    assert "Cross-referenced with indicator families." in answer
    assert "3. Factor Corroboration" in answer


def test_the_playbooks_own_table_sections_survive_the_splice():
    """`## Sector exposure` vanished from the page entirely.

    The playbook requires it as a per-sector table. Stripping every prose table
    killed it, and the now-empty heading was then dropped as an orphan — so a
    required section disappeared and the reader could not tell whether it had
    been skipped or had nothing to say. Observed on 20260821_131505_61_167ad6.
    """
    prose = (
        "## Bias flags\n\nnone\n\n"
        "## Sector exposure\n\n"
        "| Sector | Candidates | Held |\n|---|---:|---:|\n"
        "| Financials | 15 | 0 |\n| Energy | 2 | 0 |\n\n"
        "## Holdings at a loss\n\nNo holdings supplied, section skipped.\n"
    )
    answer = _enforce_verbatim(f"{_BLOCK}\n\n{prose}", [_BLOCK])
    for heading in ("## Bias flags", "## Sector exposure", "## Holdings at a loss"):
        assert heading in answer, heading
    assert "| Financials | 15 | 0 |" in answer


def test_a_re_render_dies_even_when_its_headers_are_renamed():
    """The protection that narrowing must not cost.

    A table is a re-render when it shares header labels with one the tool
    rendered OR is keyed on symbols the tool already listed — so relabelling
    the columns does not smuggle a retyped level through.
    """
    renamed = (
        "| Ticker | Dir | Px | Stop |\n|---|---|---:|---:|\n"
        "| JPM | SHORT | 351.55 | 366.19 |\n| GS | SHORT | 1001.95 | 1048.24 |\n"
    )
    answer = _enforce_verbatim(f"{_BLOCK}\n\n{renamed}", [_BLOCK])
    assert "366.19" not in answer and "1048.24" not in answer


def test_a_question_about_one_name_is_not_answered_with_the_whole_scan():
    """"tell me about BRO" returned all 48 flips across ten sectors.

    The splice forced the tool's block into every reply that followed a scan,
    so a narrow follow-up got the entire report instead of an answer. The block
    belongs in an answer that is MEANT to be the report — one the model is
    re-rendering, or an empty draft — not in every reply.
    """
    block = (
        "## Calls\n\n### Financials\n\n"
        "| Symbol | Action | Close | HA stop |\n|---|---|---:|---:|\n"
        "| BRO | BUY | 72.08 | 69.5470 |\n| BAC | SHORT | 61.86 | 63.7653 |\n\n"
        "## Data gaps\n\nnone"
    )
    narrow = (
        "**Brown & Brown (BRO)** fired a BUY on 2026-08-20, its first bar in the\n"
        "new state, and sits in Financials.\n\n"
        "| Field | Value |\n|---|---|\n| Close | 72.08 |\n| HA stop | 69.5470 |\n"
    )
    answer = _enforce_verbatim(narrow, [block], wants_report=False)
    assert "### Financials" not in answer, "the whole report was spliced in"
    assert "BAC" not in answer, "an unrelated name came along for the ride"
    assert "Brown & Brown" in answer
    # Its own one-name table survives: it is not a re-render of the report.
    assert "| Close | 72.08 |" in answer


def test_a_re_render_is_still_replaced_by_the_tools_block():
    """The protection this must not cost."""
    block = (
        "## Calls\n\n### Financials\n\n"
        "| Symbol | Action | Close | HA stop |\n|---|---|---:|---:|\n"
        "| BRO | BUY | 72.08 | 69.5470 |\n| BAC | SHORT | 61.86 | 63.7653 |\n\n"
        "## Data gaps\n\nnone"
    )
    rebuilt = (
        "Here are today's calls.\n\n"
        "| Symbol | Action | Close | HA stop |\n|---|---|---:|---:|\n"
        "| BRO | BUY | 72.08 | 66.19 |\n| BAC | SHORT | 61.86 | 63.77 |\n"
    )
    answer = _enforce_verbatim(rebuilt, [block], wants_report=False)
    assert block in answer
    assert "66.19" not in answer

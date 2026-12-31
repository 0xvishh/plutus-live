"""A chart spec must not be validated as prose price claims.

Found live: asking for "chart NVDA's daily closes for the last 60 sessions"
never produced a chart. The answer contained a ```chart fence holding 60
close values; the grounding gate read each one as an unverified price claim,
rejected the draft three times, and shipped the fail-closed fallback instead.
The gate made the chart feature structurally impossible.
"""
from __future__ import annotations

from src.agent.grounding import _chart_fence_lines

CHART_ANSWER = """Here is the series you asked for.

```chart
{"type":"line","title":"NVDA close","x":["d1","d2"],"series":[{"name":"close","data":[189.8,236.54]}]}
```

The range over that window was 189.8 to 236.54.
"""


def test_chart_fence_body_is_identified():
    lines = _chart_fence_lines(CHART_ANSWER)
    body = [CHART_ANSWER.splitlines()[i] for i in sorted(lines)]
    assert any('"type":"line"' in line for line in body), "spec line must be inside the fence"
    assert len(lines) == 3, "opening fence, spec, closing fence"


def test_prose_outside_the_fence_is_still_checked():
    """The exemption must not become a hole to smuggle claims through."""
    lines = _chart_fence_lines(CHART_ANSWER)
    prose_index = next(
        i for i, line in enumerate(CHART_ANSWER.splitlines())
        if "The range over that window" in line
    )
    assert prose_index not in lines


def test_only_chart_fences_are_exempt():
    other = "```json\n{\"price\": 999.99}\n```\n"
    assert _chart_fence_lines(other) == set()


def test_unclosed_fence_does_not_swallow_the_rest_forever():
    """A truncated stream must not exempt every later line by accident."""
    truncated = "text\n```chart\n{\"partial\":"
    lines = _chart_fence_lines(truncated)
    assert 0 not in lines, "prose before the fence stays checked"


def test_multiple_chart_blocks_are_each_exempt():
    two = CHART_ANSWER + "\n" + CHART_ANSWER
    assert len(_chart_fence_lines(two)) == 6


def test_a_chart_alone_does_not_count_as_a_price_claim(tmp_path):
    """The regression my own first fix introduced.

    Chart-fence lines were folded into `table_lines`, but that set also FEEDS
    `has_price_claim` — so a chart counted as a price claim and the answer was
    then required to surface the canonical symbol, source, and currency in
    prose. The failure merely changed shape: numeric_claim_conflict became
    canonical_symbol_not_surfaced, and the chart still never rendered.
    """
    from src.agent.grounding import GroundingLedger

    ledger = GroundingLedger(run_dir=tmp_path, user_message="chart NVDA closes")
    # No tool evidence recorded, so any price-claim path would have to invent
    # its complaint; what matters is that a chart-only answer raises none.
    result = ledger.validate_final_answer(CHART_ANSWER.replace(
        "The range over that window was 189.8 to 236.54.", ""
    ))
    codes = [i.get("code") for i in result.issues]
    assert "canonical_symbol_not_surfaced" not in codes, codes
    assert "numeric_claim_conflict" not in codes, codes

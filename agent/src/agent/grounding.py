"""Run-scoped identity and numeric evidence gates for the main agent loop.

The language model remains responsible for research and explanation, but three
facts are structural rather than advisory:

* a market-data consumer may only use an identity that was locked before the
  current assistant tool-call batch started;
* a final price claim may not contradict the full, untruncated tool result; and
* a figure may not be attached to an instrument that no tool call in this run
  ever passed in or returned.

Those are the mechanically decidable parts of the agent's output principles.
The rest of that contract — "state the as-of", "analysis, not advice", "refuse
out loud" — stays in the system prompt on purpose: see ``_validate_price_claims``
and the module tests for why a regex gate on them rejects correct answers.

This module deliberately contains no provider or tool-registry dependencies so
its state machine and final-answer checks remain deterministic and testable.
"""

from __future__ import annotations

import ast
import csv
import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


GROUNDING_ARTIFACT = "grounding_evidence.json"

_RESOLVER_TOOL = "search_symbol"

# Words that describe a company's legal form or corporate structure rather than
# its identity. Removed before comparing a name to a query so that "Walmart
# Inc." and "WALMART" compare equal -- see :func:`_name_keys`.
_CORPORATE_FORM_WORDS = frozenset({
    "the", "inc", "incorporated", "corp", "corporation", "co", "company",
    "companies", "ltd", "limited", "plc", "llc", "lp", "nv", "sa", "ag",
    "group", "holdings", "holding",
})
_PRIVATE_COMPANY_SKILL_NAMES = {
    "private-company",
    "private-company-analysis",
    "private-company-research",
    "private_company",
    "private_company_analysis",
    "private_company_research",
}
_SYMBOL_ARGUMENT_KEYS = {
    "code",
    "codes",
    "symbol",
    "symbols",
    "ticker",
    "tickers",
    "underlying",
    "underlyings",
}
# Workflow selection must not race an in-flight resolution or proceed on
# contradicted identity. It may proceed once the resolver has answered — and
# ``ambiguous`` is an answer: a screening request ("推荐低价高增长股票") resolves to
# many candidates by design. Requiring a locked identity there stalls every
# discovery task before it can load a screening skill, which is #955.
_RESOLUTION_INCOMPLETE_STATUSES = {"unresolved", "conflicting", "invalidated"}
# Bounded read-only recovery (#1081): a missing instrument identity or price
# evidence is often recoverable deterministically, so the loop should keep
# driving the original task through `search_symbol` and `get_market_data`
# instead of handing the user a terminal "confirm and continue" fallback.
# These budgets are separate from the rejected-draft count so real recovery
# progress is never cut off at the three-draft retry cap.
MAX_GROUNDING_RECOVERY_ROUNDS = 6
MAX_SYMBOL_RESOLUTION_ATTEMPTS = 2
MAX_PRICE_EVIDENCE_ATTEMPTS = 3
_PRICE_FIELDS = {"open", "high", "low", "close", "adj_close", "price"}
# One bucket, two spellings. Evidence keeps the specific name a tool used
# (`trailing_stop`), while a table header in the answer resolves to the generic
# `indicator_level` -- so filtering evidence by the claim's field name matched
# NOTHING and a stop the tool had just produced came back "unavailable". That
# is the gate rejecting a TRUE number, which is how the model learned to delete
# its tables rather than quote them. Membership, not equality.
_LEVEL_FIELDS = {"indicator_level", "trailing_stop"}
_TIMESTAMP_FIELDS = ("trade_date", "date", "datetime", "timestamp", "time", "index")
_MAX_GENERIC_EVIDENCE = 2_000
_MAX_TRACKED_SYMBOLS = 5_000

# CSV columns (case-insensitive) accepted from OHLC files the run wrote via
# bash+yfinance, and their canonical price-field names. Everything else in the
# file (Volume, Adj Close, etc.) is deliberately ignored so the contradiction
# check does not gain values it would be willing to accept.
_CSV_PRICE_COLUMNS = {
    "open": "open",
    "high": "high",
    "low": "low",
    "close": "close",
    "price": "price",
}
_CSV_DATE_COLUMNS = {"date", "datetime", "trade_date", "timestamp", "index"}
# Filename -> symbol mapping for run-dir CSVs. The bash workaround writes each
# series with a filesystem-safe stem: ``BYN_V.csv`` for ``BYN.V``, ``PDI_TO.csv``
# for ``PDI.TO``, ``GC_F.csv`` for ``GC=F``.
_CSV_FILENAME_SUFFIX_MAP = (("_V", ".V"), ("_TO", ".TO"), ("_F", "=F"))

# Only ``get_market_data`` returns bars whose columns are already the canonical
# OHLC field names. Every other market-sensitive tool nests its quote somewhere,
# and ``_ingest_generic_numeric`` stores that JSON path verbatim — "data.last",
# "quote[0].close_price". Without this map those observations never reach the
# final-answer check, so a price the run genuinely retrieved is rejected as
# "no matching observed tool evidence": measured against the live validator, an
# answer quoting a ``get_stock_profile`` price failed with
# ``numeric_claim_unavailable`` while the identical claim backed by
# ``get_market_data`` passed. Only unambiguous quote fields are mapped; ratios,
# volumes, strikes, and analyst targets stay out so the contradiction check does
# not gain a wider set of values it is willing to accept.
# Evidence paths that describe an option contract rather than its underlying.
# Their premia and strikes are quoted on a different scale from the quote the
# symbol otherwise carries -- see :func:`_price_field_for_path`.
_OPTION_CONTRACT_PATH_RE = re.compile(r"\b(?:calls|puts|options|contracts)\[\d+\]", re.IGNORECASE)

_GENERIC_PRICE_FIELD_ALIASES = {
    "open": "open",
    "open_price": "open",
    "openprice": "open",
    "开盘": "open",
    "开盘价": "open",
    "high": "high",
    "high_price": "high",
    "最高": "high",
    "最高价": "high",
    "low": "low",
    "low_price": "low",
    "最低": "low",
    "最低价": "low",
    "close": "close",
    "close_price": "close",
    "closeprice": "close",
    "prev_close": "close",
    "pre_close": "close",
    "preclose": "close",
    "previous_close": "close",
    "收盘": "close",
    "收盘价": "close",
    "昨收": "close",
    "adj_close": "adj_close",
    "adjclose": "adj_close",
    # Strategy levels. These are computed by a tool from observed candles and
    # returned as numbers, exactly like a quote -- and they are the figures a
    # real-money reader acts on. Unmapped, they were not "comparable price
    # evidence" at all, so a trailing stop the tool had just produced came
    # back as unsupported and the answer collapsed to the safe fallback.
    "trailing_stop": "trailing_stop",
    "stop": "trailing_stop",
    "stop_level": "trailing_stop",
    "atr_stop": "trailing_stop",
    "entry_close": "close",
    "adjusted_close": "adj_close",
    "price": "price",
    "last": "price",
    "last_price": "price",
    "lastprice": "price",
    "latest_price": "price",
    "current_price": "price",
    "market_price": "price",
    "settle": "price",
    "settlement": "price",
    "settle_price": "price",
    "vwap": "price",
    "现价": "price",
    "最新价": "price",
}

def _chart_fence_lines(content: str) -> set[int]:
    """Line indices inside ```chart fenced blocks.

    A chart spec is a JSON payload of tool-sourced series data — for a 60-day
    close series that is 60 numbers that all look like price claims. Validating
    them as prose rejected every answer containing a chart, which made the
    feature structurally impossible: the gate fired, the draft was rejected
    three times, and the user got the fail-closed fallback instead of a chart.
    Only ``chart`` fences are exempted, and only the fence body — prose price
    claims elsewhere in the answer are still checked, and ``make_chart``
    validates the series it returns.
    """
    inside = False
    lines: set[int] = set()
    for index, raw in enumerate(content.splitlines()):
        stripped = raw.strip()
        if not inside and stripped.startswith("```") and stripped[3:].strip().lower() == "chart":
            inside = True
            lines.add(index)
            continue
        if inside:
            lines.add(index)
            if stripped.startswith("```"):
                inside = False
    return lines




# Project-style canonical symbols. A bare model-generated ticker is still
# checked when it appears under a symbol argument key, but it is not accepted
# as user-provided identity because it lacks venue information.
_CANONICAL_SYMBOL_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"\d{3,6}\.(?:SH|SZ|BJ|SS|HK|KS|KQ)|"
    r"[A-Z][A-Z0-9&.-]{0,19}\.(?:US|NS|BO|FX|TO|V)|"
    r"[A-Z0-9]{2,15}(?:-|/)(?:USDT|USDC|USD|BTC|ETH)|"
    r"[A-Z0-9]{2,15}=[FX]"
    r")(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_ACTIONABLE_MARKET_RE = re.compile(
    r"(?:\bbuy\b|\bsell\b|\bentry\b|\btarget price\b|\bcurrent price\b|"
    r"\blatest price\b|\bprice of\b|\btrade\b|"
    r"\bvaluation of\b|\bwhat (?:is|are) .{1,80} worth\b|"
    r"\bis .{1,80} (?:listed|publicly traded)\b|"
    r"买入|卖出|入场|目标价|现价|最新价|股价|交易价格|估值|值多少钱|"
    r".{1,40}(?:是否|有没有|已经|已)(?:在.{0,20})?上市)",
    re.IGNORECASE,
)
_PRIVATE_ASSERTION_RE = re.compile(
    r"(?:\b(?:is|remains|still)\s+(?:an?\s+)?(?:private company|privately held)\b|"
    r"\bnot publicly traded\b|\bunlisted company\b|"
    r"(?:是|仍是|属于)(?:一家)?(?:私人|私营|非上市)公司|未上市|没有上市)",
    re.IGNORECASE,
)
# A bare four-digit year reads as a price to a number scanner. Observed live:
# "Price claim 2026 conflicts with observed OHLC evidence 189.8-236.54".
_BARE_YEAR_RE = re.compile(r"(?<![\d.])(?:19|20)\d{2}(?![\d.])")

# Lookback windows, sample sizes, and degrees of freedom. Observed live:
# "Price claim 20 conflicts with ..." from the phrase "20-day realized
# volatility" — the window length, not a price. Also covers "252 trading
# days", "21 sessions", "N = 20", "N-1 = 19".
_WINDOW_LENGTH_RE = re.compile(
    # Handles slash- or comma-separated runs too: "20/50/200-day moving
    # averages" names three windows and no prices. Masking only the last one
    # left 20 and 50 to be compared against the OHLC range.
    r"(?<![\d.])(?:\d{1,4}\s*[/,]\s*)*\d{1,4}\s*[-\u2013]?\s*"
    # "trading session(s)" and "trading bar(s)" must appear BEFORE the bare
    # "session"/"bar" alternatives would match only the tail: captured live as
    # "60 trading sessions" -> 60 flagged as a price.
    r"(?:trading\s+sessions?|trading\s+days?|trading\s+bars?|"
    r"days?|weeks?|months?|years?|sessions?|bars?|"
    r"periods?|observations?|candles?|closes?)\b",
    re.IGNORECASE,
)
_SAMPLE_SIZE_RE = re.compile(
    r"\b(?:N|n|df|sample\s+size|degrees\s+of\s+freedom|observations?|count)\b"
    r"\s*(?:-\s*1)?\s*[=:]\s*\d{1,6}",
    re.IGNORECASE,
)

# An indicator named with its period: "SMA 20", "SMA_{20}", "EMA(50)", "RSI 14",
# "ATR(10)", "MA200". The number is the lookback, never a price. Captured from
# the live ledger: `**SMA 20** ($212.79)` flagged 20 as conflicting with an
# OHLC range of 189.8-236.54.
_INDICATOR_PERIOD_RE = re.compile(
    r"\b(?:SMA|EMA|WMA|MA|RSI|ATR|MACD|BB|BBANDS|VWAP|ADX|STOCH|CCI|ROC|OBV)"
    r"\s*(?:_?\{)?\s*[\(\[]?\s*\d{1,4}\s*[\)\]\}]?",
    re.IGNORECASE,
)

# LaTeX-escaped percent: "59\%" is a percentage, but the bare-number scan only
# skips a literal "%" immediately after the digits.
_LATEX_PERCENT_RE = re.compile(r"(?<![\d.])\d+(?:\.\d+)?\s*\\%")

# A LaTeX subscript carrying a period: \text{SMA}_{20}. The braces defeat the
# plain indicator pattern above.
_LATEX_SUBSCRIPT_NUM_RE = re.compile(r"_\{\s*\d{1,4}\s*\}")

# "May 27", "August 20", "27 May" -- a month name beside a day number, with no
# year. Captured live from a chart's own caption: "covering the last 60 trading
# sessions from May 27 to August 20" flagged 27 and 20 as prices.
_MONTH_DAY_RE = re.compile(
    r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?\b"
    r"|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|"
    r"apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
    r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b",
    re.IGNORECASE,
)

# Words that make a number a claim about the instrument's OBSERVED price, as
# opposed to an amount. "Entry: 174.97" used to slip through because the old
# pattern demanded the literal word "price" or "level" after "entry", so a
# trade plan -- the exact place a fabricated level does damage -- was examined
# nowhere. Trailing stops, invalidation levels and "buy at" are the same
# shape. Still excluded on purpose: target, risk, size, allocation, and every
# other forward-looking or notional amount, which no evidence can confirm.
_PRICE_CONTEXT_RE = re.compile(
    r"(?:\b(?:opening|open|high|low|closing|close|price|quote)\b|"
    r"\b(?:trailing\s+stop|stop[-\s]?loss|stop)\b|"
    r"\b(?:invalidation|breakeven|cost\s+basis|last\s+traded)\b|"
    # No trailing \b after the colon: ":" is not a word character, so
    # "Entry: 174.97" failed the boundary and went unchecked. The {0,24} gap
    # lets the instrument sit between the verb and the level, which is how
    # people actually write it -- "Buy NVDA.US at 174.97".
    r"\b(?:entry|buy|sell|short|add|trim|exit)\s*:|"
    # The gap must allow a dot: the thing between the verb and the level is
    # usually the SYMBOL, and "NVDA.US" carries one. Excluding dots to avoid
    # crossing a sentence boundary meant "Buy NVDA.US at 174.97" never matched.
    r"\b(?:entry|buy|sell|short|add|trim|exit)\b[^;!?\n]{0,24}?\b(?:at|near|around)\b|"
    r"\b(?:entry|buy|target|support|resistance)\s+(?:price|level)\b|"
    # An ANALYST target is a datum and must always be checked: "the average
    # analyst target of $74.50" -- invented, against a tool returning $76.69 --
    # was never compared to anything, because the clause named no price field.
    # Kept to analyst-sourced phrasings so "a reasonable target is $240.00", an
    # opinion the gate has nothing to check, stays out of it.
    r"\b(?:analyst|consensus|mean|median|average|high|low|street)\s+target\b|"
    r"\btarget\s+(?:mean|high|low)\b|\banalyst\s+(?:price\s+)?targets?\b|"
    r"开盘价?|最高价?|最低价?|收盘价?|买入价|入场价|目标价|支撑位?|阻力位?|"
    r"现价|报价|价格|价位)",
    re.IGNORECASE,
)
# A claim that asserts an actual QUOTE. These stay on the strict comparison
# even when the value was observed somewhere: a P/E of 31.4 sitting in evidence
# must never license "AAPL.US 现价 31.4 USD". Everything else a price-context
# clause can carry -- an analyst target, an option strike, a revenue line, a
# rating bucket named "Buy" -- is checked by exact identity instead.
_QUOTE_CLAIM_RE = re.compile(
    # Bare "open"/"high"/"low" are not listed: "Open Interest" is not a quote,
    # and neither is a 52-week high mentioned in passing. The inflected forms
    # are what people use to state one.
    r"\b(?:open(?:ed|ing)|clos(?:e|ed|ing)|current\s+price|"
    r"last\s+(?:price|traded)|spot\s+price|quote)\b|现价|报价|收盘价?|开盘价?",
    re.IGNORECASE,
)
_DERIVATION_RE = re.compile(
    r"(?:\bderived\b|\bcalculated\b|\bformula\b|\bbased on\b|计算|推导|公式|基于)",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    r"(?![A-Za-z0-9_])"
)
# A line-leading ordered-list marker ("1. **标题**") is prose structure, not a
# number. Without masking it, "1." is parsed as a float and rejected downstream
# as a numeric_claim_conflict against an observed OHLC range (#BUGS-1). The
# pattern only matches a digit run at the start of a line followed by "." or ")"
# and whitespace, so an in-text decimal like "1.5" (digit after the dot) is
# never affected.
_MD_LIST_ITEM_RE = re.compile(r"^\s*\d+[.)]\s+", re.MULTILINE)
# Unitless identity constants in a symbolic rate formula are not quoted prices.
# Without this mask, ``1 - 单边成本率`` in a position-sizing formula is read as
# a one-yuan price merely because the same clause also mentions a close price.
# Keep the relaxation narrow: only 0/1 directly participating in arithmetic
# with a token explicitly labelled as a rate is removed.
_RATE_FORMULA_IDENTITY_RE = re.compile(
    r"\b[01](?=\s*[-+]\s*(?:[A-Za-z_][A-Za-z0-9_]*_?rate\b|[^\d\s()+*/=-]{0,12}(?:成本率|费率|税率|滑点率)))",
    re.IGNORECASE,
)
_DATE_RE = re.compile(r"\b(?:19|20)\d{2}[-/]\d{1,2}[-/]\d{1,2}\b")
# A year-less "8/5" is how a trading day is written in running prose, and it
# contributed 8 and 5 as candidate prices (#983). The month and day ranges are
# bounded, and both sides are fenced off from a longer slash run, so the window
# enumeration "20/50/200-day" cannot be mistaken for a date.
_SHORT_DATE_RE = re.compile(
    r"(?<![\d/])(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])(?![\d/])"
)
# A percentage range masks only its upper bound through the "%" tail check
# below, because the sign touches the second number: "1–2%" left 1 behind
# (#983). Mask the span as a whole.
_PERCENT_RANGE_RE = re.compile(
    r"\d[\d,]*(?:\.\d+)?\s*[-–—~至]\s*\d[\d,]*(?:\.\d+)?\s*[%％]"
)
# Localized calendar text carries digits that the ISO pattern above leaves
# behind: "8 月 3 日" otherwise contributes 8 and 3 as candidate prices.
_LOCALIZED_DATE_RE = re.compile(
    r"(?:(?:19|20)\d{2}\s*年\s*)?\d{1,2}\s*月(?:\s*\d{1,2}\s*[日号])?|(?:19|20)\d{2}\s*年"
)
# An aggregate amount is not a quoted price. "100 股成本 820 CNY" states a
# position cost; comparing 820 against a per-share OHLC range is a category
# error. The tradeoff is that a per-share figure written only as "成本 8.20"
# goes unchecked — provenance still requires symbol, source, and currency.
_AGGREGATE_AMOUNT_RE = re.compile(
    r"(?:成本|总额|总价|总市值|市值|合计|金额|cost|total|notional|market value)"
    r"\s*(?:为|是|约)?\s*[:：]?\s*[-+]?\d[\d,]*(?:\.\d+)?",
    re.IGNORECASE,
)
# A figure carrying a magnitude suffix is an AGGREGATE, never a share price.
# `_AGGREGATE_AMOUNT_RE` above is keyword-driven and cannot see one, so a
# fundamentals block sailed straight into the quote comparison -- and worse,
# `_NUMBER_RE` backtracks on "445.87B": the trailing letter fails its lookahead,
# so it re-matches the integer part alone and yields 445. Asked "what's the
# situation with google stock?", the answer was rejected three times and fell
# back on "$445.87B" -> 445, "$121.68B" -> 121, "$4.06 Trillion" -> 4.06, each
# compared against GOOGL's per-share range. Run 20260821_185937_63_98d717.
#
# Masked rather than scaled: an aggregate has nothing to compare against in a
# ledger of quotes, and inventing a conversion would only move the error.
_MAGNITUDE_AMOUNT_RE = re.compile(
    r"[-+]?\d[\d,]*(?:\.\d+)?\s*"
    r"(?:[KMBT]|MM|BN|TN|thousand|million|billion|trillion|万|亿|兆)"
    r"(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
# An index NAME carries a number that is not a price. "The S&P 500 benchmark
# ETF (`SPY.US`) gained..." was rejected because 500 was compared to SPY's quote
# range, and "the Nasdaq 100 (`QQQ.US`)" the same way -- so a market-summary
# answer could not be written at all. Run 20260821_200410 ("how is the market
# doing today?").
_INDEX_NAME_RE = re.compile(
    r"\b(?:s\s*&\s*p|sp|nasdaq|nyse|dow(?:\s+jones)?|russell|ftse|nikkei|cac|dax|"
    r"hang\s+seng|stoxx|msci)\s*[a-z]*\s*\d{2,5}\b",
    re.IGNORECASE,
)
# A valuation MULTIPLE is a ratio, not a price: "26.61x Price/Book" and
# "20.54x EV/Revenue" were compared against NVDA's share price. And `_NUMBER_RE`
# backtracks on the trailing "x" exactly as it does on a magnitude suffix, so
# 26.61x was read as the number 26.
_MULTIPLE_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?\s*x(?![A-Za-z0-9_])", re.IGNORECASE)
# A SIGNED currency amount is a change, not a level: "Daily Change: +$3.12" was
# compared against SPY's ~$770 quote range, and "+$4,704.90" against Bitcoin's.
# A price is never written with a leading sign.
_SIGNED_CHANGE_RE = re.compile(r"[-+]\s*[$€£¥]?\s*\d[\d,]*(?:\.\d+)?")
# An aggregate spelled out in full rather than abbreviated. "Value: $20.82B
# ($20,822,695,936)" got the suffixed form masked and the exact one compared to
# a per-share range. No equity trades near this; Berkshire A, the dearest share
# on any exchange, is under a million.
_LARGE_AGGREGATE_RE = re.compile(r"\b\d[\d,]{7,}(?:\.\d+)?\b")
# A count of people or estimates, not a price: "15 Target Opinions Stated",
# "58 covering analysts".
_OPINION_COUNT_RE = re.compile(
    r"\d[\d,]*\s+(?:\w+\s+){0,2}"
    r"(?:analysts?|opinions?|contributors?|estimates?|firms?|brokers?)\b",
    re.IGNORECASE,
)
# Quantities, horizons, lot sizes, and lookback windows are unit-bearing:
# "100 股", "1–4 周", "3 个月", "52-week", "20/50/200-day". None are prices.
# The hyphenated English compound needs its own branch: the range alternation
# consumes "-4" in "1-4 周" but stalls on "-week", which left 52 behind to be
# compared against an OHLC range (#1001). The slash enumeration shares a single
# trailing unit, so "20/50/200-day" has to be masked as one span or its first
# two window lengths survive. ASCII units carry a trailing word boundary so
# "120 more" is not read as a quantity; the CJK branch cannot, because 周 and
# 内 are both word characters and "1–4 周内" must still mask.
_QUANTITY_WITH_UNIT_RE = re.compile(
    r"\d[\d,]*(?:\.\d+)?"
    r"(?:\s*/\s*\d[\d,]*(?:\.\d+)?)*"
    r"(?:\s*[-–—~至]\s*\d[\d,]*(?:\.\d+)?)?"
    r"\s*[-–—]?\s*"
    r"(?:"
    r"(?:股|手|张|份|口|笔|倍|个月|周|天|日|年|次|个交易日|项|行)"
    r"|(?:shares?|contracts?|lots?|units?|sessions?|bars?|periods?|"
    r"wks?|weeks?|months?|days?|years?|yrs?)\b"
    r")",
    re.IGNORECASE,
)
# A conviction reading is on a labelled scale, not a price scale: the 6 in
# "CONFIDENCE: 6" is bounded by the label that introduces it. Only the value
# bound to the label is masked, so a genuine quote elsewhere in the same
# clause is still checked. The optional denominator covers "6/10" (#1001).
_LABELLED_SCORE_RE = re.compile(
    r"(?:confidence|conviction|score|rating|probability|odds|weighting|"
    r"置信度|信心|评分|得分|概率|胜率)"
    r"\s*(?:is|of|=|为|是)?\s*[:：]?\s*"
    r"[-+]?\d[\d,]*(?:\.\d+)?(?:\s*/\s*\d[\d,]*(?:\.\d+)?)?",
    re.IGNORECASE,
)
# A named indicator reads on its own scale — "RSI of 46.7" is bounded at 100,
# not quoted in the instrument's currency. The name must be adjacent to the
# value, so a bare number elsewhere in the clause stays checked. Only
# unambiguous indicator names are listed: generic words such as "momentum" or
# "volatility" sit too close to price prose to mask safely.
_INDICATOR_VALUE_RE = re.compile(
    r"\b(?:rsi|macd|atr|adx|cci|obv|kdj|boll|dif|dea|vix|iv|"
    r"sharpe|sortino|beta)\b"
    r"(?:\s*\([^)]{0,20}\))?"
    r"\s*(?:is|at|of|reads?|=|为|是)?\s*[:：]?\s*"
    r"[-+]?\d[\d,]*(?:\.\d+)?",
    re.IGNORECASE,
)
# A currency token may sit between a level marker or comparison operator and
# the number: "收盘 <$2.86", "目标位 C$6.80", "trigger at $119.68". Without
# it, the number survives masking and is compared against observed OHLC as a
# price claim even though it is a prospective level, not an observed quote.
_CURRENCY_TOKEN = r"(?:\$|US\$|C\$|HK\$|CAD|USD|CNY|HKD|¥|￥)?"
# A historical reference names a price the instrument once traded at — an
# all-time high, a 52-week extreme — and the answer is not claiming it as
# today's observed quote. "8/12 高 149.60 为 6/16 ATH 225.64 以来最高" was
# rejected because 225.64 (the June ATH) fell outside this session's observed
# OHLC range. The marker must be adjacent to the number, so a plain field
# reading such as "8/12 高 149.60" stays checked: its 高 carries no historical
# qualifier. "创历史新高" shares the 历史新高 marker and is masked with it; the
# relaxation follows the same trade-off as prospective levels — the historical
# extreme is a reference, not an assertion about the current bar.
_REFERENCE_LEVEL_RE = re.compile(
    r"(?:"
    r"\bATH\b|all[- ]?time\s+(?:high|low)|"
    r"52\s*[- ]?W(?:EEK)?\s*(?:high|low)|52\s*[- ]?W(?:EEK)?\s*高(?:点|位)?|"
    r"52\s*周(?:高|低)(?:点|位)?|"
    r"历史(?:最高|最低|新高|新低|高|低)(?:点|位|价)?|"
    r"上市以来(?:最高|最低)(?:点|位|价)?"
    r")"
    r"\s*(?:of|为|是|约|at)?\s*[:：]?\s*\(?"
    r"\s*" + _CURRENCY_TOKEN + r"\s*[-+]?\d[\d,]*(?:\.\d+)?",
    re.IGNORECASE,
)
# A date-anchored reference puts the historical extreme after the number:
# "7/10(150.57)以来最高" and "highest since 7/10 (150.57)". The parenthesized
# value is the earlier high/low, not a current quote, and was rejected against
# the session's observed window (which does not reach back to July).
_SINCE_REFERENCE_RE = re.compile(
    r"[-+]?\d[\d,]*(?:\.\d+)?\s*\)?\s*以来(?:最高|最低|高|低)(?:点|位)?"
    # Dates are masked before this runs, so "since 7/10 (150.57)" has lost its
    # date digits by the time the connector is matched.
    r"|(?:highest|lowest)\s+since[^0-9\n]{0,16}"
    r"[-+]?\d[\d,]*(?:\.\d+)?",
    re.IGNORECASE,
)
# A validation report cites a plan file by line number — "~line 206",
# "第 206 行" — and the number is a document location, not a price. Before
# this mask, "**文档 ~line 206「…」不成立" contributed 206.0 as a candidate
# price claim and was rejected against the observed OHLC range.
_LINE_REFERENCE_RE = re.compile(
    r"(?:~\s*)?\blines?\b\s*[:#]?\s*\d{1,5}(?:\s*[-–—至~]\s*\d{1,5})?"
    r"|第\s*\d{1,5}(?:\s*[-–—至~]\s*\d{1,5})?\s*行"
    r"|行\s*[:：]?\s*\d{1,5}(?:\s*[-–—至~]\s*\d{1,5})?",
    re.IGNORECASE,
)
# A numbered markdown heading ("### 6. 关键价位") names a section index, not
# a price. The ordered-list mask only covers line-leading "1." and stops at
# the "### " prefix, so the section number was extracted as a claim.
_NUMBERED_HEADING_RE = re.compile(r"(?m)^\s*#{1,6}\s*\d+(?:[.、．])?\s*")
# A ratio ("6:1 折算", "10:1") names a conversion basis, not a quote price.
_RATIO_RE = re.compile(r"\d+(?:\.\d+)?\s*[:：]\s*\d+(?:\.\d+)?")
# A currency conversion cited inside a report ("USD/CAD≈1.36") is a basis, not
# an instrument quote. But `EUR/USD` IS this project's canonical forex symbol
# (``backtest/engines/forex.py``, and akshare_loader accepts the slash form), so
# masking every ``AAA/BBB <number>`` would stop checking real FX quotes on a
# first-class market — an invented rate would pass. The pair form therefore
# requires an approximation marker, which a conversion basis carries and a quote
# does not: "USD/CAD≈1.36" is masked, bare "USD/CAD 1.36" stays checked. The
# labelled 汇率 / "exchange rate" form is unambiguous and needs no marker.
_FX_RATE_RE = re.compile(
    r"[A-Z]{3}\s*/\s*[A-Z]{3}\s*(?:≈|~|约)\s*\d+(?:\.\d+)?"
    r"|(?:汇率|FX\s*rate|exchange\s+rate)\s*(?:≈|~|=|为|是)?\s*\d+(?:\.\d+)?",
    re.IGNORECASE,
)
# A trading plan quotes levels it does not claim to have observed. In the
# committee report attached to #983, "收盘 ≥6.45 且量 ≥35M手" is an entry
# trigger, "年线 4.63 成目标区" is a target zone, and neither asserts anything
# about what the instrument traded at. Compared against observed OHLC evidence
# they were reported first as numeric_claim_unavailable (before the run fetched
# prices) and then as numeric_claim_conflict (after it did) — the same false
# positive under two codes.
#
# This is a real relaxation, so every branch is span-local and anchored to the
# token that makes the number prospective, never to a word elsewhere in the
# clause: "现价 5.97，目标位 6.45" masks 6.45 and still checks 5.97. An
# assertion carries no such token and stays checked.
#
# Branch (d) accepts a conditional opener. A number inside "若收盘 5.36" is a
# hypothesis, and a hypothesis does not misrepresent observed data the way a
# bare quote does — but it is the widest branch here, so it requires the opener
# to PRECEDE the number with no digits in between, which keeps it from reaching
# back over an assertion that was already made.
_PROSPECTIVE_LEVEL_RE = re.compile(
    r"(?:"
    # (a) comparison operator immediately before the number
    r"(?:>=|<=|≥|≤|>|<|大于|小于|不低于|不高于|高于|低于)"
    r"\s*" + _CURRENCY_TOKEN + r"\s*[-+]?\d[\d,]*(?:\.\d+)?"
    r"|"
    # (b) a level marker introducing the number
    r"(?:目标位|目标区|目标价|均值目标(?:价)?|平均目标(?:价)?|止损位?|止盈位?|触发价|触发位|触发点|上看|下看|"
    r"支撑(?:阶梯|位|线)?|阻力(?:位|线)?|压力位|压力线|support(?:\s+(?:level|line|zone))?|"
    r"resistance(?:\s+(?:level|line|zone))?|target\s+(?:price|level|zone)|trigger|stop[-\s]?loss|take[-\s]?profit)"
    r"\s*(?:为|是|至|到|on|at|of|=)?\s*[:：]?\s*"
    + _CURRENCY_TOKEN
    + r"\s*[-+]?\d[\d,]*(?:\.\d+)?"
    r"|"
    # (c) the number followed by a level marker
    r"" + _CURRENCY_TOKEN + r"[-+]?\d[\d,]*(?:\.\d+)?\s*(?:一线|附近)?\s*(?:成为?|作为|是)?\s*"
    r"(?:目标区|目标位|止损位|止盈位)"
    r"|"
    # (d) a conditional opener before the number, digits fencing the reach
    r"(?:若|如果|一旦|倘若|假如|\bif\b|\bwhen\b|\bshould\b)[^0-9\n]{0,12}"
    r"[-+]?\d[\d,]*(?:\.\d+)?"
    r")",
    re.IGNORECASE,
)
# Full-width brackets and enumeration commas delimit prose clauses. ASCII
# parentheses are deliberately not separators: an explicit derivation such as
# "(8.5 - 7.9) / 2" must stay in one segment for the formula check.
_CLAUSE_SEPARATOR_RE = re.compile(r"[,，;；。、\n（）【】]")
# The ASCII comma both separates clauses and groups thousands, and the clause
# split ran first: "收盘价 ¥1,309.22" became a clause ending in "¥1", whose 1 was
# compared against the observed 1300.01–1363.35 range and rejected as a
# conflict. That is every price above 999 written the ordinary way, and it is
# self-contradictory — ``_NUMBER_RE`` and the float conversion below it both
# already understand grouped numbers. Only a real group is removed: a comma
# needs a digit before it and exactly three digits after.
_THOUSANDS_SEPARATOR_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")


def _split_clauses(text: str) -> list[str]:
    """Split prose into clauses without breaking a grouped number apart.

    Args:
        text: One line of candidate answer text.

    Returns:
        The clause segments, with thousands separators removed so a grouped
        price survives as one number.
    """
    return _CLAUSE_SEPARATOR_RE.split(_THOUSANDS_SEPARATOR_RE.sub("", text))
_TABLE_SEPARATOR_RE = re.compile(r"^:?-{3,}:?$")

_TABLE_FIELD_ALIASES = {
    "open": "open",
    "opening": "open",
    "opening price": "open",
    "开盘": "open",
    "开盘价": "open",
    "high": "high",
    "highest": "high",
    "最高": "high",
    "最高价": "high",
    "low": "low",
    "lowest": "low",
    "最低": "low",
    "最低价": "low",
    "close": "close",
    "closing": "close",
    "closing price": "close",
    "收盘": "close",
    "收盘价": "close",
    # Level columns. A scan renders one row per candidate with its stop and
    # its nearest pivots, and those headers were unknown here -- so every
    # figure under them bypassed the price check entirely while the `close`
    # beside them was verified. They map to the price-scaled bucket rather
    # than to OHLC because they are levels, not session prices.
    "stop": "indicator_level",
    "ha stop": "indicator_level",
    "trailing stop": "indicator_level",
    "trailing stop (ha)": "indicator_level",
    "stop level": "indicator_level",
    "support": "indicator_level",
    "resistance": "indicator_level",
    "level": "indicator_level",
    "entry": "indicator_level",
    "called at": "indicator_level",
    "支撑": "indicator_level",
    "压力": "indicator_level",
}
_DATE_HEADERS = {"date", "datetime", "trade date", "timestamp", "日期", "交易日", "时间"}

# A loader's id is ASCII, but the answer follows the user's language, so a
# Chinese report names the same provider in Chinese. Demanding the ASCII id
# verbatim rejected correct prose: an answer reading "数据来源：腾讯财经" was
# reported as ``data_source_not_surfaced`` against evidence sourced from
# ``tencent``, and no rewrite short of writing the English word could pass.
_SOURCE_ALIASES = {
    "akshare": ("akshare", "ak share"),
    "baostock": ("baostock",),
    "binance": ("binance", "币安"),
    "ccxt": ("ccxt",),
    "eastmoney": ("eastmoney", "东方财富", "东财"),
    "futu": ("futu", "富途"),
    "mootdx": ("mootdx", "通达信"),
    "okx": ("okx", "欧易"),
    "pykrx": ("pykrx", "krx"),
    "sina": ("sina", "新浪"),
    "stooq": ("stooq",),
    "tencent": ("tencent", "腾讯"),
    "tushare": ("tushare",),
    "yahoo": ("yahoo", "雅虎"),
    "yfinance": ("yfinance", "yahoo", "雅虎"),
}
# "元" is how a Chinese answer writes a CNY quote, but it is also the tail of
# 港元/美元/日元, so accepting it unguarded would let an answer about a Hong Kong
# listing satisfy a CNY requirement. It counts only when no other currency's
# character owns it.
_BARE_YUAN_RE = re.compile(r"(?<![港美日欧韩台新加澳])元")
_CURRENCY_ALIASES = {
    "USD": ("usd", "us$", "美元", "美金"),
    # ¥ is how a model actually writes a CNY quote. It is the yen sign too, but
    # ``_infer_currency`` maps no venue to JPY, so nothing in this system can
    # mean yen by it; adding a JPY venue means revisiting this entry.
    "CNY": ("cny", "cnh", "rmb", "人民币", "¥", "￥"),
    "HKD": ("hkd", "hk$", "港元", "港币"),
    "KRW": ("krw", "韩元", "韩圜"),
    "INR": ("inr", "印度卢比", "卢比"),
    "CAD": ("cad", "c$", "加元", "加拿大元"),
}
_SYMBOL_HEADERS = {"symbol", "ticker", "code", "标的", "代码", "证券代码"}

# Money-shaped cell: a currency marker attached to a number. This is the
# positive test the table check keys on -- not a denylist of things that only
# look numeric. A bar count, an RSI reading, a horizon in days and a date all
# fail it for free, because none of them carry a currency marker.
_MONEY_CELL_RE = re.compile(
    r"(?:\$|US\$|C\$|HK\$|¥|￥)\s*[-+]?\d[\d,]*(?:\.\d+)?"
    r"|[-+]?\d[\d,]*(?:\.\d+)?\s*(?:USD|CAD|HKD|CNY|美元|港元|人民币)\b"
)

# Headers whose column holds a price even when the cell omits the currency
# marker. Kept deliberately tight: a header not on this list still gets
# checked cell-by-cell through _MONEY_CELL_RE.
_PRICE_HEADER_TOKENS = (
    "price", "close", "last", "spot", "stop", "level", "entry", "exit",
    "target", "trailing", "cost basis", "strike", "收盘", "价格", "止损",
)


def _utc_now() -> str:
    """Return an audit-friendly UTC timestamp."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# Provider spellings that denote one instrument. Shanghai is quoted as ``.SH``
# by Eastmoney and ``.SS`` by Yahoo, A-share tools also accept an exchange
# prefix (``sh600519``), Hong Kong codes are zero-padded to five digits, and
# ccxt writes a crypto pair with a slash. Every one of these is a spelling, not
# an identity: ``_infer_venue`` and ``_infer_currency`` below already map ``.SS``
# and ``.SH`` to the same venue and the same currency. Treating them as
# different identities made ``search_symbol("600519")`` return two candidates
# for one listing, which no tie-break could resolve, so every Shanghai listing
# resolved ``ambiguous`` and no market tool could run for the rest of the run.
_EXCHANGE_PREFIXED_RE = re.compile(r"^(SH|SZ|BJ)(\d{6})$")


def _normalize_symbol(value: Any) -> str:
    """Normalize a symbol onto one canonical identity for exact comparison.

    Args:
        value: Any provider- or model-supplied symbol spelling.

    Returns:
        The canonical spelling — uppercased, with Shanghai's ``.SS`` alias
        folded onto ``.SH``, an exchange prefix rewritten as a suffix, a Hong
        Kong code zero-padded, and a crypto pair hyphenated. Text that is not a
        symbol is returned uppercased and otherwise untouched.
    """
    symbol = str(value or "").strip()
    # A symbol read out of a Markdown table cell arrives wearing the cell's
    # formatting: **NVDA.US**, `NVDA.US`, *NVDA.US*. Left on, the emphasis
    # becomes part of the identity, the symbol filter matches no evidence at
    # all, and a CORRECT price is reported as unsupported -- a false positive
    # on the one surface where a false positive teaches the model to stop
    # quoting figures. Stripping here fixes every caller at once; the OHLC
    # table path had the same latent bug.
    symbol = symbol.strip("*`_ ").strip()
    symbol = symbol.upper().replace("/", "-")
    if not symbol:
        return ""
    prefixed = _EXCHANGE_PREFIXED_RE.match(symbol)
    if prefixed:
        return f"{prefixed.group(2)}.{prefixed.group(1)}"
    base, dot, suffix = symbol.rpartition(".")
    if not dot:
        return symbol
    if suffix == "SS":
        suffix = "SH"
    if suffix == "HK" and base.isdigit():
        base = base.zfill(5)
    return f"{base}.{suffix}"


def _symbol_from_csv_filename(stem: str) -> str | None:
    """Map a run-dir CSV stem back to a canonical project symbol.

    The bash workaround writes filesystem-safe stems: ``BYN_V.csv`` -> ``BYN.V``,
    ``PDI_TO.csv`` -> ``PDI.TO``, ``GC_F.csv`` -> ``GC=F``. A stem without a
    recognized suffix (e.g. a bare US name ``AAPL``) maps to None because the
    project convention requires an explicit venue suffix.

    Args:
        stem: CSV filename without the ``.csv`` extension.

    Returns:
        The canonical symbol, or ``None`` when the stem has no recognizable
        venue suffix.
    """
    upper = (stem or "").strip().upper()
    if not upper:
        return None
    for raw, canonical in _CSV_FILENAME_SUFFIX_MAP:
        if upper.endswith(raw) and len(upper) > len(raw):
            return upper[: -len(raw)] + canonical
    return None


def _query_key(value: Any) -> str:
    """Normalize resolver queries into stable state-machine keys."""
    return " ".join(str(value or "").casefold().split())


def _json_object(value: Any) -> dict[str, Any] | None:
    """Parse a JSON object from a tool result when possible."""
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        return None
    try:
        parsed = json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _is_number(value: Any) -> bool:
    """Return whether a value is a finite JSON-style number, excluding bool."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _coerce_csv_number(value: Any) -> int | float | None:
    """Coerce a CSV cell to a finite number, or return None.

    CSV readers return every cell as text (``"0.375"``), so a bare
    ``_is_number`` check would discard them all. Values that do not parse as a
    finite number (blank cells, ``-``, ``N/A``) return ``None``.
    """
    if _is_number(value):
        return value
    if isinstance(value, str):
        try:
            parsed = float(value.strip().replace(",", ""))
        except (TypeError, ValueError):
            return None
        if math.isfinite(parsed):
            return parsed
    return None


# "." is deliberately not a separator: a decimal price such as 8.5 would parse
# as month 8 day 5 and match a real trading day.
_YEARLESS_CLAIM_DATE_RE = re.compile(
    r"^(0?[1-9]|1[0-2])\s*[-/月]\s*(0?[1-9]|[12]\d|3[01])\s*[日号]?$"
)
_ISO_TIMESTAMP_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})")


def _timestamp_matches_claim_date(timestamp: str, date_value: str) -> bool:
    """Match an evidence timestamp against the date cell of a claim.

    The comparison used to be ``timestamp.startswith(date_value)``, which can
    only succeed when the answer repeats the year. A table whose date column
    reads ``08-05`` — the ordinary way a report writes a trading day — matched
    nothing, so every cell in the row was reported as having no supporting
    evidence while that evidence sat right there (#983: 79 such rejections in
    one run, every value inside the observed range).

    A year-less date is matched on month and day. That is deliberately looser:
    where the evidence spans more than one year, such a claim matches the same
    calendar day in either. Matching the wrong year is a smaller failure than
    matching nothing, but it is a real one, so the caller still compares the
    value against every record that matched rather than trusting the date.

    Args:
        timestamp: Evidence timestamp, normally ISO ``YYYY-MM-DD``.
        date_value: Date cell as written in the answer.

    Returns:
        True when the timestamp denotes the day the claim names.
    """
    stamp = (timestamp or "").strip()
    claim = (date_value or "").strip()
    if not stamp or not claim:
        return False
    if stamp.startswith(claim):
        return True
    yearless = _YEARLESS_CLAIM_DATE_RE.match(claim)
    iso = _ISO_TIMESTAMP_RE.match(stamp)
    if not yearless or not iso:
        return False
    return (int(iso.group(2)), int(iso.group(3))) == (
        int(yearless.group(1)),
        int(yearless.group(2)),
    )


_PRICE_SCALED_INDICATOR_RE = re.compile(
    r"^(?:sma|ema|wma|dema|tema|ma)_?\d*$|^vwap$|^upper$|^middle$|^lower$"
    r"|^latest_close$|^last_close$|^支撑$|^压力$"
    # The strategy's own levels. Without these a report could print any
    # trailing stop, support or resistance it liked: the figures sat in
    # table columns the gate did not recognise as prices, so they were
    # never compared to anything. Observed 2026-08-21: a scan reported
    # JPM's stop as 366.19 against a tool value of 361.43, GS as 1048.24
    # against 1040.84, and the draft validated clean with zero issues.
    r"|^trailing_stop(?:_ha)?$|^stop$|^support$|^resistance$|^entry_close$"
    r"|^real_close$|^price_at_signal$"
)

_SYMBOL_FIELD_KEYS = ("ticker", "symbol", "code", "instrument")


# A figure the clause itself labels as a TARGET or an estimate is not a quote,
# however the sentence goes on to compare it: "The average analyst target of
# $304.12 implies upside from the current close" mentions a close and asserts a
# target. Pairing this with the exact-identity check is what keeps it honest --
# BRO's answer carried invented targets of $74.50/$85.00/$56.00 against a tool
# returning $76.69/$90.00/$60.00, and they were refused because they were not
# in evidence, label or no label.
_TARGET_LABEL_RE = re.compile(
    r"\b(?:price\s+)?target\b|\bconsensus\b|\bestimate[sd]?\b|\bobjective\b|"
    r"目标价|一致预期",
    re.IGNORECASE,
)


def _is_sec_registered(symbol: str) -> bool:
    """Whether a bare or .US ticker appears in the SEC company-tickers table."""
    text = _normalize_symbol(symbol)
    base, _, suffix = text.rpartition(".")
    ticker = base if suffix == "US" else text
    if not ticker or "." in ticker:
        return False
    try:
        from backtest.loaders import sec_edgar_client

        return ticker.upper() in sec_edgar_client._ticker_map()
    except Exception:  # noqa: BLE001 - a table miss must never abort a call
        return False


def _fold_for_quote(text: str) -> str:
    """Strip everything a quote may restyle, keep everything it must not."""
    stripped = re.sub(r"[*_`]", "", str(text or ""))
    stripped = re.sub(r"[\u2010-\u2015\u2212]", "-", stripped)
    return re.sub(r"\s+", " ", stripped).strip().casefold()


def _outside_parens(text: str) -> str:
    """The claim with parenthetical asides removed.

    A parenthetical carries the COMPARISON, not the assertion: "Mean Price
    Target: $76.69 USD (+5.17% upside relative to $72.92 close)" asserts a
    target and merely mentions the close.
    """
    return re.sub(r"\([^()]*\)", " ", text)


def _same_instrument(left: str | None, right: str | None) -> bool:
    """Whether two canonical symbols name one instrument.

    A bare US ticker and its ``.US`` form are the same listing. The resolver is
    not consistent about which it returns -- one run locked bare "GLD" and
    "SLV.US" in the same breath -- so evidence filed under one spelling could
    not vouch for a claim resolved to the other, and the fail-closed summary
    reported an instrument twice: "GDX: 67.81-103.83" beside "GDX.US:
    76.6275-102.605". Only the domestic suffix collapses; GLD.MI stays a
    different instrument from GLD, which is the distinction that matters.
    """
    if not left or not right:
        return False
    if left == right:
        return True
    for one, other in ((left, right), (right, left)):
        base, _, suffix = one.rpartition(".")
        if suffix == "US" and base == other:
            return True
    return False


def _symbol_like_key(key: Any) -> str | None:
    """A mapping key that is itself an instrument symbol, or None.

    Deliberately strict -- it must look like a venue-suffixed or plainly
    tickerish key, so ordinary field names ("indicators", "signals") are never
    mistaken for instruments.
    """
    text = str(key or "").strip()
    if not text or text.startswith("_"):
        return None
    if not _CANONICAL_SYMBOL_RE.fullmatch(text):
        return None
    return _normalize_symbol(text)


def _symbol_field(value: Mapping[str, Any]) -> str | None:
    """The symbol a result object names for itself, if it names one.

    Used to attribute a nested block's numbers to its own instrument rather
    than to the call as a whole, which is the only workable answer when one
    call covers many tickers.
    """
    for key in _SYMBOL_FIELD_KEYS:
        candidate = value.get(key)
        if isinstance(candidate, str) and candidate.strip():
            return _normalize_symbol(candidate)
    return None


def _price_field_for_path(path: str) -> str | None:
    """Map a generic evidence JSON path to a canonical price field.

    Args:
        path: Recorded evidence field, e.g. ``"data.quote[0].last_price"``.

    Returns:
        The matching member of ``_PRICE_FIELDS``, or ``None`` when the leaf is
        not an unambiguous quote field.
    """
    # An OPTION CONTRACT's premium is not the underlying's quote, and the leaf
    # name cannot tell them apart: `get_options_chain` returns
    # `data.calls[3].last_price`, whose leaf aliases straight onto the price
    # scale. Measured on run 20260821_183306 that filed 104 premia spanning
    # 0.01-66.61 as observed prices for WMT.US, next to a real quote band of
    # 129-135. Two costs, and the second is the dangerous one: the fail-closed
    # answer reported "WMT.US: 0.01-135.16 USD", which reads as broken; and
    # 104 unrelated values landed on the same symbol's number line, so the
    # 0.5%-tolerance contradiction check could be satisfied by coincidence.
    # Excluding them makes the gate STRICTER, not weaker.
    if _OPTION_CONTRACT_PATH_RE.search(str(path or "")):
        return None
    leaf = str(path or "").rsplit(".", 1)[-1]
    leaf = re.sub(r"\[\d+\]$", "", leaf).strip().casefold()
    alias = _GENERIC_PRICE_FIELD_ALIASES.get(leaf)
    if alias is not None:
        return alias
    # Moving averages and band edges are quoted in the instrument's own
    # currency and are exactly the levels an answer cites ("above the 200-day
    # SMA at $195.25"). Unmapped, they were not comparable evidence, so a
    # figure read straight out of technical_indicators was rejected as
    # conflicting and three redrafts in a row collapsed to the safe fallback.
    # The period suffix varies (sma_20, ema_200), hence a pattern.
    # Deliberately NOT included: RSI (0-100), MACD lines, and anything else
    # not on the price scale -- admitting those would let a fabricated price
    # match a coincidental oscillator reading.
    if _PRICE_SCALED_INDICATOR_RE.match(leaf):
        return "indicator_level"
    return None


def _scan_symbols(text: str) -> set[str]:
    """Return the canonical symbols written anywhere in a blob of text."""
    return {
        _normalize_symbol(match.group(0))
        for match in _CANONICAL_SYMBOL_RE.finditer(text or "")
    }


def _infer_venue(symbol: str) -> str | None:
    """Infer a coarse venue from a project symbol."""
    upper = _normalize_symbol(symbol)
    suffixes = {
        ".US": "us",
        ".SH": "shanghai",
        ".SZ": "shenzhen",
        ".BJ": "beijing",
        ".HK": "hong_kong",
        ".KS": "kospi",
        ".KQ": "kosdaq",
        ".NS": "nse",
        ".BO": "bse",
        ".FX": "forex",
        ".TO": "toronto",
        ".V": "tsx_venture",
    }
    for suffix, venue in suffixes.items():
        if upper.endswith(suffix):
            return venue
    if "-" in upper or "/" in upper:
        return "crypto_or_fx"
    if upper.endswith("=F"):
        return "futures"
    return None


def _infer_currency(symbol: str) -> str | None:
    """Infer quote currency without performing an implicit conversion."""
    upper = _normalize_symbol(symbol)
    suffixes = {
        ".US": "USD",
        ".SH": "CNY",
        ".SZ": "CNY",
        ".BJ": "CNY",
        ".HK": "HKD",
        ".KS": "KRW",
        ".KQ": "KRW",
        ".NS": "INR",
        ".BO": "INR",
        ".TO": "CAD",
        ".V": "CAD",
    }
    for suffix, currency in suffixes.items():
        if upper.endswith(suffix):
            return currency
    for separator in ("-", "/"):
        if separator in upper:
            quote = upper.rsplit(separator, 1)[-1]
            if 3 <= len(quote) <= 5:
                return quote
    return None


def _infer_instrument_type(symbol: str, candidate_type: Any = None) -> str:
    """Normalize provider types into the identity contract."""
    raw = str(candidate_type or "").strip().casefold()
    if "fund" in raw or "etf" in raw or "trust" in raw:
        return "fund"
    if "crypto" in raw:
        return "crypto"
    if "future" in raw:
        return "future"
    if "option" in raw:
        return "option"
    if "forex" in raw or raw == "currency":
        return "forex"
    upper = _normalize_symbol(symbol)
    if upper.endswith("=F"):
        return "future"
    if upper.endswith(".FX"):
        return "forex"
    if "-" in upper or "/" in upper:
        return "crypto"
    return "listed_security"


@dataclass(frozen=True)
class IdentityRecord:
    """One versioned entity-to-instrument resolution result."""

    query: str
    status: str
    symbol: str | None = None
    venue: str | None = None
    instrument_type: str | None = None
    currency: str | None = None
    source_tool_call_id: str | None = None
    source: list[str] = field(default_factory=list)
    candidates: list[dict[str, Any]] = field(default_factory=list)
    version: int = 1
    updated_at: str = field(default_factory=_utc_now)


@dataclass(frozen=True)
class EvidenceRecord:
    """One observed, unavailable, or derived numeric evidence item."""

    call_id: str
    tool: str
    symbol: str | None
    source: str
    timestamp: str | None
    field: str
    value: int | float | None
    status: str
    currency: str | None = None
    venue: str | None = None
    currency_conversion: str | None = None


@dataclass(frozen=True)
class ToolAuthorization:
    """Deterministic decision made before a tool starts."""

    allowed: bool
    error_code: str | None = None
    message: str | None = None
    symbols: tuple[str, ...] = ()

    def error_payload(self, tool_name: str, identity: Mapping[str, Any]) -> str:
        """Render a blocked tool call as a normal structured error result."""
        return json.dumps(
            {
                "status": "error",
                "error_code": self.error_code or "identity_gate_blocked",
                "tool": tool_name,
                "message": self.message or "Tool call blocked by identity gate",
                "symbols": list(self.symbols),
                "identity": dict(identity),
                "required_action": (
                    "Call search_symbol in a separate assistant tool turn, wait for "
                    "its result, then reuse the exact locked symbol and venue. If the "
                    "resolver answers with a shortlist rather than one instrument, "
                    "show the candidates and ask the user which one to use — narrowing "
                    "the query again will not turn a genuine dual listing into one."
                ),
            },
            ensure_ascii=False,
        )


@dataclass(frozen=True)
class ValidationResult:
    """Final-answer grounding decision."""

    valid: bool
    issues: list[dict[str, Any]] = field(default_factory=list)


def _name_keys(name: Any) -> set[str]:
    """Comparable spellings of a listing's name.

    Both the name as written and the name with corporate-form words removed,
    because providers disagree about them and the disagreement decided which
    venue a query resolved to. Yahoo calls the primary US listing "Walmart
    Inc."; a Milan line item is labelled plain "WALMART". Compared raw, the
    query "walmart" matched ONLY the Milan row -- so `1WMT.MI` was locked for a
    US mega-cap and every `WMT.US` call after it was refused as a venue
    rewrite, which is a whole answer lost to a punctuation difference.

    Stripping the form words also separates a company from products that merely
    carry its brand, which a prefix test cannot: "Target Corporation" reduces
    to ``target`` while "Target Hospitality Corp" reduces to
    ``targethospitality``, and "Intel Corporation" to ``intel`` while
    "Intellicheck Inc" reduces to ``intellicheck``.
    """
    tokens = [
        token
        for token in re.split(r"[^a-z0-9\u3400-\u9fff]+", str(name or "").casefold())
        if token
    ]
    keys = {"".join(tokens)}
    stripped = [token for token in tokens if token not in _CORPORATE_FORM_WORDS]
    if stripped:
        keys.add("".join(stripped))
    keys.discard("")
    return keys


class GroundingLedger:
    """Run-scoped identity state machine and evidence ledger."""

    def __init__(
        self,
        *,
        run_dir: Path,
        user_message: str,
        history: Sequence[Mapping[str, Any]] | None = None,
    ) -> None:
        """Create a ledger and seed only authoritative prior identities.

        Args:
            run_dir: Active run directory.
            user_message: Current user request.
            history: Optional prior message history. It remains available to
                the model, but is deliberately not an authorization source for
                this run: stale identities from an earlier user subject must
                not unlock a new subject's tools.
        """
        self.run_dir = Path(run_dir)
        self.user_message = user_message
        self._identities: dict[str, IdentityRecord] = {}
        self._evidence: list[EvidenceRecord] = []
        self._tool_failures: list[dict[str, Any]] = []
        self._validations: list[dict[str, Any]] = []
        self._recovery_rounds = 0
        self._symbol_resolution_attempts = 0
        self._price_evidence_attempts = 0
        self._ingested_csvs: set[str] = set()
        # Reports a tool rendered and the answer quotes verbatim. Tool output
        # is evidence, not a claim about evidence, so these lines are blanked
        # before validation -- the same exemption ```chart``` fences already
        # get, for the same reason: checking a tool's own numbers against the
        # tool's own numbers only produces false rejections, and a rejected
        # draft is how the model learned to delete the tables instead.
        self._verbatim_blocks: list[str] = []
        # Strategy `headline` sentences: quoted, never retold. See
        # _validate_strategy_headline.
        self._strategy_headlines: set[str] = set()
        self._identity_required = bool(_ACTIONABLE_MARKET_RE.search(user_message))
        self._buffer_output = self._identity_required
        # Every instrument this run is entitled to write about: the ones the
        # user named, plus the ones a succeeding tool call passed in or returned.
        self._session_symbols: set[str] = _scan_symbols(user_message)
        # Bare tickers a succeeding call passed in, e.g. "AAPL" for the nine
        # tools whose contract is a bare US ticker. "AAPL.US" in the answer then
        # names an instrument the run really handled.
        self._session_symbol_roots: set[str] = set()

        self._seed_symbols(user_message, source="user_message")
        self.persist()

    @property
    def authorized_symbols(self) -> set[str]:
        """Return exact symbols locked before the next tool batch."""
        return {
            record.symbol
            for record in self._identities.values()
            if record.status == "locked" and record.symbol
        }

    @property
    def tool_sourced_symbols(self) -> set[str]:
        """Every instrument a SUCCEEDING tool call passed in or returned.

        Distinct from `authorized_symbols`, which holds only resolver-locked
        identities. A run whose subject arrives from a tool's OUTPUT has no
        resolver step to lock anything: `vish_scan` is called as
        {"universe": "sp500"} and returns the index's constituents, so asking
        `technical_indicators` to corroborate NVDA was refused as an unlocked
        identity — four such calls failed in run 20260821_112759_50_b973bd and
        the report still narrated the corroboration they never performed.

        A ticker that came back inside a successful tool result is not one the
        model invented, which is the thing the identity gate exists to stop.
        """
        return set(self._session_symbols) | {
            root for root in self._session_symbol_roots if root
        }

    def _is_tool_sourced(self, symbol: str, sourced: set[str]) -> bool:
        """Whether *symbol* (or its bare root) came back from a tool this run."""
        normalized = _normalize_symbol(symbol)
        if not normalized:
            return False
        return normalized in sourced or normalized.rsplit(".", 1)[0] in sourced

    @property
    def identity_status(self) -> str:
        """Return the aggregate first-class identity state.

        ``conflicting`` is the only state that outranks a successful lock: two
        sources contradicting each other about one query is a fact about the
        data, not a gap in it. Every other blocking state means "not known
        yet", and a side query that failed, went unanswered, or returned a
        shortlist must not retract an identity the run did lock — one flaky
        resolver call otherwise poisons every remaining answer in the session,
        with no path back. Per-symbol safety does not depend on this aggregate:
        a consumer still has to match a locked symbol in
        :meth:`_match_authorized_symbol` before it may run.
        """
        records = list(self._identities.values())
        if not records:
            return "unresolved" if self._identity_required else "not_required"
        statuses = {record.status for record in records}
        if "conflicting" in statuses:
            return "conflicting"
        if "locked" in statuses:
            return "locked"
        for blocking in ("ambiguous", "invalidated", "unresolved"):
            if blocking in statuses:
                return blocking
        if "not_found" in statuses:
            return "not_found"
        return "unresolved"

    @property
    def should_buffer_output(self) -> bool:
        """Unverified model prose is ALWAYS hidden from live sinks.

        This used to be conditional -- ``self._buffer_output or
        bool(self._evidence)`` -- where ``_buffer_output`` came from matching
        the user's phrasing against ``_ACTIONABLE_MARKET_RE``. The stored
        answer was gated correctly either way, but the user does not read the
        stored answer: they read the SSE ``text_delta`` stream. So when the
        phrasing dodged that regex and no evidence had been ingested yet, a
        draft the gate REJECTED was streamed to the screen in full, once per
        retry, with the safe fallback appended after it.

        Reproduced end to end: "how does nvidia look here?" against a model
        that fabricated a price streamed the invented number three times, all
        three rejections dutifully recorded in the ledger, and the user read
        the lie anyway. "what do you make of NVDA?", "any setups today?" and
        "scan my watchlist" all dodge the regex the same way.

        The gate's entire value is that an unverified number never reaches the
        screen, and no regex over the QUESTION can predict whether the ANSWER
        will contain prices. So it buffers unconditionally. The cost is that
        text appears when the draft is accepted rather than token by token;
        that is the correct trade on a real-money surface.
        """
        return True

    @property
    def validation_count(self) -> int:
        """Return the number of final drafts checked so far."""
        return len(self._validations)

    def identity_summary(self) -> dict[str, Any]:
        """Return compact identity state for traces and tool errors."""
        return {
            "status": self.identity_status,
            "authorized_symbols": sorted(self.authorized_symbols),
            "records": [asdict(record) for record in self._identities.values()],
            "recovery": self.recovery_summary(),
        }

    def recovery_summary(self) -> dict[str, Any]:
        """Return bounded-recovery budget state for traces and the artifact."""
        return {
            "rounds": self._recovery_rounds,
            "max_rounds": MAX_GROUNDING_RECOVERY_ROUNDS,
            "symbol_resolution_attempts": self._symbol_resolution_attempts,
            "max_symbol_resolution_attempts": MAX_SYMBOL_RESOLUTION_ATTEMPTS,
            "price_evidence_attempts": self._price_evidence_attempts,
            "max_price_evidence_attempts": MAX_PRICE_EVIDENCE_ATTEMPTS,
        }

    def authorize_tool_call(
        self,
        tool_name: str,
        arguments: Mapping[str, Any],
        *,
        batch_authorized_symbols: Iterable[str],
        call_id: str,
        batch_identity_status: str | None = None,
        batch_tool_sourced_symbols: Iterable[str] | None = None,
    ) -> ToolAuthorization:
        """Authorize against identity state frozen before the whole LLM batch.

        Args:
            tool_name: Requested tool.
            arguments: Model-supplied arguments.
            batch_authorized_symbols: Snapshot taken before processing any call
                from this assistant response.
            call_id: Provider tool-call identity.
            batch_identity_status: Aggregate identity status from the same
                pre-batch snapshot. Defaults to the current state for direct
                callers outside the Agent loop.

        Returns:
            An allow/block decision. Resolver calls are allowed but their result
            cannot affect another call in this same batch.
        """
        if tool_name == _RESOLVER_TOOL:
            self._identity_required = True
            self._buffer_output = True
            self._begin_resolution(str(arguments.get("query") or ""), call_id)
            return ToolAuthorization(allowed=True)

        if self._is_private_company_skill(tool_name, arguments):
            return self._authorize_private_company_skill()

        if tool_name == "load_skill" and self._identity_required:
            frozen_status = batch_identity_status or self.identity_status
            if frozen_status in _RESOLUTION_INCOMPLETE_STATUSES:
                return ToolAuthorization(
                    allowed=False,
                    error_code="identity_required",
                    message=(
                        "Market-sensitive workflow selection is blocked while instrument "
                        "resolution is in flight or contradicted; a resolver result from "
                        "this same batch cannot be consumed."
                    ),
                )
            return ToolAuthorization(allowed=True)

        symbols = tuple(self._extract_symbol_arguments(arguments))
        if not symbols:
            return ToolAuthorization(allowed=True)

        self._identity_required = True
        self._buffer_output = True
        authorized = {_normalize_symbol(item) for item in batch_authorized_symbols}
        # Frozen with the rest of the pre-batch snapshot: a symbol a tool
        # returned EARLIER IN THIS SAME BATCH must not authorize a later call
        # in it, exactly as a resolver result from the same batch may not.
        sourced = (
            {_normalize_symbol(item) for item in batch_tool_sourced_symbols}
            if batch_tool_sourced_symbols is not None
            else self.tool_sourced_symbols
        )
        frozen_status = batch_identity_status or self.identity_status
        # Only when NOTHING is pending or contested. A resolver that returned a
        # shortlist puts every candidate into the session's symbol surface, so
        # an unconditional bypass here would let an ambiguous identity
        # authorize itself -- the exact thing the shortlist block exists for.
        # `unresolved` covers the case this is for: no resolver ran at all,
        # because the subject arrived from a tool's output.
        if frozen_status in {"unresolved", "not_required"} and all(
            self._is_tool_sourced(symbol, sourced) for symbol in symbols
        ):
            return ToolAuthorization(allowed=True, symbols=symbols)
        # A contradiction about ONE query must not block every other. Asked
        # "what do you think of gold and silver?", the run locked GLD.US,
        # SLV.US, GOLD.US, GC=F and SI=F, then a side-lookup came back
        # contested -- and because `identity_status` lets "conflicting" outrank
        # "locked", 36 further calls were refused and the answer fell back.
        # Run 20260821_211333_85_c2eee7.
        #
        # `authorized_symbols` holds LOCKED records only, so a contested
        # instrument is never in it: a call for the contested name still fails
        # the match below and stays blocked, which is the protection that
        # matters. This spares only the names that resolved cleanly.
        # A ticker in the SEC's company table is a real US registrant, not
        # something the model invented -- which is the only thing this gate
        # exists to stop. Without this, a peer comparison is impossible: asking
        # for ADBE alongside MSFT, ORCL and CRM refused every call, because
        # peers are named by the model rather than resolved one at a time, and
        # a four-way `search_symbol` round-trip per question is the cost this
        # table exists to avoid. Cross-attribution is still prevented
        # downstream, where evidence is filtered per symbol.
        if (
            frozen_status == "conflicting"
            and authorized
            and symbols
            and all(
                self._match_authorized_symbol(symbol, authorized) is not None
                for symbol in symbols
            )
        ):
            frozen_status = "locked"
        # A ticker in the SEC's company table is a real US registrant, not
        # something the model invented -- which is the only thing this gate
        # exists to stop. Without it a peer comparison is impossible: asking
        # about ADBE alongside MSFT, ORCL and CRM refused every call, because
        # peers are named by the model rather than resolved one at a time, and
        # a `search_symbol` round-trip per peer is the cost this downloaded
        # table exists to avoid.
        #
        # Requires the run to ALREADY have a locked subject and no contest.
        # With nothing locked this would answer "what price should I buy SpaceX
        # at?" with Apple's quotes because AAPL.US appeared in an earlier turn;
        # while a name is contested it would pick one side of the ambiguity the
        # gate is there to surface. Cross-attribution stays prevented
        # downstream, where evidence is filtered per symbol.
        if (
            frozen_status == "locked"
            and authorized
            and symbols
            and all(_is_sec_registered(symbol) for symbol in symbols)
        ):
            return ToolAuthorization(allowed=True, symbols=symbols)
        if frozen_status != "locked" or not authorized:
            return ToolAuthorization(
                allowed=False,
                error_code=(
                    "identity_conflict"
                    if frozen_status in {"ambiguous", "conflicting", "invalidated"}
                    else "identity_required"
                ),
                message=(
                    "A canonical, non-conflicting identity was not locked before this "
                    "assistant tool-call batch started. A resolver result from this same "
                    "batch cannot be consumed."
                ),
                symbols=symbols,
            )

        mismatched = tuple(
            symbol
            for symbol in symbols
            if self._match_authorized_symbol(symbol, authorized) is None
        )
        if mismatched:
            message = (
                "Consumer symbol/venue differs from the locked resolver identity; "
                "silent suffix or exchange rewrites are forbidden."
            )
            hints = [
                hint
                for symbol in mismatched
                for hint in self._venue_mismatch_hints(symbol, authorized)
            ]
            if hints:
                message += " " + " ".join(hints)
            return ToolAuthorization(
                allowed=False,
                error_code="identity_mismatch",
                message=message,
                symbols=mismatched,
            )
        return ToolAuthorization(allowed=True, symbols=symbols)

    @staticmethod
    def _venue_mismatch_hints(
        requested_symbol: str,
        authorized_symbols: Iterable[str],
    ) -> list[str]:
        """Turn a same-issuer venue mismatch into an actionable resolver hint.

        ``BLDP.US`` against a locked ``BLDP.TO`` is not a typo of one identity;
        it is a second listing of the same company that was never resolved.
        Naming the exact ``search_symbol`` query keeps the model from retrying
        the identical unauthorized call. A bare ticker that collides with
        several locked venues gets a "use the full suffix" hint instead.
        """
        requested = _normalize_symbol(requested_symbol)
        authorized = {_normalize_symbol(item) for item in authorized_symbols}
        if "." in requested:
            base = requested.rsplit(".", 1)[0]
            same_issuer = sorted(
                item
                for item in authorized
                if "." in item and item.rsplit(".", 1)[0] == base
            )
            if same_issuer:
                return [
                    f"[{requested_symbol} is a second venue of {', '.join(same_issuer)}; "
                    f"call search_symbol('{requested_symbol}') in a separate turn "
                    f"before querying it.]"
                ]
            return []
        matches = sorted(
            item
            for item in authorized
            if "." in item and item.rsplit(".", 1)[0] == requested
        )
        if len(matches) > 1:
            return [
                f"[{requested_symbol} matches multiple locked identities "
                f"({', '.join(matches)}); use the full venue-suffixed symbol.]"
            ]
        return []

    @staticmethod
    def _match_authorized_symbol(
        requested_symbol: str,
        authorized_symbols: Iterable[str],
    ) -> str | None:
        """Map a consumer argument to one unique locked canonical symbol.

        Both sides are canonicalized first, so a provider alias (``600519.SS``),
        an exchange prefix (``sh600519``), an unpadded Hong Kong code
        (``700.HK``) or a slashed pair (``BTC/USDT``) addresses the instrument
        it names rather than being read as a silent venue rewrite.

        A bare code carries no venue, so it is accepted only when exactly one
        locked identity has it as its base. That uniqueness — not a list of
        which tools are allowed to use one — is what makes a bare ticker safe.
        The list this replaced named nine tools while eleven documented
        argument spellings across the registry were bare or prefixed, so the
        tools' own schema examples were being rejected.

        Args:
            requested_symbol: Model-supplied symbol argument.
            authorized_symbols: Symbols locked before the tool batch.

        Returns:
            The unique canonical identity consumed by the argument, or ``None``.
        """
        requested = _normalize_symbol(requested_symbol)
        authorized = {_normalize_symbol(item) for item in authorized_symbols}
        if requested in authorized:
            return requested
        if "." in requested:
            # Adding the DOMESTIC venue to a bare lock is not a rewrite. The
            # resolver is inconsistent about the suffix -- asked about gold and
            # silver it locked bare "GLD" but "SLV.US" -- so `vish_signal` and
            # `technical_indicators` on GLD.US were refused as venue rewrites
            # while the same call on SLV.US ran. The run then held two
            # identities for one instrument, and the fail-closed summary listed
            # both: "GDX: 67.81-103.83" beside "GDX.US: 76.6275-102.605".
            # Run 20260821_191318_44_9ac002.
            #
            # Only ".US", and only onto a BARE lock. GLD.MI against a locked
            # GLD is a real venue rewrite and still blocked, which is the whole
            # point of this check.
            base, _, suffix = requested.rpartition(".")
            if suffix == "US" and base in authorized:
                return base
            return None
        matches = [
            symbol
            for symbol in authorized
            if "." in symbol and symbol.rsplit(".", 1)[0] == requested
        ]
        return matches[0] if len(matches) == 1 else None

    def ingest_tool_result(
        self,
        *,
        tool_name: str,
        arguments: Mapping[str, Any],
        result: str,
        call_id: str,
        success: bool,
    ) -> None:
        """Consume the full untruncated tool result and persist its evidence.

        Args:
            tool_name: Executed tool name.
            arguments: Exact normalized tool arguments.
            result: Full raw result, before model-context truncation.
            call_id: Provider tool-call identity.
            success: Result-envelope success classification.
        """
        payload = _json_object(result)
        if not success:
            self._record_tool_failure(tool_name, call_id, result)
            if tool_name == _RESOLVER_TOOL:
                self._finish_failed_resolution(arguments, call_id)
            self.persist()
            return

        self._track_session_symbols(arguments, result)
        self._collect_strategy_headlines(payload)
        if tool_name == _RESOLVER_TOOL:
            self._ingest_resolution(arguments, payload, call_id)
        elif tool_name == "get_market_data":
            self._ingest_market_data(arguments, payload, call_id)
        elif payload is not None:
            self._ingest_generic_numeric(tool_name, arguments, payload, call_id)
        self.persist()

    @staticmethod
    def _fold(text: str) -> str:
        return _fold_for_quote(text)

    def _collect_strategy_headlines(self, payload: dict[str, Any] | None) -> None:
        """Remember every `headline` sentence a strategy tool returned.

        The headline is one sentence carrying the state, the bar count, whether
        the bar is a fresh flip or a continuation, and BOTH closes. Paraphrased,
        every one of those can go wrong at once while each individual number
        still sits in evidence, so nothing downstream objects. Measured on
        "whats with walmart?": `bars_in_state: 2` was written up as a "fresh
        flip" (a fresh flip is one bar), `distance_to_stop_pct: -3.8` became
        "3.70%", and the real close 103.7 was labelled the Heikin-Ashi close
        when the HA close was 103.455.
        """
        if not isinstance(payload, dict):
            return

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                text = node.get("headline")
                if isinstance(text, str) and text.strip():
                    self._strategy_headlines.add(text.strip())
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(payload)

    def _validate_strategy_headline(self, content: str) -> list[dict[str, Any]]:
        """Require the strategy's own sentence, not a retelling of it."""
        if not self._strategy_headlines:
            return []
        # Compared on SUBSTANCE, not formatting. A byte-exact test rejected
        # answers that had quoted the sentence correctly and merely bolded a
        # word or wrapped a line, which sent the draft round the correction
        # loop and out to the fail-closed summary -- the very failure this
        # check exists to prevent. What must survive is the words and the
        # numbers; emphasis, backticks, whitespace and dash style may not.
        folded = _fold_for_quote(content)
        if any(_fold_for_quote(text) in folded for text in self._strategy_headlines):
            return []
        example = sorted(self._strategy_headlines, key=len)[-1]
        return [
            {
                "code": "strategy_headline_not_quoted",
                "message": (
                    "The strategy state must be quoted from the tool's own "
                    "`headline`, word for word, not restated. Paraphrasing it has "
                    "turned a 2-bar continuation into a \"fresh flip\" and swapped "
                    "the traded close for the Heikin-Ashi one. Use exactly: "
                    f"{example}"
                ),
            }
        ]

    def register_verbatim_block(self, block: str) -> None:
        """Record a report a tool rendered itself, so it is exempt from checks."""
        if block and block not in self._verbatim_blocks:
            self._verbatim_blocks.append(block)
            self.persist()

    def _blank_verbatim_blocks(self, content: str) -> str:
        """Blank out tool-rendered lines, preserving line indices.

        Lines are emptied rather than removed so every issue the validators
        report still points at the line it found -- the skip sets in
        ``_validate_price_claims`` are index-based.
        """
        if not self._verbatim_blocks:
            return content
        blanked = content
        for block in self._verbatim_blocks:
            if block in blanked:
                blanked = blanked.replace(block, "\n" * block.count("\n"))
        return blanked

    def validate_final_answer(self, content: str) -> ValidationResult:
        """Validate identity assertions and numeric price claims.

        Args:
            content: Candidate assistant answer.

        Returns:
            A deterministic validation result. A record containing only the
            answer hash and structured issues is appended to the artifact.
        """
        self._ingest_run_dir_ohlc_csvs()
        checked = self._blank_verbatim_blocks(content)
        issues: list[dict[str, Any]] = []
        issues.extend(self._validate_identity(checked))
        issues.extend(self._validate_unsourced_symbols(checked))
        issues.extend(self._validate_price_claims(checked))
        issues.extend(self._validate_strategy_headline(content))
        # A draft whose ONLY fault is an unquoted headline is still shipped.
        # The check earns its place -- paraphrased, that sentence turned a
        # 2-bar continuation into a "fresh flip" -- but every figure in it is
        # separately verified above, so failing the draft over the wording
        # bought nothing and cost the reader the answer: two runs went
        # correction, correction, fail-closed summary on it alone.
        # It still rides along in `issues`, so the correction prompt names it.
        blocking = [
            issue for issue in issues
            if issue.get("code") != "strategy_headline_not_quoted"
        ]
        result = ValidationResult(valid=not blocking, issues=issues)
        self._validations.append(
            {
                "attempt": len(self._validations) + 1,
                "checked_at": _utc_now(),
                "content_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
                "valid": result.valid,
                "issues": issues,
            }
        )
        self.persist()
        return result

    def correction_prompt(self, validation: ValidationResult) -> str:
        """Build bounded feedback for one rejected model draft."""
        lines = [
            "[GROUNDING GATE] The previous draft was rejected and was not released to the user.",
            "Correct every issue using the existing structured identity and tool evidence:",
        ]
        for issue in validation.issues[:12]:
            lines.append(f"- {issue.get('message', issue.get('code', 'grounding error'))}")
        lines.extend(
            [
                "Reuse the exact locked symbol and venue.",
                # A rejected draft gets rewritten more defensively each round,
                # and a chart is the first thing to fall out. Observed live:
                # attempt 1 contained the chart the user asked for, attempts 2
                # and 3 replaced it with a fundamentals table that satisfied
                # the gate. Fixing the issue must not mean dropping the answer.
                "If your rejected draft contained a ```chart block, KEEP it "
                "verbatim in the rewrite. Fix the prose around it. Never drop "
                "a chart, table, or section to satisfy this gate — the gate "
                "objects to unsupported numbers, not to the shape of the answer.",
                "Show the arithmetic ONLY for a number no tool returned -- a figure a "
                "tool gave you needs no derivation. Keep it inline, e.g. "
                "\"derived: (348.43 + 351.78) / 2 = 350.11\"; the keyword and the whole "
                "equation must sit in one clause, so do not put a comma inside it. Do "
                "not build a table of source inputs and formulas.",
                "Do not attach figures to a symbol no tool call in this session handled; "
                "report it as not retrieved instead.",
                # The gutting failure, seen twice: told its figures were wrong,
                # the model deleted the analysis instead of correcting it and
                # shipped "The analysis is complete. Here are logical next
                # steps" with no analysis above it. That draft validates clean
                # -- it contains no numbers at all -- so nothing downstream
                # catches it.
                "Rewrite the SAME answer with the flagged figures corrected. Do not "
                "replace it with a summary, a list of next steps, or an offer to dig "
                "deeper: an answer with no numbers passes this gate and tells the "
                "reader nothing. Every section you already wrote stays, at the same "
                "length; only the flagged figures change. If a figure cannot be "
                "sourced, write that one line as not retrieved and keep the rest.",
            ]
        )
        recovery = self.recovery_action(validation)
        if recovery == _RESOLVER_TOOL:
            lines.extend(
                [
                    "Instrument identity is unresolved. Call `search_symbol` for the "
                    "candidate name in a separate tool-call turn, lock the exact canonical "
                    "symbol and venue it returns, then call `get_market_data` before finalizing.",
                    "Do NOT ask the user to confirm or continue while this read-only recovery "
                    "remains available.",
                ]
            )
        elif recovery == "get_market_data":
            lines.extend(
                [
                    "Identity is locked but price evidence is missing. Call `get_market_data` "
                    "for the locked canonical symbol and venue in a separate tool-call turn, "
                    "then regenerate and re-validate the final answer.",
                    "Do NOT ask the user to confirm or continue while this read-only recovery "
                    "remains available.",
                ]
            )
        else:
            lines.append(
                "If evidence is genuinely unavailable or conflicting and recovery is "
                "exhausted, say so and ask for clarification; do not guess."
            )
        return "\n".join(lines)

    def recovery_action(self, validation: ValidationResult) -> str | None:
        """Decide the next safe read-only recovery step for a rejected draft.

        Returns ``search_symbol`` when instrument identity is unresolved and
        resolution attempts remain; ``get_market_data`` when identity is locked
        but a price claim has no observed evidence and fetch attempts remain;
        otherwise ``None`` (genuinely ambiguous, conflicting, or exhausted —
        the loop must then ask the user or fail closed).

        This is the deterministic half of #1081: recoverable missing evidence is
        often obtainable through read-only tools, so a rejected draft should
        drive the original task forward instead of stopping.
        """
        if self._recovery_rounds >= MAX_GROUNDING_RECOVERY_ROUNDS:
            return None
        if self._identity_required and self.identity_status == "unresolved":
            if self._symbol_resolution_attempts < MAX_SYMBOL_RESOLUTION_ATTEMPTS:
                return _RESOLVER_TOOL
            return None
        if self.identity_status == "locked" and any(
            issue.get("code") in {"numeric_claim_unavailable", "unsourced_symbol_figures"}
            for issue in validation.issues
        ):
            if self._price_evidence_attempts < MAX_PRICE_EVIDENCE_ATTEMPTS:
                return "get_market_data"
        return None

    def record_recovery(self, action: str) -> None:
        """Account one bounded recovery attempt against its budget."""
        self._recovery_rounds += 1
        if action == _RESOLVER_TOOL:
            self._symbol_resolution_attempts += 1
        elif action == "get_market_data":
            self._price_evidence_attempts += 1

    def recovery_prompt(self, action: str, validation: ValidationResult) -> str:
        """Build an executable next-step message for one bounded recovery turn."""
        if action == _RESOLVER_TOOL:
            return (
                "[GROUNDING RECOVERY] Instrument identity is not yet locked and is "
                "recoverable with read-only tools. Call `search_symbol` for the candidate "
                "name in a separate assistant tool-call turn, lock and reuse the exact "
                "canonical symbol and venue it returns, then call `get_market_data`. "
                "Do NOT ask the user to confirm or continue while this read-only recovery "
                "remains available, and do NOT finalize yet."
            )
        if action == "get_market_data":
            return (
                "[GROUNDING RECOVERY] Identity is locked but price evidence is missing. "
                "Call `get_market_data` for the locked canonical symbol and venue in a "
                "separate tool-call turn and use its existing bounded provider fallback, "
                "then regenerate and re-validate the final answer. Do NOT ask the user to "
                "confirm or continue while this read-only recovery remains available, and "
                "do NOT finalize yet."
            )
        return self.correction_prompt(validation)

    def redact_unverified(self, content: str, validation: "ValidationResult") -> str | None:
        """Keep the draft, drop only the lines carrying a rejected figure.

        Replacing a whole answer with a range dump is not a safe answer, it is
        no answer: the reader asked what to make of a stock and got
        "GLD.US: 358.86-426.48 USD". Every rejection names the exact claim it
        refused, so the analysis, the prose and every verified number can stay
        and only the offending lines need to go. That keeps the promise the
        gate exists for -- an unverified number never reaches the screen --
        without throwing away the answer around it.

        Returns None when nothing survives worth showing, so the caller can
        fall through to :meth:`safe_fallback`.
        """
        claims = {
            str(issue.get("claim") or "").strip()
            for issue in validation.issues
            if str(issue.get("claim") or "").strip()
        }
        if not claims:
            return None
        kept: list[str] = []
        for line in content.splitlines():
            stripped = line.strip()
            # A claim is a clause, so it can be a fragment of its line; a table
            # row is refused whole. Either way the LINE is what has to go.
            if stripped and any(
                claim in stripped or stripped in claim for claim in claims
            ):
                continue
            kept.append(line)
        body = "\n".join(kept).strip()
        # Everything that is not a heading counts. This used to require 200
        # characters of PROSE, excluding any line starting with "#", "|", "-"
        # or "*" -- which in a financial answer is the tables, the bullets and
        # the section headers, i.e. almost all of it. So a rich answer with one
        # bad figure kept failing this test, redaction returned None, and the
        # reader got the range dump the redaction exists to prevent. Measured
        # on "whats with walmart?" and "is nvidia overvalued right now?", both
        # of which had fetched their peers successfully.
        kept_rows = [
            line for line in body.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        if len("".join(kept_rows)) < 120:
            return None
        note = (
            "\n\n_Some figures could not be checked against this run's tool data "
            "and were left out. Ask me to re-pull them._"
        )
        return body + note

    def safe_fallback(self) -> str:
        """Return a deterministic fail-closed answer after repeated rejection."""
        is_zh = bool(re.search(r"[\u3400-\u9fff]", self.user_message))
        # The SAME record set the validator compares claims against, not the
        # narrower open/high/low/close-only view. A scan whose evidence came
        # from vish_signal and technical_indicators held 194 verified rows and
        # still fell through to "I could not pin down which instrument this
        # is" -- a statement about identity, when the actual rejection was
        # unsupported numbers, and flatly untrue given what had been observed.
        # A fail-closed answer should report what WAS verified; that is a real
        # answer, and the one thing the user can act on.
        price_records = self._comparable_price_records()
        if price_records:
            by_symbol: dict[str, list[EvidenceRecord]] = {}
            for record in price_records:
                symbol = record.symbol or "unknown"
                # Fold a bare ticker into its .US form, or one instrument is
                # reported twice: "IONQ: 32.39-49.8" beside "IONQ.US:
                # 31.81-54.76" reads as two different things.
                existing = next(
                    (key for key in by_symbol if _same_instrument(key, symbol)), None
                )
                if existing and len(symbol) > len(existing):
                    by_symbol[symbol] = by_symbol.pop(existing)
                    existing = symbol
                by_symbol.setdefault(existing or symbol, []).append(record)
            facts = []
            for symbol, records in sorted(by_symbol.items()):
                values = [float(record.value) for record in records if record.value is not None]
                currency = next((record.currency for record in records if record.currency), None)
                sources = sorted({record.source for record in records if record.source})
                source_label = "/".join(sources) if sources else "unknown"
                unit = f" {currency}" if currency else ""
                facts.append(
                    f"{symbol}: {min(values):g}–{max(values):g}{unit} "
                    f"(source: {source_label}; currency conversion: none)"
                )
            joined = "；".join(facts) if is_zh else "; ".join(facts)
            if is_zh:
                return (
                    f"以下是我能从工具数据中核实的内容：{joined}。\n\n"
                    "其余数字无法与该证据核对，因此我没有列出，而不是猜测。"
                    "你可以让我重新拉取数据，或指定某个数字，我会展示推导过程。"
                )
            # Speak to the user, not about the machinery. The old wording
            # ("I rejected the previous draft…") referenced a draft the user
            # never saw and read as an internal log leaking into the answer.
            # Lead with the evidence that WAS verified — that is a real,
            # useful answer — then say plainly what is missing and why.
            return (
                f"Here is what I could verify from the tool data: {joined}.\n\n"
                "I could not confirm the remaining figures against that evidence, "
                "so I have left them out rather than guess. Ask me to re-pull the "
                "data, or for a specific number and I will show the derivation."
            )
        if is_zh:
            return (
                "当前无法安全确认标的身份或价格证据，因此没有生成交易结论。"
                "请确认候选证券代码和交易所后再继续。"
            )
        return (
            "I could not pin down which instrument this is, or find price evidence I "
            "trust, so I have not given you numbers. Tell me the exact symbol and "
            "exchange and I will pull it again."
        )

    def persist(self) -> None:
        """Atomically persist the current structured ledger."""
        artifact_dir = self.run_dir / "artifacts"
        try:
            artifact_dir.mkdir(parents=True, exist_ok=True)
            path = artifact_dir / GROUNDING_ARTIFACT
            temp = path.with_suffix(path.suffix + ".tmp")
            payload = {
                "schema_version": 1,
                "updated_at": _utc_now(),
                "identity": self.identity_summary(),
                "session_symbols": sorted(self._session_symbols),
                "session_symbol_roots": sorted(self._session_symbol_roots),
                "evidence": [asdict(record) for record in self._evidence],
                "tool_failures": list(self._tool_failures),
                "validations": list(self._validations),
                # The exact bytes the answer is required to carry. This is what
                # a numeric audit of the report diffs against.
                "verbatim_blocks": list(self._verbatim_blocks),
            }
            temp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            temp.replace(path)
        except OSError:
            # Grounding decisions remain in memory; a read-only/broken artifact
            # directory must not crash the agent's error path.
            return

    def _seed_symbols(self, text: str, *, source: str) -> None:
        """Lock exact symbols explicitly supplied by a user."""
        for match in _CANONICAL_SYMBOL_RE.finditer(text or ""):
            symbol = _normalize_symbol(match.group(0))
            key = f"explicit:{symbol}"
            existing = self._identities.get(key)
            version = existing.version + 1 if existing else 1
            self._identities[key] = IdentityRecord(
                query=symbol,
                status="locked",
                symbol=symbol,
                venue=_infer_venue(symbol),
                instrument_type=_infer_instrument_type(symbol),
                currency=_infer_currency(symbol),
                source_tool_call_id=source,
                source=[source],
                version=version,
            )
            self._identity_required = True
            self._buffer_output = True

    def _begin_resolution(self, query: str, call_id: str) -> None:
        """Enter unresolved state before the resolver executes."""
        key = _query_key(query) or f"call:{call_id}"
        existing = self._identities.get(key)
        self._identities[key] = IdentityRecord(
            query=query,
            status="unresolved",
            source_tool_call_id=call_id,
            version=(existing.version + 1) if existing else 1,
        )
        self.persist()

    def _finish_failed_resolution(
        self,
        arguments: Mapping[str, Any],
        call_id: str,
    ) -> None:
        """Mark transport/business failure as invalidated, never not-found."""
        query = str(arguments.get("query") or "")
        key = _query_key(query) or f"call:{call_id}"
        existing = self._identities.get(key)
        self._identities[key] = IdentityRecord(
            query=query,
            status="invalidated",
            source_tool_call_id=call_id,
            version=(existing.version + 1) if existing else 1,
        )

    def _ingest_resolution(
        self,
        arguments: Mapping[str, Any],
        payload: dict[str, Any] | None,
        call_id: str,
    ) -> None:
        """Advance unresolved identity from a structured resolver result."""
        data = payload.get("data") if isinstance(payload, dict) else None
        data = data if isinstance(data, dict) else {}
        query = str(data.get("query") or arguments.get("query") or "")
        key = _query_key(query) or f"call:{call_id}"
        existing = self._identities.get(key)
        version = (existing.version + 1) if existing else 1

        if not isinstance(payload, dict) or payload.get("ok") is False:
            self._identities[key] = IdentityRecord(
                query=query,
                status="invalidated",
                source_tool_call_id=call_id,
                version=version,
            )
            return

        raw_candidates = data.get("candidates")
        candidates = [dict(item) for item in raw_candidates if isinstance(item, dict)] if isinstance(raw_candidates, list) else []
        sources = data.get("sources") if isinstance(data.get("sources"), dict) else {}
        if not candidates:
            # "This entity does not exist" may only be concluded when every
            # source that could answer did answer. Counting two clean sources
            # instead was unreachable for a Chinese query — Yahoo cannot serve
            # one at all — so an entity that simply is not listed came back as
            # ``invalidated``, which blocks the run rather than answering it.
            # A source that skipped an unsupported query shape is not an outage.
            clean_sources = [
                str(name)
                for name, value in sources.items()
                if str(value).casefold() == "ok"
            ]
            failed_sources = [
                str(name)
                for name, value in sources.items()
                if str(value).casefold() != "ok"
                and not str(value).casefold().startswith("skipped")
            ]
            self._identities[key] = IdentityRecord(
                query=query,
                status="not_found" if clean_sources and not failed_sources else "invalidated",
                source_tool_call_id=call_id,
                source=clean_sources,
                candidates=[],
                version=version,
            )
            return

        chosen = self._choose_candidate(query, candidates)
        if chosen is None:
            self._identities[key] = IdentityRecord(
                query=query,
                status="ambiguous",
                source_tool_call_id=call_id,
                candidates=candidates,
                version=version,
            )
            return

        symbol = _normalize_symbol(chosen.get("symbol"))
        if not symbol:
            self._identities[key] = IdentityRecord(
                query=query,
                status="invalidated",
                source_tool_call_id=call_id,
                candidates=candidates,
                version=version,
            )
            return

        # A query that already spells a canonical symbol is asserting one, so a
        # resolver answering with a different instrument contradicts it rather
        # than refining it. This generalizes the ``.SS``/``.SH`` alias check it
        # replaces: that one fired on one exchange's two spellings and stayed
        # silent on an actual cross-exchange swap, which is the case that
        # matters.
        asserted = _scan_symbols(query)
        if asserted and symbol not in asserted:
            conflicting = list(candidates)
            conflicting.extend({"symbol": item, "source": ["query"]} for item in sorted(asserted))
            self._identities[key] = IdentityRecord(
                query=query,
                status="conflicting",
                source_tool_call_id=call_id,
                candidates=conflicting,
                version=version,
            )
            return

        if existing and existing.status == "locked" and existing.symbol != symbol:
            conflicting = list(candidates)
            conflicting.insert(0, {"symbol": existing.symbol, "source": existing.source})
            self._identities[key] = IdentityRecord(
                query=query,
                status="conflicting",
                source_tool_call_id=call_id,
                candidates=conflicting,
                version=version,
            )
            return

        source_names = []
        for value in [chosen.get("source"), *(chosen.get("also_from") or [])]:
            name = str(value or "").strip()
            if name and name not in source_names:
                source_names.append(name)
        venue = str(chosen.get("exchange") or chosen.get("market") or "").strip() or _infer_venue(symbol)
        self._identities[key] = IdentityRecord(
            query=query,
            status="locked",
            symbol=symbol,
            venue=venue,
            instrument_type=_infer_instrument_type(symbol, chosen.get("type")),
            currency=_infer_currency(symbol),
            source_tool_call_id=call_id,
            source=source_names,
            candidates=candidates,
            version=version,
        )
        self._supersede_shortlists(symbol)

    def _supersede_shortlists(self, symbol: str) -> None:
        """Retire ambiguous shortlists that this lock has just answered.

        A screening query resolves to many candidates by design. Once one of
        them is locked by a later, narrower resolution, the earlier shortlist is
        answered rather than unresolved — leaving it ``ambiguous`` blocks every
        final answer in the run for the rest of the session (#955).

        Args:
            symbol: Canonical symbol locked by the current resolution.
        """
        for key, record in self._identities.items():
            if record.status != "ambiguous":
                continue
            offered = {
                _normalize_symbol(candidate.get("symbol")) for candidate in record.candidates
            }
            if symbol in offered:
                self._identities[key] = replace(
                    record, status="superseded", updated_at=_utc_now()
                )

    @staticmethod
    def _choose_candidate(
        query: str,
        candidates: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        """Choose only a unique or strongly corroborated resolver candidate.

        Candidates are collapsed onto their canonical symbol first. Two rows
        that differ only by a provider's suffix convention describe one listing,
        and counting them as rival candidates is what left every Shanghai query
        with two "exact" matches and therefore no choice at all.
        """
        by_symbol: dict[str, dict[str, Any]] = {}
        for candidate in candidates:
            by_symbol.setdefault(_normalize_symbol(candidate.get("symbol")), candidate)
        candidates = list(by_symbol.values())
        # A foreign line is never the answer when the resolver also offers a US
        # one. "walmart" equalled the Milan listing's name exactly -- the NMS
        # primary is "Walmart Inc.", which does not -- so `1WMT.MI` was locked
        # for a US mega-cap and every consumer call was then refused as a venue
        # rewrite. Filtered rather than hardcoded: a query with no US candidate
        # at all still resolves normally.
        domestic = [
            candidate
            for candidate in candidates
            if str(candidate.get("market") or "").casefold() == "us"
        ]
        if domestic:
            candidates = domestic
        if len(candidates) == 1:
            return candidates[0]
        normalized_query = re.sub(r"[^a-z0-9\u3400-\u9fff]", "", query.casefold())
        exact: list[dict[str, Any]] = []
        strong: list[dict[str, Any]] = []
        for candidate in candidates:
            symbol = _normalize_symbol(candidate.get("symbol"))
            base = symbol.split(".", 1)[0].split("-", 1)[0].split("/", 1)[0]
            comparable = {
                re.sub(r"[^a-z0-9\u3400-\u9fff]", "", base.casefold()),
                re.sub(r"[^a-z0-9\u3400-\u9fff]", "", symbol.casefold()),
            }
            comparable |= _name_keys(candidate.get("name"))
            for alias in candidate.get("also_named") or []:
                comparable |= _name_keys(alias)
            if normalized_query and normalized_query in comparable:
                exact.append(candidate)
            if candidate.get("also_from") or candidate.get("cik"):
                strong.append(candidate)
        # A bare name-string equality must not outrank a registrant-corroborated
        # match. Where both exist and disagree, neither is locked.
        if len(exact) == 1 and (not strong or exact[0] in strong):
            return exact[0]
        # Several listings of one company all match the name once corporate
        # forms are stripped -- "Walmart Inc." on NMS, "WALMART INC" in Mexico,
        # "WALMART" in Milan. The registrant-corroborated one is the primary;
        # a foreign line carries neither a CIK nor a second source.
        corroborated = [candidate for candidate in exact if candidate in strong]
        if len(corroborated) == 1:
            return corroborated[0]
        if len(strong) == 1:
            return strong[0]
        # Last resort: the query BEGINS with a corroborated candidate's ticker.
        # Name matching cannot help when the provider names the company in
        # another language: it returns Alphabet as 谷歌-A / 谷歌-C, so
        # `search_symbol("google")` locked nothing and the four consumer calls
        # behind it were refused until the model re-searched "GOOGL".
        # Run 20260821_184941_95_110446.
        #
        # Longest ticker wins, so "google" takes GOOGL over GOOG -- the closer
        # match to what was typed -- while "goog" still takes GOOG. Both are
        # Alphabet on one CIK, so this picks a SHARE CLASS, never a different
        # company. Corroboration is still required, which keeps a leveraged ETF
        # on the same root ("GGLL", Direxion Daily GOOGL Bull 2X) out of it.
        by_length = sorted(
            (
                (len(base), candidate)
                for candidate in strong
                for base in [
                    _normalize_symbol(candidate.get("symbol")).split(".", 1)[0].casefold()
                ]
                if len(base) >= 3 and normalized_query.startswith(base)
            ),
            key=lambda pair: -pair[0],
        )
        if by_length and (len(by_length) == 1 or by_length[0][0] > by_length[1][0]):
            return by_length[0][1]
        return None

    def _authorize_private_company_skill(self) -> ToolAuthorization:
        """Keep private-company routing symmetric with locked listing evidence."""
        locked_listings = [
            record
            for record in self._identities.values()
            if record.status == "locked"
            and record.instrument_type in {"listed_security", "fund"}
        ]
        if locked_listings:
            return ToolAuthorization(
                allowed=False,
                error_code="identity_conflict",
                message=(
                    "A resolver has locked this entity to a listed security. Model memory "
                    "cannot replace that evidence with a private-company workflow."
                ),
                symbols=tuple(
                    record.symbol for record in locked_listings if record.symbol
                ),
            )
        if self.identity_status == "not_found" or not self._identity_required:
            return ToolAuthorization(allowed=True)
        return ToolAuthorization(
            allowed=False,
            error_code="identity_required",
            message=(
                "Private-company routing requires a completed resolver result with clean "
                "not_found status; current identity is unresolved, ambiguous, or invalidated."
            ),
        )

    @staticmethod
    def _is_private_company_skill(
        tool_name: str,
        arguments: Mapping[str, Any],
    ) -> bool:
        """Return whether this call selects a private-company skill."""
        if tool_name != "load_skill":
            return False
        name = str(arguments.get("name") or "").strip().casefold()
        return name in _PRIVATE_COMPANY_SKILL_NAMES or (
            "private" in name and "company" in name
        )

    @staticmethod
    def _extract_symbol_arguments(arguments: Mapping[str, Any]) -> list[str]:
        """Extract model-selected identities from well-known argument keys."""
        symbols: list[str] = []
        for key, value in arguments.items():
            if str(key).casefold() not in _SYMBOL_ARGUMENT_KEYS:
                continue
            values = value if isinstance(value, (list, tuple, set, frozenset)) else [value]
            for item in values:
                if not isinstance(item, (str, int)):
                    continue
                symbol = _normalize_symbol(item)
                if symbol and symbol not in symbols:
                    symbols.append(symbol)
        return symbols

    def _track_session_symbols(
        self,
        arguments: Mapping[str, Any],
        result: str,
    ) -> None:
        """Widen the run's instrument surface from one succeeding tool call.

        Both sides of a successful call count. The result is the strong signal —
        a resolver shortlist, an OHLC panel, a filing index. The arguments are
        the weaker one, but a symbol the model handed to a tool that then
        succeeded has at least been exercised against a real system, whereas a
        symbol that surfaces for the first time in the final prose has been
        exercised against nothing. Failed calls are deliberately excluded, so a
        blocked or erroring call never launders an invented ticker.

        Bare symbol arguments are tracked separately as roots. Many tools take a
        bare ticker by contract, so a run that legitimately fetched ``AAPL``
        never writes ``AAPL.US`` into any argument or result. Without the root,
        the canonical spelling the rest of this module demands — see
        ``canonical_symbol_not_surfaced`` — would be the one spelling this gate
        rejects.

        Args:
            arguments: Exact normalized tool arguments.
            result: Full raw result, before model-context truncation.
        """
        if len(self._session_symbols) >= _MAX_TRACKED_SYMBOLS:
            return
        try:
            rendered_arguments = json.dumps(arguments, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            rendered_arguments = ""
        found = _scan_symbols(rendered_arguments) | _scan_symbols(result)
        room = _MAX_TRACKED_SYMBOLS - len(self._session_symbols)
        self._session_symbols.update(sorted(found)[:room])
        self._session_symbol_roots.update(
            symbol
            for symbol in self._extract_symbol_arguments(arguments)
            if "." not in symbol
        )

    def _record_tool_failure(self, tool_name: str, call_id: str, result: str) -> None:
        """Store structured unavailable evidence for failed business envelopes."""
        payload = _json_object(result) or {}
        self._tool_failures.append(
            {
                "call_id": call_id,
                "tool": tool_name,
                "status": "unavailable",
                "error_code": payload.get("error_code"),
                "message": str(payload.get("error") or payload.get("message") or "tool failed")[:500],
                "recorded_at": _utc_now(),
            }
        )

    def _ingest_market_data(
        self,
        arguments: Mapping[str, Any],
        payload: dict[str, Any] | None,
        call_id: str,
    ) -> None:
        """Convert full OHLCV payloads into source-linked evidence rows."""
        if payload is None:
            self._record_tool_failure("get_market_data", call_id, "malformed JSON result")
            return
        requested_source = str(arguments.get("source") or "auto")
        provenance = payload.get("_provenance")
        provenance = provenance if isinstance(provenance, dict) else {}
        for raw_symbol, raw_rows in payload.items():
            if str(raw_symbol).startswith("_"):
                continue
            symbol = _normalize_symbol(raw_symbol)
            rows = raw_rows.get("data") if isinstance(raw_rows, dict) else raw_rows
            if not isinstance(rows, list):
                continue
            symbol_provenance = provenance.get(raw_symbol)
            actual_source = (
                str(symbol_provenance.get("source"))
                if isinstance(symbol_provenance, dict) and symbol_provenance.get("source")
                else requested_source
            )
            currency_conversion = (
                str(symbol_provenance.get("currency_conversion"))
                if isinstance(symbol_provenance, dict)
                and symbol_provenance.get("currency_conversion")
                else None
            )
            for row in rows:
                if not isinstance(row, dict):
                    continue
                timestamp = next(
                    (str(row[key]) for key in _TIMESTAMP_FIELDS if row.get(key) is not None),
                    None,
                )
                for field_name, value in row.items():
                    normalized_field = str(field_name).casefold()
                    if normalized_field in _TIMESTAMP_FIELDS or not _is_number(value):
                        continue
                    self._evidence.append(
                        EvidenceRecord(
                            call_id=call_id,
                            tool="get_market_data",
                            symbol=symbol,
                            source=actual_source,
                            timestamp=timestamp,
                            field=normalized_field,
                            value=value,
                            status="observed",
                            currency=_infer_currency(symbol),
                            venue=_infer_venue(symbol),
                            currency_conversion=currency_conversion,
                        )
                    )
        unresolved = payload.get("_unresolved")
        if isinstance(unresolved, list):
            for raw_symbol in unresolved:
                symbol = _normalize_symbol(raw_symbol)
                self._evidence.append(
                    EvidenceRecord(
                        call_id=call_id,
                        tool="get_market_data",
                        symbol=symbol,
                        source=requested_source,
                        timestamp=None,
                        field="availability",
                        value=None,
                        status="unavailable",
                        currency=_infer_currency(symbol),
                        venue=_infer_venue(symbol),
                    )
                )

    def _ingest_generic_numeric(
        self,
        tool_name: str,
        arguments: Mapping[str, Any],
        payload: dict[str, Any],
        call_id: str,
    ) -> None:
        """Flatten bounded numeric leaves from other market-sensitive tools."""
        symbols = self._extract_symbol_arguments(arguments)
        symbol = symbols[0] if len(symbols) == 1 else None
        if symbol:
            symbol = (
                self._match_authorized_symbol(symbol, self.authorized_symbols) or symbol
            )
        source = str(payload.get("source") or tool_name)
        remaining = _MAX_GENERIC_EVIDENCE

        def visit(value: Any, path: str, current_symbol: str | None) -> None:
            nonlocal remaining
            if remaining <= 0:
                return
            if _is_number(value):
                self._evidence.append(
                    EvidenceRecord(
                        call_id=call_id,
                        tool=tool_name,
                        symbol=current_symbol,
                        source=source,
                        timestamp=None,
                        field=path or "value",
                        value=value,
                        status="observed",
                        currency=_infer_currency(current_symbol or ""),
                        venue=_infer_venue(current_symbol or ""),
                    )
                )
                remaining -= 1
                # A bare ticker a tool RETURNED is exercised evidence, exactly
                # like one it was handed. Roots were harvested from arguments
                # only, so `vish_scan` -- called as {"universe": "sp500"} and
                # returning 503 bare tickers -- registered none, and the
                # canonical `COIN.US` the rest of this module demands was
                # rejected as a symbol no tool ever surfaced.
                if current_symbol and "." not in current_symbol:
                    self._session_symbol_roots.add(current_symbol)
                return
            if isinstance(value, dict):
                # A multi-symbol tool returns one object per instrument, each
                # naming its own ticker. Attributing its numbers to that ticker
                # is the difference between evidence and noise: the outer
                # argument list holds several symbols, so the call-level symbol
                # is None, and every per-ticker figure used to land attached to
                # nothing. vish_signal's real trailing stops were then rejected
                # as unsupported and the whole answer collapsed to the safe
                # fallback -- the gate blocking true numbers, which teaches the
                # model to stop reporting them.
                nested = _symbol_field(value)
                inner_symbol = nested or current_symbol
                for key, item in value.items():
                    # get_market_data returns {"AAPL.US": [...], "MSFT.US":
                    # [...]} -- the instrument is the KEY, and the rows under
                    # it carry no self-describing ticker at all. Without this,
                    # a multi-symbol fetch filed every price under no symbol.
                    key_symbol = _symbol_like_key(key) or inner_symbol
                    visit(item, f"{path}.{key}" if path else str(key), key_symbol)
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    visit(item, f"{path}[{index}]", current_symbol)

        visit(payload, "", symbol)

    def _ingest_run_dir_ohlc_csvs(self) -> None:
        """Register OHLC rows from CSVs the run wrote via the bash workaround.

        The bash+yfinance escape hatch writes per-symbol OHLC CSVs into the run
        directory (e.g. ``data/raw/BYN_V.csv``) instead of returning them through
        ``get_market_data``. Those prices were genuinely observed tool output,
        but they never entered the ledger, so the final-answer gate rejected
        every one of them as ``numeric_claim_unavailable``. Scan the run dir for
        such CSVs and register their open/high/low/close/price rows as observed
        evidence, keyed to the symbol derived from the filename.

        Only files whose filename maps to a symbol already tracked in this run
        are accepted, so a stray CSV cannot mint new identity. Rows are bounded
        by ``_MAX_GENERIC_EVIDENCE`` and each file is ingested at most once.
        """
        if not self.run_dir.is_dir():
            return
        entitled = self._session_symbols | self.authorized_symbols
        if not entitled:
            return
        room = _MAX_GENERIC_EVIDENCE
        for path in sorted(self.run_dir.rglob("*.csv")):
            if room <= 0:
                return
            try:
                identity_key = f"{path.resolve()}:{path.stat().st_mtime_ns}"
            except (OSError, ValueError):
                continue
            if identity_key in self._ingested_csvs:
                continue
            self._ingested_csvs.add(identity_key)
            symbol = _symbol_from_csv_filename(path.stem)
            if not symbol or symbol not in entitled:
                continue
            try:
                with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
                    rows = list(csv.DictReader(handle))
            except (OSError, UnicodeDecodeError, csv.Error):
                continue
            for row in rows:
                if room <= 0:
                    return
                if not isinstance(row, dict):
                    continue
                timestamp = next(
                    (
                        str(row[key]).strip()
                        for key in row
                        if str(key).strip().casefold() in _CSV_DATE_COLUMNS
                        and row[key] not in (None, "")
                    ),
                    None,
                )
                for key, value in row.items():
                    field_name = _CSV_PRICE_COLUMNS.get(
                        str(key).strip().casefold().replace(" ", "_")
                    )
                    if field_name is None:
                        continue
                    numeric = _coerce_csv_number(value)
                    if numeric is None:
                        continue
                    self._evidence.append(
                        EvidenceRecord(
                            call_id=f"csv:{path.name}",
                            tool="bash",
                            symbol=symbol,
                            source="yfinance",
                            timestamp=timestamp,
                            field=field_name,
                            value=numeric,
                            status="observed",
                            currency=_infer_currency(symbol),
                            venue=_infer_venue(symbol),
                        )
                    )
                    room -= 1

    def _validate_identity(self, content: str) -> list[dict[str, Any]]:
        """Validate aggregate state and listed/private contradictions."""
        issues: list[dict[str, Any]] = []
        status = self.identity_status
        # Two conditions, both load-bearing.
        #
        # ``self._identities`` — a run that never named an instrument has no
        # identity to get wrong. The trigger phrase is matched against the user
        # message, so "什么是市盈率估值法？" set identity_required and then failed
        # every draft it could ever produce, including the honest answer. This
        # relaxation invents no licence to guess: a figure still has to survive
        # ``_validate_price_claims``, and a figure attached to a symbol no tool
        # handled still has to survive ``_validate_unsourced_symbols``.
        #
        # ``ambiguous`` is deliberately absent. A shortlist is an answer, which
        # is why ``_RESOLUTION_INCOMPLETE_STATUSES`` already lets workflow
        # selection proceed on it (#955) — but the final answer stayed blocked,
        # so a screening run loaded its skill and was then refused a conclusion.
        # Consumers remain blocked on ambiguous in ``authorize_tool_call``, so
        # such a run still cannot fetch a quote to misattribute.
        if (
            self._identity_required
            and self._identities
            and status in {"unresolved", "conflicting", "invalidated"}
        ):
            issues.append(
                {
                    "code": "identity_not_locked",
                    "status": status,
                    "message": f"Instrument identity is {status}; a final market conclusion requires locked identity.",
                }
            )
        listed = [
            record
            for record in self._identities.values()
            if record.status == "locked"
            and record.instrument_type in {"listed_security", "fund"}
        ]
        if listed and _PRIVATE_ASSERTION_RE.search(content):
            symbols = sorted(record.symbol for record in listed if record.symbol)
            issues.append(
                {
                    "code": "listed_identity_relabelled_private",
                    "symbols": symbols,
                    "message": (
                        f"Locked listed identity {', '.join(symbols)} was relabelled as private/unlisted "
                        "without a conflicting resolver result."
                    ),
                }
            )
        return issues

    def _validate_unsourced_symbols(self, content: str) -> list[dict[str, Any]]:
        """Reject figures attached to an instrument no tool in this run handled.

        This is the mechanically decidable half of "what the tools did not
        return, you do not supply" (#886/#887). Naming a symbol is left alone —
        prose may legitimately mention an index or a peer — but the moment a
        clause pairs an unhandled canonical symbol with a figure, the figure has
        no possible origin other than model memory.

        Args:
            content: Candidate assistant answer.

        Returns:
            One issue per distinct unsourced symbol carrying figures.
        """
        issues: list[dict[str, Any]] = []
        reported: set[str] = set()
        for line in content.splitlines():
            for segment in _split_clauses(line):
                unknown = sorted(
                    symbol
                    for symbol in _scan_symbols(segment) - self._session_symbols - reported
                    if symbol.rsplit(".", 1)[0] not in self._session_symbol_roots
                )
                # A broader figure test than the price extractor's on purpose.
                # This check is not "is that a plausible quote?" but "did the
                # answer attach a NUMBER to a company no tool in this run
                # handled?" -- and an aggregate is such a number. Masking
                # magnitude-suffixed amounts out of the price path (they have
                # nothing to compare against in a ledger of quotes) silently
                # took "MSFT.US reported revenue of 400.0 billion USD" with it.
                if not unknown or not (
                    self._numbers_without_dates_or_percent(segment)
                    or _MAGNITUDE_AMOUNT_RE.search(segment)
                ):
                    continue
                for symbol in unknown:
                    reported.add(symbol)
                    issues.append(
                        {
                            "code": "unsourced_symbol_figures",
                            "symbol": symbol,
                            "claim": segment.strip()[:200],
                            "message": (
                                f"No tool call in this session passed in or returned {symbol}, "
                                "yet the answer attaches figures to it. Retrieve it, or report "
                                "it as not retrieved."
                            ),
                        }
                    )
        return issues

    def _validate_price_claims(self, content: str) -> list[dict[str, Any]]:
        """Check Markdown OHLC tables and price prose against observed records.

        Comparison runs against every observed quote in the run, whichever tool
        produced it. The provenance demands below stay keyed on ``get_market_data``
        evidence, whose ``source``/``currency``/venue fields are authoritative;
        a generic tool's fallback source is its own name, and requiring the
        answer to spell that out would reject correct prose.
        """
        issues, table_lines = self._validate_price_tables(content)
        # Tables the OHLC check did not recognise still hold prices. Without
        # this pass a report written entirely in tables was never checked.
        money_issues, money_lines = self._validate_money_tables(content, table_lines)
        issues.extend(money_issues)
        # Chart fence lines are skipped by the per-claim loop below, but must
        # NOT join `table_lines`: that set also FEEDS `has_price_claim`, so
        # folding them in made a chart count as a price claim and demanded the
        # canonical symbol and source in the prose — the opposite of the
        # intent. Two sets, because they answer two different questions:
        # "does this answer make price claims?" and "which lines do I skip?".
        chart_lines = _chart_fence_lines(content)
        # money_lines joins the skip set because those rows were just checked
        # by _validate_money_tables; checking them again only duplicates issues.
        skip_lines = set(table_lines) | chart_lines | set(money_lines)
        records = self._comparable_price_records()
        # A report names its subject once and then writes prose about it. Both
        # narrower scopes are tried first; this is the last resort, and it only
        # resolves when the whole answer names exactly one evidence symbol.
        document_symbol = self._symbol_for_claim(content, records)
        has_price_claim = bool(money_issues) or any(
            self._numbers_without_dates_or_percent(line)
            for index, line in enumerate(content.splitlines())
            if index in table_lines
        ) or any(
            _MONEY_CELL_RE.search(line)
            for index, line in enumerate(content.splitlines())
            if index in money_lines
        )
        for index, line in enumerate(content.splitlines()):
            # Skip a line because it IS a table row already checked above, not
            # because it happens to contain a pipe. `"|" in line` was the old
            # test, and models use " | " as an inline separator constantly:
            # "Closing price 174.97 | Stop 181.85" went unchecked while the
            # same sentence with an em-dash was caught.
            if index in skip_lines:
                continue
            line_symbol = self._symbol_for_claim(line, records)
            for segment in _split_clauses(line):
                # Keyword-driven, deliberately. Accepting ANY currency marker
                # here looked like the stricter choice and was the wrong one:
                # it made a derived target ($240), a stated risk amount
                # ($5,000) and a portfolio total ($128,400) all "unsupported",
                # so one sizing line collapsed an entire sector-by-sector scan
                # into the safe fallback. Those are AMOUNTS, not claims about
                # an observed quote, and the gate has nothing to check them
                # against. The keyword list below is what widened instead.
                if not _PRICE_CONTEXT_RE.search(segment):
                    continue
                values = self._numbers_without_dates_or_percent(segment)
                if not values:
                    continue
                has_price_claim = True
                symbol = (
                    self._symbol_for_claim(segment, records)
                    or line_symbol
                    or document_symbol
                )
                if self._is_explicit_derivation(segment, records, symbol):
                    continue
                for value in values:
                    issue = self._compare_price_claim(
                        value=value,
                        records=records,
                        field_name=None,
                        date_value=None,
                        symbol=symbol,
                        claim=segment.strip(),
                    )
                    if issue:
                        issues.append(issue)
        market_records = self._price_records()
        if has_price_claim and market_records:
            issues.extend(self._validate_price_provenance(content, market_records))
        return self._dedupe_issues(issues)

    @staticmethod
    def _symbol_for_claim(
        content: str,
        records: Sequence[EvidenceRecord],
    ) -> str | None:
        """Return one canonical evidence symbol explicitly named in a claim."""
        known = {record.symbol for record in records if record.symbol}
        matches = {
            _normalize_symbol(match.group(0))
            for match in _CANONICAL_SYMBOL_RE.finditer(content)
            if _normalize_symbol(match.group(0)) in known
        }
        return next(iter(matches)) if len(matches) == 1 else None

    def _validate_price_provenance(
        self,
        content: str,
        records: Sequence[EvidenceRecord],
    ) -> list[dict[str, Any]]:
        """Require canonical symbol, actual source, and quote currency in output."""
        issues: list[dict[str, Any]] = []
        folded = content.casefold()
        symbols = sorted({record.symbol for record in records if record.symbol})
        # ``_scan_symbols`` canonicalizes, so an answer that writes Shanghai as
        # ``600519.SS`` still surfaces the ``600519.SH`` identity it names.
        written = _scan_symbols(content)
        mentioned = [
            symbol
            for symbol in symbols
            if symbol in written or symbol.casefold() in folded
        ]
        if not mentioned:
            issues.append(
                {
                    "code": "canonical_symbol_not_surfaced",
                    "symbols": symbols,
                    "message": (
                        "Name the locked canonical symbol with its venue suffix once "
                        "in the answer; a heading is enough."
                    ),
                }
            )
        target_symbols = set(mentioned or (symbols if len(symbols) == 1 else []))
        target_records = [
            record
            for record in records
            if not target_symbols or record.symbol in target_symbols
        ]

        sources = sorted(
            {
                record.source
                for record in target_records
                if record.source and record.source.casefold() not in {"auto", "unknown"}
            }
        )
        missing_sources = [
            source
            for source in sources
            if not any(
                alias in folded
                for alias in _SOURCE_ALIASES.get(
                    source.casefold(), (source.casefold(),)
                )
            )
        ]
        if missing_sources:
            issues.append(
                {
                    "code": "data_source_not_surfaced",
                    "sources": missing_sources,
                    "message": (
                        "Name the data source once anywhere in the answer -- a section "
                        "note is enough, not a tag after every figure: "
                        + ", ".join(missing_sources)
                        + "."
                    ),
                }
            )

        currencies = sorted(
            {record.currency for record in target_records if record.currency}
        )
        missing_currencies = [
            currency
            for currency in currencies
            if not self._currency_is_surfaced(currency, content)
        ]
        if missing_currencies:
            issues.append(
                {
                    "code": "currency_not_surfaced",
                    "currencies": missing_currencies,
                    "message": (
                        "State the quote currency once anywhere in the answer, e.g. a "
                        "\"prices in USD\" note rather than a suffix on every number: "
                        + ", ".join(missing_currencies)
                        + "."
                    ),
                }
            )
        return issues

    @staticmethod
    def _currency_is_surfaced(currency: str, content: str) -> bool:
        """Return whether a quote currency or an unambiguous alias is visible."""
        folded = content.casefold()
        code = currency.upper()
        tokens = _CURRENCY_ALIASES.get(code, (currency.casefold(),))
        if any(token.casefold() in folded for token in tokens):
            return True
        return code == "CNY" and bool(_BARE_YUAN_RE.search(content))

    def _validate_price_tables(
        self,
        content: str,
    ) -> tuple[list[dict[str, Any]], set[int]]:
        """Validate field/date-specific claims in Markdown OHLC tables."""
        lines = content.splitlines()
        issues: list[dict[str, Any]] = []
        consumed: set[int] = set()
        index = 0
        records = self._comparable_price_records()
        while index + 1 < len(lines):
            header = self._table_cells(lines[index])
            separator = self._table_cells(lines[index + 1])
            if not header or not separator or len(header) != len(separator):
                index += 1
                continue
            if not all(_TABLE_SEPARATOR_RE.match(cell.replace(" ", "")) for cell in separator):
                index += 1
                continue
            field_columns = {
                position: _TABLE_FIELD_ALIASES[cell.strip().casefold()]
                for position, cell in enumerate(header)
                if cell.strip().casefold() in _TABLE_FIELD_ALIASES
            }
            if not field_columns:
                index += 1
                continue
            date_column = next(
                (position for position, cell in enumerate(header) if cell.strip().casefold() in _DATE_HEADERS),
                None,
            )
            symbol_column = next(
                (position for position, cell in enumerate(header) if cell.strip().casefold() in _SYMBOL_HEADERS),
                None,
            )
            consumed.update({index, index + 1})
            row_index = index + 2
            while row_index < len(lines):
                row = self._table_cells(lines[row_index])
                if not row or len(row) != len(header):
                    break
                consumed.add(row_index)
                date_value = row[date_column].strip() if date_column is not None else None
                symbol = _normalize_symbol(row[symbol_column]) if symbol_column is not None else None
                for position, field_name in field_columns.items():
                    values = self._numbers_without_dates_or_percent(row[position])
                    if len(values) != 1:
                        continue
                    issue = self._compare_price_claim(
                        value=values[0],
                        records=records,
                        field_name=field_name,
                        date_value=date_value,
                        symbol=symbol,
                        claim=row[position].strip(),
                    )
                    if issue:
                        issues.append(issue)
                row_index += 1
            index = max(row_index, index + 1)
        return issues, consumed

    def _validate_money_tables(
        self,
        content: str,
        already_consumed: set[int],
    ) -> tuple[list[dict[str, Any]], set[int]]:
        """Check money-shaped cells in tables that are NOT OHLC tables.

        This is the hole a live signal report went through. _validate_price_tables
        only inspects tables whose headers it recognises as OHLC
        (open/high/low/close); a table headed "Ticker | Price (USD) | ATR Stop
        Level" matches none of those, so it was skipped entirely -- and the
        prose loop skips every line containing "|". A report written wholly in
        tables was therefore never price-checked at all, and one shipped
        quoting NVDA at $174.97 with a $181.85 stop on a day every data source
        put the close at $216.79. Nothing contradicted it because nothing
        looked.

        The test here is positive, not a denylist: a cell must carry a currency
        marker, or sit under a price-named header, to be checked. Bar counts,
        RSI readings, horizons in days and dates all fall out for free rather
        than needing a mask each, which is how the prose path accumulated four
        rounds of false positives.

        A value with no matching evidence is an issue, not just a value that
        contradicts evidence. On a real-money surface an unsupported price and
        a wrong price are the same failure.
        """
        lines = content.splitlines()
        issues: list[dict[str, Any]] = []
        consumed: set[int] = set()
        records = self._comparable_price_records()
        if not records:
            # Nothing was observed, so there is nothing to compare against.
            # The provenance check on the prose path owns that case; flagging
            # every cell here would fire on answers that never claimed a price.
            return issues, consumed

        document_symbol = self._symbol_for_claim(content, records)
        index = 0
        while index + 1 < len(lines):
            if index in already_consumed:
                index += 1
                continue
            header = self._table_cells(lines[index])
            separator = self._table_cells(lines[index + 1])
            if not header or not separator or len(header) != len(separator):
                index += 1
                continue
            if not all(_TABLE_SEPARATOR_RE.match(cell.replace(" ", "")) for cell in separator):
                index += 1
                continue

            price_columns = {
                position
                for position, cell in enumerate(header)
                if any(token in cell.strip().casefold() for token in _PRICE_HEADER_TOKENS)
            }
            symbol_column = next(
                (
                    position
                    for position, cell in enumerate(header)
                    if cell.strip().casefold() in _SYMBOL_HEADERS
                ),
                None,
            )

            consumed.update({index, index + 1})
            row_index = index + 2
            while row_index < len(lines):
                row = self._table_cells(lines[row_index])
                if not row or len(row) != len(header):
                    break
                consumed.add(row_index)

                # Prefer this row's own ticker; a per-row symbol is what makes
                # a multi-name scan checkable at all.
                symbol = None
                if symbol_column is not None:
                    symbol = _normalize_symbol(row[symbol_column]) or None
                if not symbol:
                    symbol = self._symbol_for_claim(" ".join(row), records) or document_symbol

                for position, cell in enumerate(row):
                    is_money = bool(_MONEY_CELL_RE.search(cell))
                    if not is_money and position not in price_columns:
                        continue
                    if "%" in cell:
                        continue  # a distance or a change, not a level
                    values = self._numbers_without_dates_or_percent(cell)
                    if len(values) != 1:
                        # Zero values is prose; several is a range or a pair,
                        # which the single-value comparison cannot speak to.
                        continue
                    issue = self._compare_price_claim(
                        value=values[0],
                        records=records,
                        field_name=None,
                        date_value=None,
                        symbol=symbol,
                        claim=f"{header[position].strip()}: {cell.strip()}",
                    )
                    if issue:
                        issues.append(issue)
                row_index += 1
            index = max(row_index, index + 1)
        return issues, consumed

    @staticmethod
    def _table_cells(line: str) -> list[str]:
        """Split one Markdown table row, or return an empty list."""
        if "|" not in line:
            return []
        stripped = line.strip()
        if stripped.startswith("|"):
            stripped = stripped[1:]
        if stripped.endswith("|"):
            stripped = stripped[:-1]
        return [cell.strip() for cell in stripped.split("|")]

    def _is_user_supplied_number(self, value: float) -> bool:
        """Whether this figure appears in the user's own message.

        Matched on the rendered digits rather than by parsing, so 250,
        250.00 and $250 all resolve to the same statement.
        """
        message = getattr(self, "user_message", "") or ""
        if not message:
            return False
        candidates = {f"{value:g}", f"{value:.2f}", f"{value:,.2f}", f"{value:,.0f}"}
        stripped = _THOUSANDS_SEPARATOR_RE.sub("", message)
        return any(token in message or token in stripped for token in candidates)

    def _compare_price_claim(
        self,
        *,
        value: float,
        records: list[EvidenceRecord],
        field_name: str | None,
        date_value: str | None,
        symbol: str | None,
        claim: str,
    ) -> dict[str, Any] | None:
        """Compare one unlabelled observed claim to the closest evidence value."""
        candidates = records
        if symbol:
            candidates = [
                record for record in candidates if _same_instrument(record.symbol, symbol)
            ]
        symbols = sorted({record.symbol for record in candidates if record.symbol})
        if not symbol and len(symbols) == 1:
            symbol = symbols[0]
        # An unattributed claim used to be rejected outright once the run held
        # evidence for more than one symbol. That is every comparison report:
        # "Apple's closing price was 313.33 USD. Microsoft closed higher." names
        # its subject by company name, and the clause was refused although the
        # value was exactly the observed close sitting in evidence. Such a claim
        # is now checked against the union of the observed quotes instead, so a
        # number the run never observed is still caught below — it simply has to
        # match nothing at all rather than nothing under one chosen symbol.
        if field_name in _LEVEL_FIELDS:
            candidates = [record for record in candidates if record.field in _LEVEL_FIELDS]
        elif field_name:
            candidates = [record for record in candidates if record.field == field_name]
        if date_value:
            candidates = [
                record
                for record in candidates
                if record.timestamp
                and _timestamp_matches_claim_date(record.timestamp, date_value)
            ]
        if self._is_user_supplied_number(value):
            # The user's own figure, echoed back. "I hold NVDA at $250" was
            # rejected as a price claim conflicting with observed evidence --
            # of course it conflicts, it is a cost basis, not a quote. The gate
            # exists to stop the model inventing market data, not to stop it
            # repeating what it was told, and blocking this makes every
            # position question unanswerable.
            return None
        observed_under = (
            self._observed_fields(value, symbol)
            if field_name is None and date_value is None and symbol is not None
            else set()
        )
        asserts_quote = bool(_QUOTE_CLAIM_RE.search(_outside_parens(claim))) and not (
            _TARGET_LABEL_RE.search(claim)
        )
        if observed_under and (
            not asserts_quote
            # A clause that DOES assert a quote is only satisfied by a value the
            # tools returned as a price. This is what stops a P/E of 31.4
            # sitting in evidence from licensing "现价 31.4 USD", without
            # needing a rule about what a P/E looks like.
            or any(
                _price_field_for_path(field) or _PRICE_SCALED_INDICATOR_RE.search(field)
                for field in observed_under
            )
        ):
            # The quote test reads only what sits OUTSIDE parentheses. It
            # used to read the whole clause, and that rejected the analyst
            # target on EVERY stock answer: the natural sentence puts the
            # comparison in a parenthetical -- "Mean Price Target: $76.69 USD
            # (+5.17% upside relative to $72.92 close)" -- so the word "close"
            # inside the bracket made the TARGET a quote claim and it was
            # measured against the quote range. Same for "$304.12 (+41.64%
            # upside vs. $214.72 close)".
            #
            # The assertion is what precedes the bracket. A real quote claim
            # still says so outside it -- "NVDA.US closed at 366.19", "current
            # price is 34 USD" -- and stays on the strict comparison, so a P/E
            # sitting in evidence still cannot licence a price.
            # A number some tool returned FOR THIS SYMBOL this run, in a clause
            # that does not assert a quote. Asked "why did walmart go down?",
            # the answer was rejected three times and collapsed to the fallback
            # because analyst counts (34, 1), option strikes ($120, $130),
            # open interest (37,964 contracts), a revenue line
            # ($36,499,920,315) and an analyst target ($137.95) were each
            # compared against WMT's observed 0.01-118.97 quote band. Every one
            # of those figures came back from a tool in that same run.
            # Run 20260821_181307_65_15c285.
            #
            # This is exact identity, not the 0.005 band below, and a clause
            # that does assert a quote is excluded above -- so an invented
            # price is still caught, which is the thing worth catching.
            return None
        if symbol is None and date_value is None and field_name is None:
            # An UNLABELLED number: no instrument, no date, no price column.
            # Every check below asks "is this a plausible price for X on day
            # D?", which a figure that is not a price cannot answer.
            # `vish_scan` returns `fresh_flip_count: 48`; written up as "48
            # fresh flips" the bare 48 was compared to the 21.75-3065.57 range
            # and called a conflict. Three such rejections collapse the answer
            # to the fallback, which is how a correct run shipped no tables.
            #
            # Deliberately narrow, because widening it costs real protection:
            # scoped to a labelled claim it would let a P/E of 31.4 license
            # "AAPL.US 现价 31.4 USD", and let a close observed on another day
            # vouch for today's. Both stay rejected -- they carry a symbol or a
            # date. And this is not a range: the value must be one some tool
            # actually returned this run.
            if self._was_observed(value, None):
                return None
        if not candidates:
            return {
                "code": "numeric_claim_unavailable",
                "claim": claim,
                "value": value,
                "symbol": symbol,
                "field": field_name,
                "date": date_value,
                "message": f"Price claim {value:g} has no matching observed tool evidence.",
            }
        observed = [float(record.value) for record in candidates if record.value is not None]
        if any(abs(value - item) <= max(abs(item) * 0.005, 1e-9) for item in observed):
            return None
        return {
            "code": "numeric_claim_conflict",
            "claim": claim,
            "value": value,
            "symbol": symbol,
            "field": field_name,
            "date": date_value,
            "observed_min": min(observed),
            "observed_max": max(observed),
            "source_tool_call_ids": sorted({record.call_id for record in candidates}),
            "message": (
                f"Price claim {value:g} conflicts with observed {field_name or 'OHLC'} "
                f"evidence {min(observed):g}–{max(observed):g}."
            ),
        }

    def _observed_fields(self, value: float, symbol: str | None) -> set[str]:
        """Field names under which some tool returned exactly this number.

        The primary test, and the reason the mask list can stop growing: asking
        "did a tool return this?" is a FACT, where asking "does this look like
        a price?" is a guess that needed a new rule for every figure type an
        answer might carry -- market caps, multiples, index names, changes,
        analyst counts, ownership percentages. Anything a tool produced answers
        for itself.

        Compared at the precision a report prints, so 361.4293 written as
        361.43 still resolves to the value the tool produced.
        """
        fields: set[str] = set()
        for record in self._evidence:
            if record.status != "observed" or record.value is None:
                continue
            if symbol and not _same_instrument(record.symbol, symbol):
                continue
            try:
                observed = float(record.value)
            except (TypeError, ValueError):
                continue
            if observed == value or round(observed, 2) == round(value, 2):
                fields.add(str(record.field or ""))
        return fields

    def _was_observed(self, value: float, symbol: str | None) -> bool:
        """Whether some tool returned exactly this number this run.

        Scoped to ``symbol`` when the claim names one -- otherwise TSLA's stop
        quoted under NVDA would pass on the strength of being observed
        SOMEWHERE, and cross-attribution is the error this ledger exists to
        catch. An unattributed claim is checked against the whole run, which is
        the case that matters here: a scan-wide count belongs to no ticker.

        Compared at the precision a report prints, so 361.4293 rendered as
        361.43 still resolves to the value the tool produced.
        """
        for record in self._evidence:
            if record.status != "observed" or record.value is None:
                continue
            if symbol and not _same_instrument(record.symbol, symbol):
                continue
            try:
                observed = float(record.value)
            except (TypeError, ValueError):
                continue
            if observed == value or round(observed, 2) == round(value, 2):
                return True
        return False

    def _price_records(self) -> list[EvidenceRecord]:
        """Return observed OHLC/price evidence only."""
        return [
            record
            for record in self._evidence
            if record.status == "observed"
            and record.field in _PRICE_FIELDS
            and record.value is not None
        ]

    def _comparable_price_records(self) -> list[EvidenceRecord]:
        """Return every observed quote a numeric claim may be checked against.

        ``_price_records`` only sees fields already named ``open``/``close``/…,
        which in practice means ``get_market_data``. Quotes returned by the
        other market-sensitive tools are re-keyed onto the same canonical field
        so the contradiction check compares like with like instead of reporting
        the claim as unevidenced.

        Returns:
            Observed price evidence with canonical ``field`` values.
        """
        records = self._price_records()
        already_counted = {id(record) for record in records}
        for record in self._evidence:
            if id(record) in already_counted:
                continue
            if record.status != "observed" or record.value is None:
                continue
            field_name = _price_field_for_path(record.field)
            if field_name is None:
                continue
            records.append(replace(record, field=field_name))
        return records

    @staticmethod
    def _numbers_without_dates_or_percent(text: str) -> list[float]:
        """Extract the numbers in a claim that could plausibly be prices.

        Digits that belong to a canonical symbol, a calendar date, an aggregate
        amount, a labelled score, a named indicator reading, a unit-bearing
        quantity, or a percentage are masked first. Left unmasked they are
        compared against observed OHLC ranges and reject a correct draft:
        ``000543.SZ`` alone contributes 543, and a well-formed verdict line
        contributes its confidence score and every moving-average window it
        names (#1001).

        Args:
            text: One claim segment or table cell.

        Returns:
            Candidate price values, in order of appearance.
        """
        masked = _MD_LIST_ITEM_RE.sub(" ", text)
        masked = _RATE_FORMULA_IDENTITY_RE.sub(" ", masked)
        masked = _CANONICAL_SYMBOL_RE.sub(" ", masked)
        masked = _LOCALIZED_DATE_RE.sub(" ", masked)
        masked = _DATE_RE.sub(" ", masked)
        masked = _SHORT_DATE_RE.sub(" ", masked)
        # After the date masks: a bare year left in prose still reads as a
        # price, but running this earlier would strip the year out of an ISO
        # date and leave "-08-20" to parse as -8 and 20.
        masked = _BARE_YEAR_RE.sub(" ", masked)
        masked = _PERCENT_RANGE_RE.sub(" ", masked)
        masked = _AGGREGATE_AMOUNT_RE.sub(" ", masked)
        masked = _MAGNITUDE_AMOUNT_RE.sub(" ", masked)
        masked = _INDEX_NAME_RE.sub(" ", masked)
        masked = _LARGE_AGGREGATE_RE.sub(" ", masked)
        masked = _OPINION_COUNT_RE.sub(" ", masked)
        masked = _SIGNED_CHANGE_RE.sub(" ", masked)
        masked = _MULTIPLE_RE.sub(" ", masked)
        masked = _LABELLED_SCORE_RE.sub(" ", masked)
        masked = _INDICATOR_VALUE_RE.sub(" ", masked)
        masked = _PROSPECTIVE_LEVEL_RE.sub(" ", masked)
        masked = _REFERENCE_LEVEL_RE.sub(" ", masked)
        masked = _SINCE_REFERENCE_RE.sub(" ", masked)
        masked = _LINE_REFERENCE_RE.sub(" ", masked)
        masked = _NUMBERED_HEADING_RE.sub(" ", masked)
        masked = _RATIO_RE.sub(" ", masked)
        masked = _FX_RATE_RE.sub(" ", masked)
        # These run LAST among the maskers, after the phrase-level ones.
        # _REFERENCE_LEVEL_RE matches "52-week low of $190.12" as a unit;
        # masking "52-week" before it runs would break the phrase and leak
        # 190.12 through as an observed price claim.
        masked = _MONTH_DAY_RE.sub(" ", masked)
        masked = _LATEX_PERCENT_RE.sub(" ", masked)
        masked = _LATEX_SUBSCRIPT_NUM_RE.sub(" ", masked)
        masked = _INDICATOR_PERIOD_RE.sub(" ", masked)
        masked = _WINDOW_LENGTH_RE.sub(" ", masked)
        masked = _SAMPLE_SIZE_RE.sub(" ", masked)
        without_dates = _QUANTITY_WITH_UNIT_RE.sub(" ", masked)
        values: list[float] = []
        for match in _NUMBER_RE.finditer(without_dates):
            tail = without_dates[match.end() :].lstrip()
            if tail.startswith(("%", "％")):
                continue
            try:
                values.append(float(match.group(0).replace(",", "")))
            except ValueError:
                continue
        return values

    def _is_explicit_derivation(
        self,
        text: str,
        records: Sequence[EvidenceRecord],
        symbol: str | None,
    ) -> bool:
        """Allow only an arithmetically valid formula anchored to observed input."""
        if not _DERIVATION_RE.search(text):
            return False
        candidates = list(records)
        if symbol:
            candidates = [record for record in candidates if record.symbol == symbol]
        candidate_symbols = {record.symbol for record in candidates if record.symbol}
        if not symbol and len(candidate_symbols) > 1:
            return False
        observed = [
            float(record.value) for record in candidates if record.value is not None
        ]
        if not observed:
            return False

        for equals in re.finditer(r"=", text):
            left = re.search(r"([0-9.,+\-*/×÷()\s]+)$", text[: equals.start()])
            right = re.match(
                r"\s*([-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)",
                text[equals.end() :],
            )
            if not left or not right:
                continue
            evaluated = self._evaluate_formula(left.group(1))
            if evaluated is None:
                continue
            computed, inputs = evaluated
            try:
                claimed = float(right.group(1).replace(",", ""))
            except ValueError:
                continue
            if not any(
                abs(item - value) <= max(abs(value) * 0.005, 1e-9)
                for item in inputs
                for value in observed
            ):
                continue
            if abs(computed - claimed) <= max(abs(computed) * 0.005, 1e-9):
                return True
        return False

    @staticmethod
    def _evaluate_formula(expression: str) -> tuple[float, list[float]] | None:
        """Evaluate a numeric ``+ - * /`` expression without executing code."""
        normalized = expression.replace("×", "*").replace("÷", "/").replace(",", "").strip()
        try:
            tree = ast.parse(normalized, mode="eval")
        except (SyntaxError, ValueError):
            return None
        inputs: list[float] = []

        def visit(node: ast.AST) -> float:
            if isinstance(node, ast.Expression):
                return visit(node.body)
            if isinstance(node, ast.Constant) and _is_number(node.value):
                value = float(node.value)
                inputs.append(value)
                return value
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                value = visit(node.operand)
                return value if isinstance(node.op, ast.UAdd) else -value
            if isinstance(node, ast.BinOp) and isinstance(
                node.op,
                (ast.Add, ast.Sub, ast.Mult, ast.Div),
            ):
                left_value = visit(node.left)
                right_value = visit(node.right)
                if isinstance(node.op, ast.Add):
                    return left_value + right_value
                if isinstance(node.op, ast.Sub):
                    return left_value - right_value
                if isinstance(node.op, ast.Mult):
                    return left_value * right_value
                if right_value == 0:
                    raise ValueError("division by zero")
                return left_value / right_value
            raise ValueError("unsupported formula")

        try:
            value = visit(tree)
        except (TypeError, ValueError, ZeroDivisionError, OverflowError):
            return None
        if len(inputs) < 2 or not math.isfinite(value):
            return None
        return value, inputs

    @staticmethod
    def _dedupe_issues(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Remove duplicate validator findings while preserving order."""
        unique: list[dict[str, Any]] = []
        seen: set[str] = set()
        for issue in issues:
            key = json.dumps(issue, sort_keys=True, ensure_ascii=False, default=str)
            if key in seen:
                continue
            seen.add(key)
            unique.append(issue)
        return unique


__all__ = [
    "GROUNDING_ARTIFACT",
    "GroundingLedger",
    "IdentityRecord",
    "ToolAuthorization",
    "ValidationResult",
]

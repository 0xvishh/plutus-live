---
name: Signal Scan
description: Daily technical-signal scan (Vish's strategy on Heikin-Ashi candles) across a stated universe, checked against sector gaps, current holdings, and trading-psychology biases before anything is presented.
markets: [us]
suggested_schedule: "30 9 * * 1-5"
suggested_timezone: America/New_York
data_capabilities:
  - An ATR trailing-stop trend signal (also known as Vish's strategy) computed on Heikin-Ashi-smoothed daily candles for every symbol in the stated universe
  - GICS (or equivalent) sector classification for every candidate symbol and every currently-held symbol
  - Current portfolio positions, cost basis, and unrealized P&L from the connected broker
  - Historical hit rate and calibration data for this setup type, if any has been recorded in a forward-performance journal
  - "A forward-performance journal that this scan both reads from and writes to: settling signals whose 1/5/10/20-day horizons have come due, and recording each new directional call so a future scan can grade it"
  - A check against classic trading-psychology biases (FOMO, revenge trading, overconfidence, loss-aversion hope-and-hold) for each candidate before it is included in the output
variables:
  universe: S&P 500
  holdings: (no holdings provided — sector-gap and averaging-down sections are skipped without them)
---

# Signal scan

Scan **{{universe}}** on daily candles across several independent signal
families and report what fired — checked against sector exposure, current
holdings, and trading psychology before anything is listed.

Vish's strategy (an ATR trailing stop read on **Heikin-Ashi candles**) is the
operator's own hand-verified signal and is always run. Heikin-Ashi is the
analysis surface, not a variant of it: the smoothing is what keeps a single
noisy bar from whipsawing the stop out of a trend that never broke. Raw
candles are for reconciling against a chart, never for the calls. It is **one input, not
the whole scan**: corroborate it against other registered Alpha Zoo factors,
so a name firing on one indicator alone is not presented with the same weight
as one several independent families agree on.

Resolve the current date from the run environment; a signal fired on a stale
date is not a signal for today.

## Inputs

- Universe: {{universe}}
- Current holdings: {{holdings}}

**Cover the universe, or say what you covered.** A scan of five names
presented as an S&P 500 scan is a false claim about its own scope, and it is
the one that matters most: the reader takes "nothing else fired" from a list
that never looked. Evaluate at least three names in every GICS sector
represented in the universe, and state the actual count evaluated per sector
in `Data gaps`. If a budget, a rate limit, or a data failure stopped you
short, name the number you reached and the number you intended — never round
a sample up to the universe in the title.

If holdings are not supplied, skip the sector-gap and averaging-down sections
and say so in one line — do not invent a book.

## Before anything else: settle what has come due

**Before** gathering any scan data, settle the forward-performance journal:
signals recorded on earlier runs whose 1, 5, 10, or 20-day horizons have now
come due are priced at today's market and their realized returns written down.

This is what turns the journal from a list of guesses into a track record —
the hit rates used later in this scan do not exist until due signals are
settled. It is idempotent: running it twice on the same day settles nothing
the second time, so a re-run is always safe. Report what it settled, and any
symbol it could not price, in `Data gaps`.

## Data to gather

1. Daily open, high, low, and close for every symbol in the stated universe,
   long enough to warm up a 10-bar ATR trailing stop (at least 15 sessions),
   through today's close.
2. Vish's strategy on Heikin-Ashi candles for every symbol — long, short,
   or flat, when the current run started, and whether the latest bar is a
   fresh crossover or a continuation of a run already under way.
   - **Scan the universe in ONE call.** There is a whole-universe scan tool
     that scores every constituent deterministically and returns the fresh
     flips with per-sector coverage counts. Call it once and write the report
     from what it returns. Do NOT loop the single-ticker strategy tool across
     the index: measured against the live agent, that reached 53 of ~500
     names in one run and 81 in another before hitting the iteration
     ceiling with no answer at all, for ~2.2M tokens. The scan tool covers 503 of 503 in one
     result. The single-ticker tool is for following up on a handful of
     named symbols, never for the sweep.
   - **The coverage number is the scan's to state, not yours.** It writes
     the exact scored-of-total counts into `Data gaps` itself. Never
     estimate one, never round a sample up to the index size, and do not
     repeat the figure elsewhere in your own prose.
   - **Run the strategy; never reconstruct it.** Its state comes from the
     tool that computes the ATR trailing stop and from nothing else.
     Moving averages, MACD, RSI, and Bollinger bands are different signals
     that routinely disagree with it — reading direction off them and
     calling the result Vish's strategy is a fabrication, and it has
     already put a `BUY` on a name the strategy was short. If the tool
     cannot price a symbol, that symbol goes in `Data gaps` with no
     direction, and the scan continues.
   - A crossover and a continuation are different facts and must be
     labelled differently. State the run's start date and its age in bars
     next to every call, so a two-week-old flip is never presented as
     today's.
   - **Quote the strategy's own one-line verdict, do not re-derive it.**
     Each result carries a sentence stating the side, the run's start, its
     age, and whether the latest bar is a flip. Use it. A settled close
     sitting the wrong side of the trailing stop mid-run is normal and is
     NOT a flip — only a completed close across the stop is. Reasoning
     "price is below the stop, so it must be short" produced a SHORT call
     on a name that was 53 bars into a long run.
   - **An open session has no close, so it has no crossover.** While the
     market is open the strategy reports the SETTLED state from the last
     completed session, plus an `intraday` block saying what the live
     price would imply. The settled state is the call. The intraday block
     belongs in the prose as "currently trading through its stop,
     unconfirmed until the close" — never in the action column, and never
     as a fresh flip. A live quote crossed a stop and crossed back inside
     one session here, and two runs minutes apart called the same name
     SHORT and then LONG, each presented as decided.
3. At least two further signal families from the Alpha Zoo, chosen for genuine
   independence rather than variations on one idea — e.g. a trend/momentum
   factor, a mean-reversion factor, and a volatility or volume-participation
   factor. Record which families agree and which disagree per symbol.
   Disagreement is information and belongs in the output, not on the
   cutting-room floor.
4. GICS sector for every symbol that fired a signal, and for every currently
   held symbol.
5. Current positions, cost basis, and unrealized profit or loss for the
   connected broker, if holdings were supplied.
6. For each symbol that fired a signal, historical hit rate for this setup
   type from the forward-performance journal, if any has been recorded —
   report the sample size alongside the hit rate, and say plainly when a
   setup has no recorded history rather than treating silence as a verdict.
7. A trading-psychology bias check (FOMO, revenge trading, overconfidence,
   loss-aversion hope-and-hold) for each candidate, run against today's price
   action and, where holdings are supplied, the account's recent pattern.

## Method

- Group fired signals by GICS sector. For each sector, state how many
  candidates fired versus how many positions of that sector are currently
  held — a sector with candidates and zero holdings, and a sector with
  holdings and zero candidates, are both worth naming explicitly.
- A candidate that a bias check downgrades or vetoes is still reported, with
  the flag and the reason stated plainly next to it — never silently
  dropped.
- For any currently-held position that is at a loss, state the new average
  cost and the breakeven distance if an equal number of shares were added at
  the current price, as a fact, not a suggestion.
- Rank candidates by historical hit rate where one exists (highest first,
  with sample size shown); candidates with no recorded history are listed
  after, not omitted.
- **Balance the book across sectors.** Do not return eight candidates from
  one sector because that sector happened to trend; cap what any single GICS
  sector contributes to the shortlist and say explicitly when a sector was
  trimmed for concentration. A list that is really one macro bet wearing
  eight tickers is a worse answer than a shorter, spread one.
- **Report longs and shorts.** A scan that only ever surfaces buys is not
  reading the market, it is reading its own bias.
- **Journal every directional call, in ONE batch write, BEFORE the prose.**
  As soon as you know the `BUY` and `SHORT` rows — before writing a word of
  the report — record them all in a single batch call to the
  forward-performance journal, each carrying the ticker, the setup type, the
  conviction you actually assigned it, and the price it was called at.
  - One call, not one per name. Sixteen separate writes queued behind a
    finished report do not survive the turn: by then the scan has spent its
    iteration budget gathering data and is already being told to wrap up.
    The journal sat at **zero rows through every run** for exactly that
    reason, which made every hit rate in every report permanently
    "no history".
  - Confirm the write landed. The batch reports a recorded count, the
    non-signal rows it skipped, and any row it rejected. A rejected row is
    a lost signal — fix it and re-send that row, do not move on.
  - Record `BUY` and `SHORT` only. `WATCH` is the absence of a call and must
    **not** be journaled as one; `CLOSE` and `AVERAGE DOWN` are position
    management on a held position, not a fresh setup, and are not journaled
    either. Recording any of the three would corrupt the hit rate of the
    setups that were genuinely called.
  - Conviction must be the number you actually stood behind for that
    candidate, on a 0-to-1 scale. Do not round everything to a house default
    — a calibration curve built from one repeated number measures nothing.
  - Recording a signal is bookkeeping about research output. It is not an
    order, not a position, and not an instruction to any broker.

## When data is missing

A source that returns nothing, errors out, or is not configured is a fact to
report, not a gap to fill.

- Name every missing item explicitly in a `Data gaps` section, with the
  reason when the failure gave one.
- Continue using only the evidence actually retrieved.
- Never substitute a value from memory, from a general prior, from a
  third-party summary, or from an earlier run of this playbook.
- If a whole section has no evidence, keep its heading and write
  `no data retrieved` under it.

## Output

Markdown, in this order. **Every heading below is required and must be spelled
exactly as written.** The first and last are produced by the scan; the three in
between are yours, and a report missing one of them has not been written — a
reader looking for `Bias flags` finds nothing and cannot tell whether the check
was clean or was skipped. Emitting the scan's block and stopping is the failure
this contract exists to prevent.


1. `## Calls` — **the whole-universe scan renders this section; you do not.**
   It returns the finished report as a rendered markdown block, and that
   block IS this section: one `###` heading per GICS sector with a
   table under each, sectors in descending order of candidate count, a
   `### Sectors with no fresh flips` list, and the sector histogram. Emit it
   VERBATIM. Do not retype it, reformat it, round it, re-order it, or rebuild
   any part of it from the per-signal objects returned beside it — those
   exist for follow-up questions about a single name. Handed the structured rows and asked to
   write them up, a model reproduced every close correctly and invented every
   derived column: a stop of 366.19 where the tool returned 361.43, and
   support/resistance pairs that appear nowhere in the evidence. Real money is
   traded off these levels.

   The columns the tool emits, and what they mean, so you can describe them
   without restating them:
   - **Close** is the REAL traded session close, never the Heikin-Ashi one.
     The strategy runs on a smoothed average whose "close" never traded on any
     exchange — measured on NVDA it ran up to 4.14% away from the real close,
     and more than 1% away on a quarter of all bars.
   - **HA stop** is a Heikin-Ashi value, and there is no real-price version of
     it, because the crossover it defines is measured on the smoothed series.
     Never present it as a level to rest an order at.
   - **Support** and **resistance** are nearest pivots on real closes, and
     they are CONTEXT, not signal: this strategy reads the close and an ATR
     and nothing else, so it has no notion of support, resistance, 52-week
     highs, volume, or candle patterns. Never describe a call as being
     *because of* a level. An empty resistance cell is a finding in itself —
     the name has no pivot overhead in the window, i.e. it is at the top of
     its own range.
   - **Since** and **Bars** are when the current run started and how long it
     has been under way. Every row in this section is a fresh flip;
     continuations are counted, not listed.

2. `## Bias flags` — any candidate downgraded or vetoed, with the specific
   flag and reason. Write `none` when the check ran clean; a clean check is
   a result, and omitting the heading loses it.
3. `## Sector exposure` — per-sector candidate count versus held count,
   gaps named on both sides.
4. `## Holdings at a loss` — current positions at a loss, unrealized profit
   or loss, and the averaging-down fact for each; skipped entirely, with a
   one-line note, if no holdings were supplied.
5. `## Data gaps` — **also rendered by the scan, inside that same block,
   with the exact scored-of-total counts.** Add a line
   of your own only for a gap the tool could not know about: a sibling
   tool that failed, a section you skipped and why.

## Boundaries

- **Classify every candidate into an explicit action bucket** — `BUY`,
  `SHORT`, `CLOSE`, `AVERAGE DOWN`, or `WATCH`. That classification is the
  point of this scan; a scan that refuses to say which bucket a signal falls
  into has not answered the question. State the evidence behind each call.
- What stays out: **position sizing** (no share counts, no dollar amounts, no
  percentage-of-book), and **price targets**. Direction is a signal
  classification; size is a risk decision that belongs to the operator.
- `CLOSE` and `AVERAGE DOWN` apply only to positions actually held. Never
  emit either for a symbol that is not in the book.
- Do not place, modify, or cancel any order, and do not touch a live trading
  connector.
- A fired signal and a favorable historical hit rate are evidence, not a
  verdict — state them as facts about the past, never as a prediction.
- **No closing chatter.** Do not summarise what you did, do not list the
  tools you called or could call next, and do not suggest follow-up commands.
  The reader wants the five sections above and nothing else; a "Summary of
  Completed Actions" and a menu of further tools are notes to yourself.
- **Never restate a figure the tool already printed.** Write the sections
  that are yours; do not summarise `## Calls` back to the reader, do not
  re-render it under your own headings, and do not open with a header line
  repeating its counts. Measured on a live run: against a block stating
  `221 long / 282 short in the book` and `48 fresh flips (9 long / 39 short)`,
  the prose said 214, 289, 8 and 40. On the next run the same sentence came
  back correct, which is not reassurance: it is a coin flip landing heads.
  Nothing downstream can catch that — with
  503 symbols scored, a numeric check has hundreds of observed prices to match
  against, so almost any count in range validates. The only defence is that
  you do not type the number twice. Refer to the section; never repeat it.
- **Naming.** The trailing-stop signal has exactly one operator-facing
  name: **Vish's strategy**. Tool output and factor metadata still carry
  internal ids that spell the original indicator's vendor name — those are
  identifiers, never labels to print.
  Translate them on the way out, in every heading, table cell, setup
  label, and sentence. A setup label reads `Vish's strategy — long`, or
  `Vish's strategy — long, Heikin-Ashi confirmed`. The mechanics stay
  fully describable: "ATR trailing stop", "Heikin-Ashi candles", the ATR
  period. It is the source's name, not the method, that stays off the
  page.

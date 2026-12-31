# Plutus-Live — Strategy/Persona Layer on Vibe-Trading

## 1. Purpose

Vibe-Trading (`HKUDS/Vibe-Trading`, cloned here, `upstream` remote — no `origin`,
so nothing can accidentally push back to HKUDS) is a mature, live-trading-capable
LLM agent with 13 broker connectors and a real bounded-autonomy safety system
(mandate + kill switch). We are not building a trading agent from scratch — we
are adding a strategy/persona/memory layer on top of one that already works,
without weakening anything it already does to keep the user safe.

**Hard constraint, restated because it governs every design choice below:**
never weaken, remove, disable, or bypass the mandate gate, the kill switch, or
any other of Vibe-Trading's existing risk controls. Every new component in
this spec is additive: new factors, new tools, new skills, new connector —
never edits to `src/live/`, `src/trading/service.py`'s gate-routing logic, or
`src/agent/context.py`.

## 2. What we learned about Vibe-Trading (verified against source, not assumed)

### 2.1 It's a ReAct agent, not a classic signal→order bot

`agent/src/agent/loop.py`'s `AgentLoop` is a general-purpose tool-calling loop.
Live/unattended trading is a separate subsystem, `agent/src/live/`:
`LiveRunner.run_once()` (`runtime/runner.py:407`) ticks on a schedule, and on
each tick runs a fixed sequence — **halt check → mandate/expiry check →
reconcile → invoke the full agent → audit** — never importing the agent's
internals directly, only calling it the same way a chat session would.

### 2.2 The mandate: a read-only contract the agent cannot write

`agent/src/live/mandate/model.py` — `Mandate` is a frozen dataclass:
`HardCaps` (max order notional, max total exposure, max leverage, an
`allowed_instruments` whitelist that denies by default when empty, max trades
per day), `UniverseConstraint` (asset-class whitelist, liquidity/market-cap
floors, symbol denylist), `ConsentMeta` (a SHA-256 consent token + expiry,
proving a human authored it). `agent/tests/test_no_set_mandate_tool.py`
AST-scans `src/live/` for anything resembling a self-authorization function or
a mandate-file write and fails the build if one appears — the only writer,
`commit.py::commit_mandate`, is deliberately not exposed as an agent tool.
**We will never add a tool or code path that writes a mandate.**

### 2.3 Two parallel enforcement gates — this is the load-bearing fact for Backpack

- **MCP-remote brokers** (e.g. Robinhood today): `src/live/registry.py`'s
  `wrap_live_broker_tools` auto-classifies every tool from a recognized
  live-broker MCP server as READ or WRITE/UNKNOWN (unknown fails closed as
  WRITE) and transparently substitutes `LiveOrderGuardTool` for anything
  write-shaped. This is structurally automatic for any MCP server matched by
  `is_live_broker()`.
- **Direct-SDK connectors** (all 11 in `_SDK_CONNECTOR_MODULES`, plus IBKR's
  read-only `local_tws` transport, plus where Backpack will go): these are
  plain Python function calls. The gate is enforced **by convention**, not
  structurally: `src/trading/service.py::place_order` branches on
  `profile.environment` and only routes `"live"` orders through
  `src/live/sdk_order_gate.py::execute_live_order`. `alpaca/profiles.py`'s own
  docstring says it outright: *"this connector layer just records the
  capability... the caller enforces it."*

  **Consequence we must design around:** a new connector is safe automatically
  only if every order-placing call goes through `src.trading.service.place_order`
  (or, for non-order live actions, `execute_live_action`). If we ever added a
  second entry point that called a connector's `place_order` directly, it
  would silently skip the mandate gate. **Rule for this project: the Backpack
  connector, and any tool we write that can place an order, must import and
  call `src.trading.service.place_order` — never a connector module's
  `place_order` directly.** This will be asserted by a test (§8).

### 2.4 Kill switch: a filesystem sentinel, independent of the agent process

`agent/src/live/halt.py` — `<runtime_root>/live/HALT` (global) or
`<runtime_root>/live/<broker>/HALT` (per-broker), a pure file-existence check.
Checked at the top of both gates *and* at tool-registration time (a tripped
halt means order tools are never even handed to the model). Stops new
submissions only — cancellation is explicitly exempted ("risk-reducing"),
and flattening open positions is a separate opt-in
(`mandate.flatten_on_halt`, default `False`). Multiple trigger surfaces: CLI
`/halt`, REST `POST /live/halt`, or literally touching the file — plus even a
bare "stop"/"halt"/"停" chat message is intercepted before reaching the agent
(`cli/main.py:857-899`). We will not touch `halt.py`.

### 2.5 Paper vs. live

`TradingProfile.environment: Literal["paper","live"]`. Default profile
system-wide is `ibkr-paper-local` — paper by default. Paper orders bypass the
mandate/kill-switch path entirely (go straight to the broker sandbox); only
`"live"` profiles route through the gate. **Every Backpack profile will
necessarily be `environment: "live"`**, since Backpack has no sandbox — which
means, reassuringly, every single Backpack order will always route through
the full mandate/kill-switch gate. There is no configuration of the Backpack
connector that skips it.

### 2.6 IBKR today is read-only — no order placement exists for it at all

`agent/src/trading/connectors/ibkr/local.py` talks only to a user's own local
TWS/IB Gateway session for reads (account snapshot, positions, open orders,
quotes, historical bars) and its own docstring states it "exposes no
order-placement method." Its transport is `local_tws`, which
`service.py:301-306` short-circuits to "unsupported" for `place_order`
unconditionally — this isn't a paper/live gating decision, order placement is
structurally absent for IBKR in Vibe-Trading today.

**Decision, flagged for visibility rather than another round-trip:** phase 1
uses IBKR purely as a **read** source (account/positions/P&L for the
portfolio-awareness layer, §5.3) — which is exactly what portfolio-awareness
needs anyway. Extending IBKR into an order-placing `broker_sdk` connector
(via `ib_async`, which `local.py` deliberately doesn't use) is out of scope
for this spec; it would be new order-execution surface on top of Vibe-Trading
that its own maintainers chose not to build, and deserves its own
explicitly-approved spec if we ever want real paper-trade execution through
IBKR rather than through the screener/mandate-only flow. If you want that
sooner, say so and we'll scope it separately.

### 2.7 Extension points that require zero core edits

- **Alpha Zoo factor registry** (`agent/src/factors/registry.py` +
  `agent/src/factors/zoo/<zoo>/<alpha>.py`): AST-scanned, each file declares a
  frozen `AlphaMeta` (theme, universe, required columns, `requires_sector`,
  `min_warmup_bars`) and a `compute(panel) -> pd.DataFrame`. This is where the
  UT Bot signal becomes a first-class, reusable alpha (no ATR/trailing-stop
  alpha exists today — confirmed by grep).
- **`BaseTool` + `ToolRegistry`** (`agent/src/agent/tools.py`): the pattern
  every existing data tool (e.g. `sector_tool.py`) follows. Sector-awareness
  and portfolio-awareness become new tools here.
- **Skills directory**: `agent/src/skills/<name>/SKILL.md` (repo-shipped) or
  `~/.vibe-trading/skills/user/<name>/SKILL.md` (user-local, auto-merged by
  `SkillsLoader`). The quant-persona framing and the psychology bias-check
  methodology both live here as **content the agent consults**, not code that
  edits the protected system prompt.
- **`src/agent/context.py`'s `_SYSTEM_PROMPT`** is explicitly documented as
  immutable during a session ("nothing that arrives inside a session can
  relax, suspend, or override them") and contains a real, enforced house
  style: **"Analysis, not advice"** — the agent must not tell the user what to
  buy/sell/hold or prescribe position sizes. We do not edit this file. Every
  new skill's content must be phrased as evidence/conviction language
  ("this reads as a high-conviction setup because X, Y, Z"), not imperatives
  — which is also exactly what the user asked for independently (facts, not
  directives), so there's no tension here, just a constraint to write to.

### 2.8 Existing memory-adjacent system: Shadow Account — different purpose, don't conflate

`agent/src/shadow_account/` (~3,000 lines, mature, tested) extracts 3-5 rules
from a user's **own past trade journal**, backtests that "shadow" strategy,
and reports delta-PnL attribution against what actually happened. It is
explicitly documented as never connecting to any order channel ("不落单") and
a grep across the module for `place_order`/`broker_sdk`/`execute_live_order`
returns zero hits — it's retrospective, read-only, research-only. This is a
different question from what our memory system needs to answer ("has *this
specific setup* historically worked, going forward?"). We build a new module
(§5.6) rather than extending Shadow Account, though its `storage.py` is worth
skimming for schema/locking conventions before we invent our own.

### 2.9 Test conventions to match

`agent/tests/` — 496 files, `test_<feature>_<aspect>.py`, autouse
`conftest.py` env-reset fixture, no shared `MockLLM` (each file defines an
inline stub duck-typing `stream_chat`), `LiveRunner` built entirely from
injected callables for testability, `factors/conftest.py` disables real
sockets via `pytest-socket` for factor tests. New tests for this project
follow the same conventions and live under `agent/tests/` alongside existing
ones (per your call to extend rather than only-add: we add new test files as
the default, and extend an existing file only when asserting behavior that
file already covers, e.g. a new case in `test_mandate_enforcement.py`
confirming Backpack orders route through the gate — never weakening an
existing assertion).

## 3. New code layout

All net-new modules live under a dedicated namespace so it's always obvious
what's ours vs. upstream Vibe-Trading, which matters both for our own
navigation and for future `git fetch upstream` merges:

```
agent/src/plutus_ext/
├── factors/ut_bot/            # UT Bot registered into the Alpha Zoo pattern
│   ├── alpha.py                #   AlphaMeta + compute(panel)
│   └── ut_bot.py               #   ported algorithm (see §5.1)
├── sector/                     # GICS tagging + exposure/gap tool (§5.2)
├── portfolio/                  # holdings/P&L awareness tool (§5.3)
├── psychology/                 # bias-check veto/downgrade layer (§5.4)
├── memory/                     # pattern store, journal, avoid-list, calibration (§5.6)
└── connectors/backpack/        # new broker connector (§5.7)
    └── sdk.py

agent/src/skills/quant-persona/SKILL.md       # §5.5
agent/src/skills/trading-psychology/SKILL.md  # §5.4 methodology doc

agent/tests/plutus_ext/         # mirrors the module layout above
```

`agent/src/factors/zoo/` and `agent/src/tools/` are where the Alpha Zoo and
`ToolRegistry` actually discover things, so `ut_bot/alpha.py` and the
sector/portfolio tools register themselves there per the existing pattern
(a thin registration shim, logic lives in `plutus_ext/`) rather than moving
Vibe-Trading's discovery mechanism to look somewhere new.

## 4. Persona & psychology — how they actually plug in

Two skills, consulted by the agent like any other skill, not new code paths:

- `quant-persona/SKILL.md`: hedge-fund-grade technique reference — mean
  reversion, vol-regime awareness, correlation/hedging, risk-adjusted sizing
  framing, drawdown discipline, gap-fill/VWAP/opening-range patterns,
  cross-sectional ranking, options-flow skew as sentiment. Written in the
  analysis-not-advice register throughout. Contains the explicit, unmovable
  boundary from the brief: legitimate edge-finding only, no manipulation,
  spoofing, front-running, or insider-information reasoning, under any
  framing — stated as a hard rule in the skill file itself, not just in this
  spec, so it's in front of the agent every time the skill loads.
- `trading-psychology/SKILL.md`: the FOMO / revenge-trading / overconfidence /
  loss-aversion / confirmation-bias checklist, framed (per §2.7) as a
  **confidence-annotation and downgrade mechanism** — it can mark a
  screener/alpha output as bias-flagged and lower its ranked conviction, or
  exclude it from the shortlist entirely, but it does this by changing what
  data reaches the agent's context (via the portfolio/memory tools' output),
  not by issuing an imperative itself.

Both are ordinary `SKILL.md` files; nothing about loading them requires
touching `context.py`.

## 5. Per-subsystem design

### 5.1 UT Bot signal (Task #5)

Port `~/Desktop/plutus/plutus/screener/ut_bot.py` byte-for-byte into
`agent/src/plutus_ext/factors/ut_bot/ut_bot.py` — no re-derivation. Reuse
`~/Desktop/plutus/tests/screener/test_ut_bot.py` as the regression suite
verbatim (adjusted only for import paths), since it's hand-traced and
adversarially reviewed. Explicit regression case for the known bug: assigning
the signal column must be `pd.Series(signal, index=df.index, dtype=object)`,
never bare `pd.Series(signal, dtype=object)` — add a test that constructs a
DataFrame with a real `DatetimeIndex` and asserts signal values are not
silently NaN'd. Wrap it as an Alpha Zoo entry (`alpha.py`) with
`requires_sector=False`, `min_warmup_bars=atr_period`, so it's queryable
through the same `Registry` every other alpha uses — this is what lets the
sector/portfolio/memory layers below treat it as just another signal input
rather than a special case.

### 5.2 Sector awareness (Task #6)

No GICS data exists in Vibe-Trading today (only China A-share Eastmoney
sectors). New tool `sector_tool` (mirroring `agent/src/tools/sector_tool.py`'s
shape) backed by a GICS mapping — sourced from a static/cached reference
table rather than a live paid feed for v1 (research candidates: a
free/permissive GICS-equivalent-mapping dataset or ticker→sector from the
existing broker connectors' instrument metadata where available). Surfaces,
per sector: current portfolio exposure (from §5.3), count of screener
candidates the UT Bot alpha is currently flagging (target 10-20 per sector,
capped, not forced), and the gap between the two. Informational only — no
"you should rotate into X" language, consistent with §2.7 and the user's own
requirement.

### 5.3 Portfolio/holdings awareness (Task #7)

New tool built on the already-reusable, broker-agnostic
`src.trading.service` reads (`get_positions`, `get_account`, `get_history`,
`get_open_orders`, `get_quote`) — no new broker-read code needed for IBKR.
Uses `agent/src/quantlib/attribution.py` (Brinson-Fachler sector attribution)
and `agent/src/quantlib/risk.py` (VaR/CVaR/max drawdown) as the computational
base rather than reimplementing. Output is strictly factual: "position X is
down 8% from cost basis, current UT Bot signal is sell" — never "you should."

### 5.4 Trading-psychology bias-check layer (Task #8)

New tool + skill pair. The tool takes a candidate pick (signal + context: is
this ticker up sharply today/this week [FOMO], was the account's last trade a
loss and is this a larger size than typical [revenge], has the account had N
consecutive wins [overconfidence], is this an existing losing position with a
broken thesis being held [loss-aversion], does the setup narrative
suspiciously match what the user already believes [confirmation bias]) and
returns a structured verdict: `clean | downgraded | vetoed` with the specific
bias flagged and the evidence. Called before a signal is finalized into
anything surfaced to the user, per the brief. This is new capability — the
existing `behavioral-finance` skill teaches exploiting *other* traders' biases
as alpha, and `research-discipline` is a self-checklist for research quality,
neither does signal-level veto.

### 5.5 Quant persona (Task #9)

Covered in §4. No separate implementation beyond the skill file — persona is
prompt content, not code, per the extension-point constraint in §2.7.

### 5.6 Memory / learning system (Task #10)

Genuinely new module (§2.8), `agent/src/plutus_ext/memory/`:

- **Pattern-memory store**: keyed by (setup type, ticker-or-sector), records
  forward N-day outcomes. Queried by the persona skill before finalizing
  conviction language — "this setup has hit target X% of the time
  historically" becomes something the agent can actually say because the data
  exists, not something it infers.
- **Forward performance journal**: every recommendation the system surfaces
  gets logged and marked to market at 1/5/10/20 trading days out. This is the
  only ground truth for whether the UT Bot + psychology + persona stack adds
  value over the raw alpha.
- **Avoid-list**: derived (not hand-maintained) from the journal — tickers/
  setups with a poor hit-rate over a minimum sample size get auto-flagged and
  excluded from future shortlists, with the flag itself logged so it can be
  reviewed/reversed.
- **Calibration tracking**: predicted-conviction-bucket vs. realized win rate,
  computed from the journal, exposed as data the agent (or a future UI) can
  render — not a hardcoded claim of accuracy.

Storage: local (SQLite, matching the lightweight-local pattern
`shadow_account/storage.py` already uses in this repo) rather than a new
service dependency. Full schema and query design is intentionally left to the
implementation plan (writing-plans), not this architecture spec.

### 5.7 IBKR wiring (Task #11)

Per §2.6: phase 1 is **read-only**, using the existing `ibkr-paper-local`
default profile as-is for account/positions/quotes/bars feeding §5.3. No
order-placement code added for IBKR in this phase. This satisfies "default
to paper trading" trivially (there's no live order path to accidentally
default away from) while giving the portfolio/sector layers real data.

### 5.8 Backpack Exchange connector (Task #12)

New `broker_sdk`-style connector, `agent/src/plutus_ext/connectors/backpack/sdk.py`
mirrored into `agent/src/trading/connectors/backpack/` for registration (per
the `_SDK_CONNECTOR_MODULES` pattern in `service.py`) — kept as two files
(logic in `plutus_ext`, thin registration + `TradingProfile` set in
`trading/connectors/backpack/`) for the same reason as §3.

Built structurally on **Trading212's connector as template** (`requests`,
no SDK, `Config` dataclass → `build_config` → `check_status`/
`get_account_snapshot`/etc. → `place_order`/`cancel_order`) — it's the only
existing connector using raw HTTP rather than a vendor SDK, which is what
Backpack (no official SDK) needs. On top of that:

- **ED25519 signing**: request signing per Backpack's documented scheme
  (alphabetically-ordered params + timestamp/window, signed with the account's
  ED25519 private key, sent as `X-API-Key`/`X-Signature`/`X-TIMESTAMP`/
  `X-WINDOW` headers).
- **Two order flows**: spot/perp via `POST /api/v1/order` (direct), and
  tokenized-equity RFQ (`AAPL.US_USDC_RFQ` etc.) via the request→quote→accept
  flow (`POST /api/v1/rfq` → poll/stream `GET /api/v1/rfqs` or
  `account.rfqUpdate` → `POST /api/v1/rfq/accept`). The connector's
  `place_order` normalizes both into the same interface `service.py` expects;
  RFQ's extra latency (waiting for a quote) is handled as a bounded poll with
  a clear timeout/error rather than a blocking indefinite wait.
- **No paper-trading boundary — the most important thing to get right**:
  Backpack has no sandbox, and Trading212's own docstring in this codebase
  states the established house convention for exactly this situation:
  *"Order placement and cancellation are disabled for every profile until
  \[the broker\] offers a structural paper/demo safety boundary this
  connector can verify."* We are deliberately diverging from that convention
  here, per your explicit instruction to wire up live trading immediately —
  flagging that divergence clearly rather than silently following or
  silently overriding the codebase's own established precedent. The
  divergence is bounded by: every order-placing call goes through
  `src.trading.service.place_order` (§2.3 — this is what guarantees the
  mandate gate runs), every profile is `environment: "live"` (§2.5 — this is
  what guarantees the gate isn't skippable), and every order requires
  per-order human confirmation same as any other live broker (no autonomous
  placement, matching the execution-safety section of the brief). If you'd
  rather match the Trading212 precedent instead (read-only until we build our
  own simulated-fill paper layer, per the first option you didn't pick), say
  so and this section changes — it's a one-line flip in `sdk.py`, not a
  rearchitecture.

## 6. Testing strategy

- UT Bot: reuse the hand-verified test file verbatim (§5.1).
- New Alpha Zoo entry: `agent/tests/factors/test_ut_bot_alpha.py` following
  the `GOOD_META`/`GOOD_COMPUTE` fixture style in
  `agent/tests/factors/test_registry.py`, `pytest-socket` disabled per
  existing convention.
- New tools (sector, portfolio, psychology): unit tests calling `.execute()`
  directly with mocked HTTP/broker reads, mirroring `test_sector_tool.py`'s
  shape.
- Backpack connector: unit tests with mocked HTTP (no live calls in CI,
  matching every other connector's test approach) plus one explicit
  integration-style test asserting that calling the connector's `place_order`
  through `src.trading.service.place_order` on a `"live"` profile triggers
  `execute_live_order` (i.e., the gate actually runs) — this is the test that
  makes §2.3's "never bypass the chokepoint" rule enforced rather than just
  documented. Extends `test_mandate_enforcement.py` with a Backpack case
  rather than duplicating its scaffolding, per your "extend where natural"
  answer.
- Memory system: schema/query unit tests plus a synthetic-journal test
  proving the avoid-list and calibration computations are correct on known
  input (hand-computed expected output, not just "doesn't crash").
- Full existing 496-file suite must stay green throughout — no existing test
  is edited to make new code pass; if new code seems to require that, the new
  code is wrong, not the test.

## 7. Explicitly deferred (out of scope for this spec)

- IBKR live order execution (§2.6) — separate spec if/when wanted.
- A UI/dashboard for the calibration chart — v1 exposes the data, rendering
  is future work.
- Backpack's prediction-markets and dated-futures market types — spot, perp,
  and RFQ tokenized-equities only for v1.
- Any second broker beyond IBKR (read) and Backpack (live) in this phase.

## 8. Open items carried forward, not resolved silently

1. §2.6 — IBKR order execution is out of scope; flagged, not decided against
   permanently.
2. ~~§5.8 — Backpack's live-from-day-one posture...~~ **Superseded (2026-08-20):**
   the user decided live trade execution is too risky for an AI-driven,
   VPS-deployed system and scoped it out of this project entirely, not just
   deferred. §5.8 (Backpack connector) is **dropped, permanently, not built.**
   The project is research/analysis/scanning only: signals, sector/portfolio
   awareness, psychology checks, memory/calibration — informational output,
   no order placement anywhere, on any broker. IBKR stays read-only (already
   true today — no order-placement code exists for it in this codebase).

## 9. Scope addendum (2026-08-20)

Per the user: "UT Bot is just 1 of the indicators" — more signals are
expected over time, following the same Alpha Zoo extension pattern UT Bot
already established (§5.1). First addition: the user's actual charting style
is Heikin Ashi on 1-day candles, so UT Bot (and future signals) should also
be computable on Heikin-Ashi-smoothed OHLC, not just raw price — as a new
alpha (`ut_bot_heikin_ashi`), reusing UT Bot's already-hand-verified trailing-
stop logic against transformed input, not a new algorithm.

Also requested: an "averaging out" analysis on a losing position — given a
ticker already held at a loss, show the new average cost basis and breakeven
distance if more shares were added at the current price. Pure arithmetic,
stated as fact (matching §5.3's "never a directive" rule) — not a
recommendation to actually average down.

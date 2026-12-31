# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Primary user is the founder/operator (a single trader running their own research agent), self-hosted. They are technically sophisticated, comfortable with dense financial data, and use the product both on desktop (deep research sessions) and periodically checking scheduled reports.

## Product Purpose
Vish is a research and analysis agent for equities/options built on the Vibe-Trading framework. It scans markets (S&P 500), runs technical signals (UT Bot ATR trailing-stop, Heikin Ashi variant, and the wider Alpha Zoo), classifies by GICS sector, reads portfolio/broker context, and screens every signal through a trading-psychology bias check before surfacing it. **Trade execution is explicitly out of scope, permanently** — this is a research/analysis/scanning tool only, never an order-placing system, by the operator's own standing decision.

## Positioning
Unlike generic backtesting or screener tools, Vish combines (a) the operator's own hand-verified signal logic, (b) portfolio-aware context (including averaging-down analysis on losing positions), and (c) a psychology bias-check layer that can veto or downgrade a signal for FOMO/revenge-trading/overconfidence/loss-aversion/confirmation-bias — plus a genuine forward-performance memory (signals are journaled and marked-to-market at 1/5/10/20 days, feeding an auto-derived avoid-list and calibration tracking). No execution path exists anywhere in the system.

## Operating Context
- Runs as a self-hosted agent (FastAPI backend + this React SPA), deployed at clawger.com / api.clawger.com.
- Daily "Signal Scan" playbook: scans S&P 500 around market open/close, categorizes by sector, checks portfolio exposure and averaging-down opportunities, runs UT Bot (raw + Heikin Ashi) across the universe, filters through the psychology layer, and produces a buy/sell shortlist.
- The operator also runs ad-hoc chat-driven research (backtests, correlation studies, options analysis, alpha-factor exploration) through the same agent loop.
- Broker/portfolio connectivity is read-only context (positions, unrealized P&L) — never a write/order path.

## Capabilities and Constraints
- Alpha Zoo: 460+ registered factors, AST-scanned purity gate, includes the operator's own `plutus` zoo (UT Bot, UT Bot on Heikin-Ashi).
- Mandate gate + kill switch are core safety primitives inherited from Vibe-Trading; they are never weakened, bypassed, or given a write path from the agent.
- Portfolio, sector, and bias-check tools are read-only (`is_readonly=True`).
- LLM backend: mixed providers, now adding Google Vertex/Gemini via a GCP service account (mirroring an existing, working setup on a sibling deployment), alongside whatever Vibe-Trading already supports.
- No execution connector exists or will be added for any broker, on any VPS, ever — this is a durable product constraint, not a temporary phase.

## Brand Commitments
- Product name: **Vish** (renamed from "Vibe-Trading", by way of "Plutus", for this deployment). Icon: the operator's own hand-drawn character, traced to a single evenodd SVG path.
- Light is the only theme; the dark-mode toggle was removed from the shell.

## Evidence on Hand
- Existing, functioning app at `frontend/` (93 components/pages) — treated as incumbent visual truth and functional baseline, not a template to imitate uncritically.
- Operator-supplied icon source: `pluto-planet.png` (512×512).
- A sibling deployment ("tenpo") has a working Google Vertex/Gemini service-account setup (`GOOGLE_APPLICATION_CREDENTIALS` + `@ai-sdk/google-vertex`-equivalent pattern) to mirror on this VPS.

## Product Principles
1. Research and analysis only — never execution. This bounds every future feature decision.
2. Every signal is accountable: journaled, marked-to-market, and calibration-tracked, not fire-and-forget.
3. Psychology-aware by default: the bias-check layer sits between signal generation and the human, not bolted on as an afterthought.
4. Operate-mode UI: the tool disappears into the task. Density and consistency over decoration; the operator is here to work, not be sold to.
5. Self-hosted, single-operator trust boundary — auth exists to keep the deployment private, not to serve multiple tenants.

## Accessibility & Inclusion
No project-specific requirement beyond standard WCAG-level keyboard/contrast support already present in the incumbent implementation (RTL support for Arabic locale, focus-visible rings, skip-to-main link).

---
*Assumptions inferred from the operator's direct requests across this build session (no live interview round was run); labeled here per the operator's explicit go-ahead to proceed autonomously. Correct anything above that's off.*

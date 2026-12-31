# Design

## Precedence — read this first

**Where beUI's shipped visual treatment conflicts with anything below on pure aesthetics, beUI wins.** The components installed under `src/components/agents/` and `src/components/motion/` are already well-designed; sanding them down to match a rule in this document makes the product worse, not more consistent. Operator's ruling: *"more weight to beui, coz it's already pretty af."*

The split, so this is unambiguous:

| beUI owns | This document owns |
|---|---|
| Shadows and elevation | Color **tokens** (never hardcode a hex — this is what makes light/dark work) |
| Corner radii | Brand identity: the Vish name, the Vish mark in ink |
| Internal spacing, padding, density | The stage/timeline palette **and its mapping table** (product semantics, not decoration) |
| Motion and animation (`motion/react` stays) | Everything in `## Responsive` |
| Component-level composition | Accessibility floors: contrast, visible focus, `prefers-reduced-motion` |
|  | Refusals that are about *meaning*, not taste (no execution affordances; failures never render as a pastel stage) |

Practical consequences of this ruling, overriding what the sections below say:

- **The drop-shadow ban is lifted.** It applied when the system was hairline-only; beUI uses elevation, and a flat shell wrapping elevated components looks unfinished. Shadows are allowed where beUI uses them and on shell surfaces that need to read as floating (drawer, top bar, overlays).
- **beUI's radii win** over the 8px/12px scale below.
- **Do not rewrite beUI's motion into this document's CSS keyframes.** Those keyframes exist for surfaces with no beUI equivalent — they are not a replacement for beUI's own animation.

Everything below still applies to surfaces beUI does not cover, and the right-hand column above applies everywhere, always.

## Thesis: a mind at work, not a dashboard

Vish is a **live quant trader** — it thinks, plans, and executes research continuously. The interface's one owned idea is that the operator can *see it reasoning*. This refuses the category default: the fintech dashboard, a static grid of metric tiles that implies the numbers were always just sitting there.

The three-beat rhythm — **think → plan → execute** — is the app's structural spine, not a decoration:

- **Think.** Reasoning is legible while it happens. The agent's tool calls, the factor it's evaluating, the ticker it's pulling, the hypothesis it's testing — these stream as a visible working trace, not a spinner. A thinking agent shows its work in progress tense.
- **Plan.** Before acting, intent is stated: which universe, which signals, what the psychology layer will screen for. The Signal Scan surfaces its plan as a readable sequence, so the operator knows what's about to run and can read the shape of the answer before it lands.
- **Execute.** Results arrive as resolved state with provenance — this signal, from this factor, on this data, screened by this bias check, journaled at this timestamp. Every conclusion traces back to the step that produced it.

The pulse is the signature: a live agent has a *heartbeat* — the scheduled scan that ran at close, the position being marked to market, the journal entry maturing at day 5. Surfaces carry a quiet sense of currency (when did this last update, what is running right now) without resorting to fake activity animation. Motion here means "something is genuinely happening," and nothing else.

Mode: **Operate**. The operator is in a task — familiarity and density are virtues, and the tool disappears into the work. But "disappears" governs chrome, not the reasoning: the working trace is the content, and it earns the room to be read.

Light is the only theme. The dark tokens still exist and are maintained, but the toggle was removed from the shell — see the colour section.

## Lineage — superseded, kept as the record

This system was first built in the **Cursor design language**: warm-cream canvas `#f7f7f4`, warm ink `#26251e`, an antique bronze-gold accent, hairline-only depth, 400-weight editorial display.

**That direction was rejected.** The operator's words, on seeing it: *"its not aesthetic at all what u built now, u r giving the same thing back."* The diagnosis was correct — it was the incumbent app repainted, not redesigned, and the cream-plus-bronze palette was *adding* decoration when the goal wanted subtraction.

The current reference is **ChatGPT's web interface**: pure white, no borders, generous whitespace, a two-step neutral grey for hierarchy, and nothing decorative. What survived from the Cursor pass: the editorial type weights (display stays light, never bold) and the timeline pastels for AI action stages. What did not: the cream ground, the bronze accent, and the hairline-only rule.

This section stays as history so the reasoning isn't re-litigated from scratch. **It is not current guidance.**

## Color strategy: neutral chrome, colour only for data

The chrome carries **no brand colour at all**. Hierarchy comes from spacing and a two-step neutral grey — nothing else. Anything tinted in the shell reads as decoration and makes the surface louder, which is the opposite of the goal. A token-contract test pins the chrome to **zero saturation** so a tint cannot creep back.

**Black is the only "accent"**, and only for genuine primary actions: the send button, a confirm. Never the nav, never a selected row — those use a neutral grey wash so nothing in the chrome competes with the content.

Colour appears in exactly three places, all of them meaning:
1. **P&L semantics** — green/red, standard finance convention, load-bearing.
2. **Bias verdicts** — amber for downgraded, red for vetoed.
3. **The timeline pastels** — AI action stages, strictly scoped to the working trace and the scan plan.

### Tokens (HSL, light first) — the shipped values

```
--background:        0  0% 100%   (pure white)
--foreground:        0  0% 8%
--card:              0  0% 100%
--sidebar:           0  0% 97.3%  (a hair off-white, so it groups without a border)
--popover:           0  0% 100%
--muted:             0  0% 94.5%  (selection / hover wash — neutral, not tinted)
--muted-foreground:  0  0% 42%
--body:              0  0% 25%
--border:            0  0% 92.5%
--border-soft:       0  0% 95.5%
--border-strong:     0  0% 85%
--primary:           0  0% 8%     (black — primary actions only)
--primary-active:    0  0% 0%
--primary-foreground:0  0% 100%
--destructive:       0 72% 51%
--success:         164 63% 33%
--danger:            0 72% 51%
--warning:          38 85% 48%
--info:            217 75% 52%
--radius:            0.75rem      (12px — controls read softer)
--radius-card:       1rem         (16px — cards)
```

Dark mode keeps a 4-level surface system (`background` → `card` → `popover` → `border`, ≥5 lightness points apart), with `--primary` inverted to near-white — a black button on a dark ground is invisible, so the ink CTA becomes a bright one.

**Dark mode is not user-reachable.** The tokens exist and work, but the toggle was removed from the shell along with the language switcher and version stamp. Light is the only theme the operator can select, and `theme-boot.js` plus `useDarkMode` share one rule to enforce it. Re-adding a toggle is a product decision, not a styling one — a Layout test asserts the removed chrome stays removed.

### Timeline palette — AI action stages

Five pastels marking what the agent is doing. **Scoped strictly to the working trace and the scan plan** — never system action colors, never decoration, never on a surface where nothing is running:

```
--stage-thinking: 18  55% 72%   (#dfa88f peach)
--stage-scanning: 124 27% 71%   (#9fc9a2 mint)
--stage-reading:  212 50% 75%   (#9fbbe0 pastel blue)
--stage-writing:  270 42% 76%   (#c0a8dd lavender)
--stage-done:     36  59% 47%   (#c08532 warm gold)
```

Mapped to Vish's own verbs: **Thinking** (reasoning), **Scanning** (universe/factor sweep — Cursor's "Grepping"), **Reading** (data/quote fetch), **Writing** (producing strategy/journal output), **Done**.

**The binding mapping.** `stores/agent.ts` already derives an `ActivityVerb` from the running tool's name (`deriveActivityVerb`). That derivation is the hook — do not invent a parallel one:

| Condition | Token | Pill label |
|---|---|---|
| `state === "thinking"` | `--stage-thinking` | THINKING |
| verb `readingMarketData` | `--stage-reading` | READING |
| verb `runningBacktest` | `--stage-scanning` | BACKTESTING |
| verb `validatingNumbers` | `--stage-thinking` | VALIDATING |
| verb `writingStrategy` | `--stage-writing` | WRITING |
| verb `working` | none (neutral dot) | WORKING |
| `state === "done"` | `--stage-done` | DONE |
| `stopped` / `timeout` / `failed` | none (semantic color) | — |

The logic behind the collisions: **peach is cognition** (reasoning and validating are both the agent checking itself), **mint is sweeping** (running a backtest across a universe), **blue is fetching**, **lavender is producing**, **gold is finished**. Terminal failure states stay out of the pastel channel entirely — they belong to the semantic red/amber vocabulary, because a failure must never look like just another pretty stage.

## Typography

**Inter** is the single family, standing in for Cursor's licensed CursorGothic (the substitute its own spec names). **JetBrains Mono** carries every genuine data surface: tickers, code, prices, numeric table columns — never as a "technical" costume elsewhere.

The editorial move that defines this voice: **display stays at weight 400 with negative tracking.** Never bold. A 700-weight heading turns a magazine into a dashboard.

| Role | Size | Weight | Tracking | Use |
|---|---|---|---|---|
| display-lg | 36px | 400 | -0.72px | Page titles |
| display-md | 26px | 400 | -0.33px | Section heads |
| display-sm | 22px | 400 | -0.11px | Card group titles |
| title-md | 18px | 600 | 0 | Component titles |
| title-sm | 16px | 600 | 0 | List labels |
| body-md | 16px | 400 | 0 | Default body |
| body-sm | 14px | 400 | 0 | Dense rows, secondary |
| caption | 13px | 400 | 0 | Metadata |
| label | 11px | 600 | 0.88px, uppercase | Section labels, stage pills |
| code | 13px | 400 | 0 | JetBrains Mono — all data/code |
| button | 14px | 500 | 0 | Control labels |

`font-variant-numeric: tabular-nums` on every price, percentage, and numeric column so digits don't jitter between rows or across live updates.

## Icons

**Hugeicons** (`@hugeicons/react` + `@hugeicons/core-free-icons`), stroke variant, one consistent weight throughout. Replaces `lucide-react` entirely — no mixing icon families on one surface. Standard sizes: 14px (inline/dense rows), 16px (default nav/buttons), 20px (section headers/empty states).

## Depth & surfaces — space first, then soft elevation

**Group with whitespace before reaching for any edge.** The single most common failure on this surface is boxing things: a `border border-border` around every panel turns a calm page into a grid of cells. If a group needs separating, try space, then a `bg-black/[0.02]` wash, and only then an edge.

| Level | Treatment | Use |
|---|---|---|
| Canvas | `--background` pure white | Page floor, content column |
| Sidebar | `--sidebar` (97.3%) + one thin `border-e` | The nav panel — its tint does most of the grouping |
| Grouped block | `bg-black/[0.02]` wash, no border | Sections inside a page |
| Raised | soft multi-layer shadow, no border | The composer, floating overlays, beUI components |

**Shadows are allowed** — the earlier hairline-only ban was lifted when beUI's elevation took precedence (see the precedence table). They belong on things that genuinely float above content: the composer slab, dropdowns, the mobile drawer. They do not belong on static panels, where they are decoration.

### Radius

Soft. 12px on controls, 16px on cards, `9999px` on pills, badges, and the composer's round buttons. beUI's own radii win inside beUI components.

### Spacing

4px base unit: 4 / 8 / 12 / 16 / 20 / 24 / 32 / 48. Page sections separate at 32px — this is a working surface, not a landing page.

## Components

Every interactive control needs default/hover/focus/active/disabled states, plus loading and error where applicable:

- Buttons: `active:scale-[0.97]` (150ms ease-out) — a pressed control must feel pressed.
- Active nav/list-item state: background tint (`bg-primary/10`) + `text-primary` + medium weight — **not** a colored left-border bar (the incumbent session-list active state used `border-s-2 border-s-primary`; replace with the same tint treatment used in the main nav for one consistent "current selection" vocabulary across the whole app).
- Overlays (dropdowns, the language switcher menu) already correctly escape their container via `position: fixed` — keep that pattern for anything new.
- Skeleton states for loading (already used for the session list) — no bare spinners inside content.
- Empty states teach the interface (e.g. "No sessions yet — start one from Agent"), not a bare "Nothing here."

## Motion

150–250ms, `ease-out` (or the existing `cubic-bezier(0.16, 1, 0.3, 1)` expo-out already used for message-enter), `transform`/`opacity` only. Motion conveys state — a reveal, a press, a loading transition — never decoration, and never an orchestrated page-load sequence (this is a tool people load into a task, not a marketing site).

**The one authored moment — the working trace.** Where the agent is genuinely thinking, motion carries it: reasoning steps arrive with a staggered rise (each step ~40ms behind the last, expo-out), the active step holds a soft breathing indicator (opacity 0.5↔1 over ~1.6s, `ease-in-out`), and a step resolving to done settles with a scale-from-0.96 + fade. This is the app's signature interaction and the only place choreography is spent.

**Live-state vocabulary** (used *only* when something is actually happening — never as ambient decoration). Each stage carries an uppercase 11px `label`-scale pill in its timeline pastel, plus a dot:
- `thinking` — `--stage-thinking` pill, breathing dot, step text in `--foreground`.
- `scanning` — `--stage-scanning` pill (universe/factor sweep).
- `reading` — `--stage-reading` pill (quote/data fetch).
- `writing` — `--stage-writing` pill (journal + memory writes).
- `done` — `--stage-done` pill, check glyph, text drops to `--muted-foreground`, no motion.
- `queued` — no pill, static dot in `--muted-foreground`, text muted.
- `failed` — no pill, dot in `--danger`, text carries the error inline.

The pastels are what make a running agent legible at a glance — a column of peach/mint/blue pills reads as *work happening* before a single word is parsed. That is the whole point, and it is why they never appear anywhere else.

### Working-trace interaction

Patterns adopted from the beUI `agent-activity` reference (`.claude/skills/beui`), implemented in CSS — **do not add `motion/react` or `framer-motion`** for these; the keyframes in `index.css` already cover them and a new animation runtime is not worth 4KB of behavior.

- **Bounded, gliding viewport.** The trace lives in a max-height ~208px scroll region. While the run is active it glides with the stream (pinned to the newest step); once complete the region shrinks to content height and becomes user-scrollable.
- **Active runs stay expanded; completed runs collapse** to a one-line summary ("Read 4 sources · ran 2 backtests · 38s") with a disclosure chevron. Nobody wants to scroll past a finished 200-step trace to reach the answer.
- **Three step states**, distinct at a glance: `pending` (hollow ring, text at 55% opacity), `active` (filled dot inside a breathing halo), `complete` (check glyph, text at 90%).
- **Shimmer the active label, not a spinner.** A left-to-right highlight sweep across the "Thinking…" text over ~1.8s. A spinner says "wait"; a shimmering label says "reading, right now."
- The trace never blocks the answer — it sits above the response and stays readable while tokens stream in below it.

Numbers that update in place (P&L, live prices, marked-to-market journal values) cross-fade over 200ms rather than snapping — the value changed because something moved, and the interface should say so quietly. Never animate a number that didn't change.

Reduced motion: every one of the above collapses to an instant state swap. The breathing indicator becomes a static filled dot. Nothing above is load-bearing for comprehension.

## Responsive

Mobile is a real target, not a degraded desktop. The operator checks a scan result or a position from a phone; that path must feel designed, not survived.

**Breakpoints** (Tailwind defaults): `<640` phone · `640–1024` tablet · `≥1024` desktop. The app is information-dense, so the tablet band matters — it is where a naive desktop layout breaks first.

**Hard rules:**
- **The page body never scrolls horizontally.** Wide content (tables, charts, code, the options chain) scrolls inside its own `overflow-x-auto` container with the surrounding layout intact.
- **Touch targets ≥44px** on phone for anything tappable. The desktop-dense `h-7` control is a `h-11` on touch; density is a desktop affordance, not a universal one.
- **No hover-only affordances.** The session list's rename/delete buttons currently appear on `group-hover` — on touch that is unreachable. Anything hover-revealed needs a persistent or long-press equivalent below `lg`.
- **Respect the safe area.** Bottom-anchored UI (the composer) uses `env(safe-area-inset-bottom)` so it clears the iOS home indicator.
- **Type does not shrink below 14px on phone** for body copy. The editorial display sizes step down (`display-lg` 36px → 26px), but reading text holds.

**Structural transforms, not fluid squeezing:**

| Surface | Desktop | Phone |
|---|---|---|
| Sidebar | persistent 256px panel, collapsible to a 48px rail | **off-canvas drawer** behind a hamburger, closes on navigate. The current 48px icon-only rail is a desktop crutch — it wastes scarce width and strands the session list. |
| Session list | inside the sidebar | inside the drawer |
| Chat composer | inline at the bottom of the column | sticky to the viewport bottom, safe-area padded |
| Working trace | 208px bounded viewport | 160px, collapses to a summary line by default |
| Data tables | full table | horizontal scroll container; the identifying column (ticker) is `sticky left-0` so a row stays identifiable while scrolling |
| Positions / signals | table rows | **card per row** below `sm` — a 9-column table is unreadable at 390px no matter how it scrolls |
| Multi-column page layouts | 2–3 columns | single column, source order preserved |
| Charts | fixed height | reduced height, ECharts `resize()` on breakpoint change |

**The verification width is 390px** (iPhone 14/15 logical width), plus 768px for tablet. A layout that only works at 375px because it barely fits is not passing.

- Gradient text or gradient hero fills.
- Glass/blur as decoration (vs. a specific, deliberate effect).
- A kicker/eyebrow label above any heading.
- Same-size icon+heading+text cards as page scaffolding; nested cards.
- Sparklines/progress-rings standing in for real chart content (ECharts already renders real charts here — keep it that way).
- Monospace as a "technical" costume outside genuine data/code.
- **Bold display type.** Display stays at weight 400; 600 is reserved for `title-*` and control labels. A bold heading is the tell that the editorial voice was abandoned.
- **Any brand colour in the chrome.** Black is the only action colour. Timeline pastels are state, not brand; semantic red/green are data, not brand.
- Timeline pastels anywhere outside the working trace and the scan plan.

## Rebrand

- Name: **Vish** everywhere the incumbent said "Vibe-Trading" (by way of "Plutus") (nav brand mark, page titles, `<title>`, aria-labels, footer, README-facing copy is out of scope for this pass — app-facing strings only).
- Icon: the operator's own hand-drawn character, traced to a single `fill-rule="evenodd"` path using `currentColor` (the eye whites are real holes, so the mark inverts on dark surfaces), exported to `favicon.svg` plus PNG sizes. Two steps the trace needed: the strokes were **dilated first** — the source is line art whose ~6px strokes fall under one pixel at a 20px sidebar size and wash out entirely — and the path was **re-fitted to its viewBox**, since the source has wide white margins that would otherwise leave the mark floating small in the frame.
- **The mark renders in ink (`--foreground`).** Black mark, black wordmark — the chrome carries no colour at all.
- Light mode is the boot default in `theme-boot.js` (currently follows system preference when no saved choice exists — flip the no-saved-preference fallback to light).

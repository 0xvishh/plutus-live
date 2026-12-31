import { useMemo, useState } from "react";
import { ArrowUpRight, ChevronDown, Search } from "@/lib/icons";
import { cn } from "@/lib/utils";
import { MarkdownContent } from "@/components/chat/MessageBubble";
import { BrandMark } from "@/components/common/BrandMark";
import { BiasVerdictBadge } from "@/components/signals/BiasVerdictBadge";
import type { ParsedSignal, ParsedSignalReport, SignalAction } from "@/components/signals/parseSignalReport";

export interface ScanResultsProps {
  reportMarkdown: string;
  parsed: ParsedSignalReport;
  runLabel: string | null;
  heldTickers: ReadonlySet<string>;
  avoidTickers: ReadonlySet<string>;
  /**
   * Open this ticker in the agent. There used to be a second "Chart" action
   * beside it, but both called `openTickerChat` with a different sentence --
   * two buttons, one destination. Asking Vish about a name can produce the
   * chart along with everything else, so the row carries one action.
   */
  onAgent: (ticker: string) => void;
}

const UNCLASSIFIED_SECTOR = "Unclassified";

/**
 * A long is green and a short is red, but CLOSE and AVERAGE DOWN act on a
 * position already held and are deliberately neutral -- colouring them like a
 * direction would read as a fresh call on a name the scan is only managing.
 */
const ACTION_STYLES: Record<SignalAction, string> = {
  BUY: "bg-success/10 text-success ring-success/20",
  SHORT: "bg-danger/10 text-danger ring-danger/20",
  CLOSE: "bg-foreground/[0.06] text-foreground ring-foreground/10",
  "AVERAGE DOWN": "bg-foreground/[0.06] text-foreground ring-foreground/10",
  WATCH: "bg-foreground/[0.03] text-muted-foreground ring-foreground/[0.07]",
};

function ActionChip({ action, direction }: { action: SignalAction | null; direction: ParsedSignal["direction"] }) {
  // No action column in the report is a degraded row, not an empty one: the
  // direction still says which way the strategy is carrying.
  const label = action ?? (direction ? direction.toUpperCase() : null);
  if (!label) return <span className="text-muted-foreground">—</span>;
  const style = action
    ? ACTION_STYLES[action]
    : direction === "long"
      ? ACTION_STYLES.BUY
      : direction === "short"
        ? ACTION_STYLES.SHORT
        : ACTION_STYLES.WATCH;
  return (
    <span className={cn("inline-flex rounded-sm px-1.5 py-0.5 font-mono text-[10px] font-semibold tracking-wider ring-1 ring-inset", style)}>
      {label}
    </span>
  );
}

function money(value: number | null): string {
  return value === null ? "—" : value.toFixed(2);
}

/** Signed percent, coloured by side rather than by sign: a short moving away
 *  from its stop is a negative number and a healthy one. */
function DistanceCell({ value, direction }: { value: number | null; direction: ParsedSignal["direction"] }) {
  if (value === null) return <span className="text-muted-foreground">—</span>;
  const healthy = direction === "short" ? value < 0 : value > 0;
  return (
    <span className={cn(healthy ? "text-success" : "text-danger")}>
      {value > 0 ? "+" : ""}
      {value.toFixed(2)}%
    </span>
  );
}

/**
 * Where the close sits between its nearest support and nearest resistance.
 *
 * The strategy is blind to both — it reads the close and an ATR and nothing
 * else — so this band is the one part of the row that says what the signal
 * could not see. A missing resistance is itself the finding: no pivot
 * overhead means the name is at the top of its own range, which is where
 * this strategy fires most of its shorts.
 */
function LevelBand({ signal }: { signal: ParsedSignal }) {
  const { support, resistance, close } = signal;
  if (close === null || (support === null && resistance === null)) {
    return <span className="text-caption text-muted-foreground">—</span>;
  }

  const lo = support ?? close;
  const hi = resistance ?? close;
  const span = hi - lo;
  const pct = span > 0 ? ((close - lo) / span) * 100 : resistance === null ? 100 : 0;

  return (
    <div className="flex items-center gap-2">
      <span className="w-12 shrink-0 text-right font-mono text-[11px] tabular-nums text-muted-foreground">
        {support === null ? "—" : support.toFixed(0)}
      </span>
      <span
        className="relative h-[3px] w-16 shrink-0 rounded-full bg-foreground/10"
        role="img"
        aria-label={
          `close ${close.toFixed(2)}` +
          (support === null ? ", no support below" : `, support ${support.toFixed(2)}`) +
          (resistance === null ? ", nothing overhead" : `, resistance ${resistance.toFixed(2)}`)
        }
      >
        <span
          className="absolute -top-[3px] h-[9px] w-[2px] -translate-x-1/2 rounded-full bg-foreground"
          style={{ left: `${Math.max(0, Math.min(100, pct))}%` }}
        />
      </span>
      <span
        className={cn(
          "w-12 shrink-0 font-mono text-[11px] tabular-nums",
          resistance === null ? "text-success" : "text-muted-foreground",
        )}
        title={resistance === null ? "No pivot overhead — at the top of its range" : undefined}
      >
        {resistance === null ? "clear" : resistance.toFixed(0)}
      </span>
    </div>
  );
}

/** The row's single action: hand this ticker to the agent. */
function AskVish({ ticker, onAgent }: { ticker: string; onAgent: (t: string) => void }) {
  return (
    <button
      type="button"
      onClick={() => onAgent(ticker)}
      // Labelled outright: a visible "Ask Vish" plus an sr-only " about AAPL"
      // concatenates to "Ask Vishabout AAPL" in the accessibility tree — the
      // leading space is dropped in name computation.
      aria-label={`Ask Vish about ${ticker}`}
      className={cn(
        "group inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border border-transparent px-2 py-1.5",
        "text-caption text-muted-foreground transition-colors",
        "hover:border-border hover:bg-foreground/[0.03] hover:text-foreground",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      )}
    >
      <BrandMark className="h-4 w-4 shrink-0 text-foreground/45 transition-colors group-hover:text-foreground" />
      Ask Vish
      {/* Up-right, not right: this leaves the scan for the agent. */}
      <ArrowUpRight className="h-3 w-3 shrink-0 opacity-60 transition-opacity group-hover:opacity-100" />
    </button>
  );
}

/**
 * Fresh crossover vs continuation, as a dot.
 *
 * Filled = the flip happened on this bar. Hollow = the run was already under
 * way. It reads at a glance down a column of sixty rows in a way the words
 * "fresh" and "continuation" never did, and the distinction matters: a
 * two-week-old flip presented like today's is the thing the playbook keeps
 * warning about. Never colour alone -- the fill carries it, and the title
 * plus screen-reader text say it outright.
 */
function FreshnessDot({ isFresh }: { isFresh: boolean | null }) {
  if (isFresh === null) return null;
  const label = isFresh ? "fresh flip on this bar" : "continuation of a run already under way";
  return (
    <span className="inline-flex items-center" title={label}>
      <span
        className={cn(
          "h-[7px] w-[7px] rounded-full border",
          isFresh ? "border-info bg-info" : "border-muted-foreground/40 bg-transparent",
        )}
      />
      <span className="sr-only">{label}</span>
    </span>
  );
}

/**
 * Strip the agent's list-item scaffolding off a bias line.
 *
 * `biasLinesFor` lifts the raw markdown bullets, so the cell was rendering
 * "- JPM: downgraded -- overconfidence: 6 consecutive wins >= 5" — the dash,
 * the ticker already in the row, and the verdict already in the badge, all
 * restated before the only new information. What is left is the reason.
 */
function biasReasonText(reason: string, ticker: string): string {
  return reason
    .replace(/^[-*•]\s*/, "")
    .replace(new RegExp(`^${ticker}\\s*[:\\-–—]\\s*`, "i"), "")
    .replace(/^(vetoed|downgraded|clean)\s*(--|—|-|:)?\s*/i, "")
    .trim();
}

function BiasCell({ signal, isOnAvoidList }: { signal: ParsedSignal; isOnAvoidList: boolean }) {
  const suppressed = signal.verdict === "vetoed";
  const reason = signal.biasReason ? biasReasonText(signal.biasReason, signal.ticker) : null;
  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-1">
        <BiasVerdictBadge verdict={signal.verdict} />
        {isOnAvoidList ? (
          <span className="rounded-sm bg-warning/10 px-1 py-0.5 font-mono text-[10px] text-warning">AVOID</span>
        ) : null}
      </div>
      {reason ? (
        <p
          className={cn(
            "text-[11px] leading-snug",
            suppressed ? "text-muted-foreground" : "text-warning/85",
          )}
        >
          {reason}
        </p>
      ) : null}
    </div>
  );
}

/**
 * Desktop table + mobile card list off one row set, switched with CSS, the
 * same split `PositionsTable` uses -- an eleven-column table is unreadable at
 * 390px however it scrolls.
 */
function SectorSection({
  sector,
  signals,
  heldTickers,
  avoidTickers,
  onAgent,
}: {
  sector: string;
  signals: ParsedSignal[];
  heldTickers: ReadonlySet<string>;
  avoidTickers: ReadonlySet<string>;
  onAgent: (ticker: string) => void;
}) {
  const longs = signals.filter((s) => s.direction === "long").length;
  const held = signals.filter((s) => heldTickers.has(s.ticker)).length;

  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
        <h3 className="text-title-sm text-foreground">{sector}</h3>
        <span className="text-caption text-muted-foreground">
          {signals.length} fired
          <span className="mx-1.5 text-foreground/20">·</span>
          <span className="text-success">{longs} long</span>
          <span className="mx-1.5 text-foreground/20">·</span>
          <span className="text-danger">{signals.length - longs} short</span>
          {held > 0 ? (
            <>
              <span className="mx-1.5 text-foreground/20">·</span>
              {held} held
            </>
          ) : null}
        </span>
      </div>

      {/* Desktop / tablet */}
      <div className="hidden overflow-x-auto rounded-card border border-border bg-card sm:block">
        {/* Named, because a page carries one table per sector and "table" on
            its own tells a screen-reader user nothing about which. */}
        <table className="w-full text-left text-body-sm" aria-label={`${sector} calls`}>
          <thead>
            <tr className="border-b border-border text-label uppercase text-muted-foreground [&>th]:whitespace-nowrap [&>th]:px-4 [&>th]:py-3 [&>th]:font-medium">
              {/* Pinned. Ten roomy columns are wider than the container, and
                  the browser scrolls the overflow on focus — which slid the
                  ticker off-screen and left rows of numbers identifying
                  nothing. */}
              <th scope="col" className="sticky left-0 z-20 !bg-card">Symbol</th>
              <th scope="col">Action</th>
              <th scope="col">Vish&rsquo;s strategy</th>
              <th scope="col" className="text-right">Close</th>
              <th scope="col" className="text-right">HA stop</th>
              <th scope="col" className="text-right">To stop</th>
              <th scope="col">Support &rarr; resistance</th>
              <th scope="col">Hit rate</th>
              <th scope="col">Bias</th>
              <th scope="col"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {signals.map((signal) => {
              const suppressed = signal.verdict === "vetoed";
              return (
                <tr
                  key={signal.ticker}
                  className={cn(
                    "group border-t border-border-soft transition-colors hover:bg-foreground/[0.02]",
                    suppressed && "opacity-60",
                  )}
                >
                  <td className="sticky left-0 z-10 whitespace-nowrap border-e border-border-soft bg-card px-4 py-3.5 transition-colors group-hover:bg-[color-mix(in_srgb,hsl(var(--card))_98%,hsl(var(--foreground)))]">
                    <span className="font-mono text-[13px] font-medium text-foreground">{signal.ticker}</span>
                    {heldTickers.has(signal.ticker) ? (
                      <span className="ms-1.5 rounded-sm bg-foreground/[0.06] px-1 py-0.5 font-mono text-[10px] text-muted-foreground">
                        HELD
                      </span>
                    ) : null}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5">
                    <ActionChip action={signal.action} direction={signal.direction} />
                  </td>
                  {/* nowrap like every other cell: the state string carries a
                      date and a bar count, and letting it wrap to three lines
                      made row heights ragged down the table. The container
                      already scrolls horizontally. */}
                  <td className="whitespace-nowrap px-4 py-3.5 text-caption text-muted-foreground">
                    <span className="inline-flex items-center gap-2">
                      <FreshnessDot isFresh={signal.isFresh} />
                      {signal.state ?? "—"}
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5 text-right font-mono tabular-nums text-foreground">
                    {money(signal.close)}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5 text-right font-mono tabular-nums text-muted-foreground">
                    {money(signal.trailingStop)}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5 text-right font-mono tabular-nums">
                    <DistanceCell value={signal.distancePct} direction={signal.direction} />
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5">
                    <LevelBand signal={signal} />
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5 text-caption text-muted-foreground">
                    {signal.hitRate ?? "—"}
                  </td>
                  {/* The one cell allowed to wrap — a bias reason is a
                      sentence, and truncating it would hide why a call was
                      vetoed, which is the thing that must never be lost. */}
                  <td className="min-w-[13rem] px-4 py-3.5 align-top">
                    <BiasCell signal={signal} isOnAvoidList={avoidTickers.has(signal.ticker)} />
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5 text-right">
                    <AskVish ticker={signal.ticker} onAgent={onAgent} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Mobile */}
      <ul className="space-y-2 sm:hidden">
        {signals.map((signal) => {
          const suppressed = signal.verdict === "vetoed";
          return (
            <li
              key={signal.ticker}
              className={cn("rounded-card border border-border bg-card p-3", suppressed && "opacity-60")}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[13px] font-medium text-foreground">{signal.ticker}</span>
                  <ActionChip action={signal.action} direction={signal.direction} />
                  {heldTickers.has(signal.ticker) ? (
                    <span className="rounded-sm bg-foreground/[0.06] px-1 py-0.5 font-mono text-[10px] text-muted-foreground">
                      HELD
                    </span>
                  ) : null}
                </div>
                <span className="font-mono text-body-sm tabular-nums text-foreground">{money(signal.close)}</span>
              </div>
              <p className="mt-1 inline-flex items-center gap-2 text-caption text-muted-foreground">
                <FreshnessDot isFresh={signal.isFresh} />
                {signal.state ?? "—"}
              </p>
              <dl className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-caption">
                <div className="flex gap-1">
                  <dt className="text-muted-foreground">Stop</dt>
                  <dd className="font-mono tabular-nums text-foreground">{money(signal.trailingStop)}</dd>
                </div>
                <div className="flex gap-1">
                  <dt className="text-muted-foreground">To stop</dt>
                  <dd className="font-mono tabular-nums">
                    <DistanceCell value={signal.distancePct} direction={signal.direction} />
                  </dd>
                </div>
                <div className="flex gap-1">
                  <dt className="text-muted-foreground">Hit rate</dt>
                  <dd>{signal.hitRate ?? "—"}</dd>
                </div>
              </dl>
              <div className="mt-2"><LevelBand signal={signal} /></div>
              <div className="mt-2 flex items-end justify-between gap-2">
                <div><BiasCell signal={signal} isOnAvoidList={avoidTickers.has(signal.ticker)} /></div>
                <AskVish ticker={signal.ticker} onAgent={onAgent} />
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/**
 * Side filter. Not the five action buckets: the question a reader actually
 * arrives with is "what am I buying / what am I shorting", and CLOSE and
 * AVERAGE DOWN are position management on names already held rather than a
 * side. They stay reachable under "all" and are never silently dropped.
 */
type SideFilter = "all" | "long" | "short";

const SIDE_FILTERS: ReadonlyArray<{ key: SideFilter; label: string }> = [
  { key: "all", label: "All" },
  { key: "long", label: "Buys" },
  { key: "short", label: "Shorts" },
];

export function ScanResults({ reportMarkdown, parsed, runLabel, heldTickers, avoidTickers, onAgent }: ScanResultsProps) {
  const [reportOpen, setReportOpen] = useState(parsed.signals.length === 0);
  const [side, setSide] = useState<SideFilter>("all");
  const [query, setQuery] = useState("");

  const visible = useMemo(() => {
    const needle = query.trim().toUpperCase();
    return parsed.signals.filter((s) => {
      if (side !== "all" && s.direction !== side) return false;
      if (needle && !s.ticker.toUpperCase().includes(needle)) return false;
      return true;
    });
  }, [parsed.signals, side, query]);

  const bySector = useMemo(() => {
    const groups = new Map<string, ParsedSignal[]>();
    for (const signal of visible) {
      const sector = signal.sector || UNCLASSIFIED_SECTOR;
      const bucket = groups.get(sector);
      if (bucket) bucket.push(signal);
      else groups.set(sector, [signal]);
    }
    // Descending by candidate count, as the playbook's Output contract orders
    // them -- the count is the finding, so alphabetical would bury it.
    return Array.from(groups.entries()).sort(
      ([aName, a], [bName, b]) => b.length - a.length || aName.localeCompare(bName),
    );
  }, [visible]);

  const totals = useMemo(() => {
    const longs = parsed.signals.filter((s) => s.direction === "long").length;
    const held = parsed.signals.filter((s) => heldTickers.has(s.ticker)).length;
    return { fired: parsed.signals.length, longs, shorts: parsed.signals.length - longs, held };
  }, [parsed.signals, heldTickers]);

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-title-sm text-foreground">Results</h2>
        {runLabel ? <span className="text-caption text-muted-foreground">{runLabel}</span> : null}
      </div>

      {totals.fired > 0 ? (
        <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-card border border-border bg-border sm:grid-cols-4">
          {[
            { k: "Fired", v: totals.fired, cls: "text-foreground", hint: "candidates in this scan" },
            { k: "Long", v: totals.longs, cls: "text-success", hint: "carrying long" },
            { k: "Short", v: totals.shorts, cls: "text-danger", hint: "carrying short" },
            { k: "Already held", v: totals.held, cls: "text-foreground", hint: "in your book" },
          ].map(({ k, v, cls, hint }) => (
            <div key={k} className="flex flex-col gap-1 bg-card px-5 py-6">
              <dd className={cn("font-mono text-display-lg leading-none tabular-nums", cls)}>{v}</dd>
              <dt className="text-label uppercase text-muted-foreground">{k}</dt>
              <p className="text-caption text-muted-foreground/70">{hint}</p>
            </div>
          ))}
        </dl>
      ) : null}

      {totals.fired > 0 ? (
        <div className="flex flex-wrap items-center gap-3">
          <div
            className="inline-flex rounded-lg border border-border p-0.5"
            role="group"
            aria-label="Filter calls by side"
          >
            {SIDE_FILTERS.map((f) => {
              const count =
                f.key === "all" ? totals.fired : f.key === "long" ? totals.longs : totals.shorts;
              const active = side === f.key;
              return (
                <button
                  key={f.key}
                  type="button"
                  onClick={() => setSide(f.key)}
                  aria-pressed={active}
                  // Labelled outright: the count sits in its own span, and a
                  // bare label plus adjacent span concatenates to "Buys2" in
                  // the accessibility tree rather than "Buys 2".
                  aria-label={`${f.label}, ${count}`}
                  className={cn(
                    "rounded-md px-2 py-0.5 text-caption-sm transition-colors",
                    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    active
                      ? "bg-foreground/[0.06] font-medium text-foreground"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {f.label}
                  {/* The count travels with the label so an empty side is
                      visibly empty rather than looking like a broken filter. */}
                  <span className="ms-1.5 font-mono tabular-nums opacity-60">{count}</span>
                </button>
              );
            })}
          </div>

          <label className="relative min-w-[9rem] flex-1">
            <span className="sr-only">Search calls by symbol</span>
            <Search
              className="pointer-events-none absolute start-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground"
              aria-hidden="true"
            />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter by symbol"
              // Deliberately NOT sized with the side tabs. They are a dense
              // control and want to recede; this is a text field that has to
              // stay readable while typing. Shrinking the pair together made
              // the tabs right and the input unusable.
              className="w-full rounded-lg border border-border bg-background py-2 ps-9 pe-3 text-body-sm outline-none transition-colors placeholder:text-muted-foreground focus:border-border-strong focus-visible:ring-2 focus-visible:ring-ring"
            />
          </label>
        </div>
      ) : null}

      {parsed.dataGapsText ? (
        <div
          className={cn(
            "rounded-card border border-border bg-card px-4 py-3 text-caption text-muted-foreground",
            // MarkdownContent is styled for the chat transcript: 15px prose
            // with 1.75 leading. Inside a small notice block that dwarfed the
            // tables it annotates. Tailwind's prose-p utilities wrap their
            // element selector in :where(), which contributes no specificity,
            // so a descendant override here (0,1,1) wins cleanly without
            // touching the shared component.
            "[&_p]:text-caption [&_p]:leading-relaxed",
            "[&_li]:text-caption [&_li]:leading-relaxed",
            "[&_p]:my-1.5 [&_ul]:my-1.5 [&_li]:my-0",
          )}
        >
          <span className="font-medium text-foreground">Data gaps: </span>
          {/* The section is authored markdown -- `vish_scan` writes "**503 of
              503** constituents" and a bullet list. Rendered as a raw string
              the reader saw the asterisks. */}
          <MarkdownContent content={parsed.dataGapsText} />
        </div>
      ) : null}

      {bySector.length > 0 ? (
        <div className="space-y-7">
          {bySector.map(([sector, signals]) => (
            <SectorSection
              key={sector}
              sector={sector}
              signals={signals}
              heldTickers={heldTickers}
              avoidTickers={avoidTickers}
              onAgent={onAgent}
            />
          ))}
          {/* Runs the full width of the tables it explains, as three parallel
              definitions rather than one paragraph — the reader is checking
              one term, not reading prose. */}
          <dl className="grid gap-x-8 gap-y-3 border-t border-border-soft pt-4 text-[11px] leading-snug text-muted-foreground sm:grid-cols-3">
            <div>
              <dt className="font-medium text-foreground">Close</dt>
              <dd>Real session close, as traded.</dd>
            </div>
            <div>
              <dt className="font-medium text-foreground">HA stop</dt>
              <dd>Heikin-Ashi level. Smoothed, never traded — not an order price.</dd>
            </div>
            <div>
              <dt className="font-medium text-foreground">Support &rarr; resistance</dt>
              <dd>
                Nearest pivots each side. Context only — the strategy never saw them.{" "}
                <span className="text-success">clear</span> = nothing overhead.
              </dd>
            </div>
          </dl>
        </div>
      ) : totals.fired > 0 ? (
        <p className="rounded-card border border-border bg-card px-4 py-6 text-center text-body-sm text-muted-foreground">
          No call matches this filter.
        </p>
      ) : parsed.hasSection.signals ? (
        <p className="rounded-card border border-border bg-card px-4 py-6 text-center text-body-sm text-muted-foreground">
          No signals fired in this run.
        </p>
      ) : null}

      <div className="rounded-card border border-border bg-card">
        <button
          type="button"
          onClick={() => setReportOpen((v) => !v)}
          aria-expanded={reportOpen}
          className="flex w-full items-center justify-between px-4 py-3 text-left text-body-sm font-medium text-foreground"
        >
          Full report
          <ChevronDown className={cn("h-4 w-4 text-muted-foreground transition-transform", reportOpen && "rotate-180")} aria-hidden="true" />
        </button>
        {reportOpen ? (
          <div className="border-t border-border-soft px-4 py-4">
            <MarkdownContent content={reportMarkdown} />
          </div>
        ) : null}
      </div>
    </section>
  );
}

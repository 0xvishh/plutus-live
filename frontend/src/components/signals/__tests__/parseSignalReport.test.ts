import { describe, expect, it } from "vitest";
import { parseSignalReport } from "@/components/signals/parseSignalReport";

/**
 * The current playbook contract: `## Calls` with one `### <sector>` table per
 * GICS sector, sector in the heading rather than a column, and the real
 * session close beside the Heikin-Ashi trailing stop.
 */
const REPORT = `
## Calls

### Information Technology

| Symbol | Action | Vish's strategy | Close | Trailing stop | To stop | Families agree | Fresh/Continuation | Hit rate | Bias |
|---|---|---|---|---|---|---|---|---|---|
| NVDA | SHORT | short since 2026-08-20 (1b) | 216.85 | 223.6832 | -2.68% | 2 agree / 1 disagree | Fresh crossover | no history | clean |
| MSFT | WATCH | long since 2026-07-30 (16b) | 471.20 | 476.12 | -1.03% | 1 agree / 2 disagree | Continuation | 40% (n=9) | clean |

### Financials

| Symbol | Action | Vish's strategy | Close | Trailing stop | To stop | Families agree | Fresh/Continuation | Hit rate | Bias |
|---|---|---|---|---|---|---|---|---|---|
| JPM | SHORT | short since 2026-08-20 (1b) | 351.55 | 360.3439 | -1.58% | 3 agree / 0 disagree | Fresh crossover | 62% (n=14) | downgraded |

### Utilities

No candidates fired in this sector.

## Bias flags

- JPM: downgraded -- overconfidence: 6 consecutive wins >= 5

## Sector exposure

Information Technology: 2 candidates, 1 held.

## Holdings at a loss

No holdings supplied -- section skipped.

## Data gaps

none
`;

describe("parseSignalReport — current per-sector contract", () => {
  it("reads every sector's table and takes the sector from its heading", () => {
    const parsed = parseSignalReport(REPORT);
    expect(parsed.hasSection.signals).toBe(true);
    expect(parsed.signals).toHaveLength(3);
    expect(parsed.signals.map((s) => s.ticker).sort()).toEqual(["JPM", "MSFT", "NVDA"]);
    expect(parsed.signals.find((s) => s.ticker === "NVDA")!.sector).toBe("Information Technology");
    expect(parsed.signals.find((s) => s.ticker === "JPM")!.sector).toBe("Financials");
  });

  it("does not truncate the section at its first ### sector heading", () => {
    // `^##\s` also matches `### Financials`; if the section boundary used it,
    // only Information Technology would survive.
    const parsed = parseSignalReport(REPORT);
    expect(parsed.signals.some((s) => s.sector === "Financials")).toBe(true);
  });

  it("carries the action bucket, direction and freshness", () => {
    const parsed = parseSignalReport(REPORT);
    const nvda = parsed.signals.find((s) => s.ticker === "NVDA")!;
    expect(nvda.action).toBe("SHORT");
    expect(nvda.direction).toBe("short");
    expect(nvda.isFresh).toBe(true);

    const msft = parsed.signals.find((s) => s.ticker === "MSFT")!;
    expect(msft.action).toBe("WATCH");
    expect(msft.direction).toBe("long");
    expect(msft.isFresh).toBe(false);
  });

  it("parses the real close and the Heikin-Ashi stop as separate numbers", () => {
    const parsed = parseSignalReport(REPORT);
    const nvda = parsed.signals.find((s) => s.ticker === "NVDA")!;
    expect(nvda.close).toBeCloseTo(216.85, 2);
    expect(nvda.trailingStop).toBeCloseTo(223.6832, 4);
    expect(nvda.distancePct).toBeCloseTo(-2.68, 2);
  });

  it("strips currency and percent decoration from numeric cells", () => {
    const decorated = REPORT.replace("| 216.85 | 223.6832 | -2.68% |", "| $1,216.85 | $1,223.68 | -2.68 % |");
    const nvda = parseSignalReport(decorated).signals.find((s) => s.ticker === "NVDA")!;
    expect(nvda.close).toBeCloseTo(1216.85, 2);
    expect(nvda.trailingStop).toBeCloseTo(1223.68, 2);
  });

  it("reads an em-dash placeholder as absent, not as zero", () => {
    const missing = REPORT.replace("| 216.85 | 223.6832 |", "| — | — |");
    const nvda = parseSignalReport(missing).signals.find((s) => s.ticker === "NVDA")!;
    expect(nvda.close).toBeNull();
    expect(nvda.trailingStop).toBeNull();
  });

  it("marks a downgraded signal with its stated reason, never dropping it", () => {
    const parsed = parseSignalReport(REPORT);
    const jpm = parsed.signals.find((s) => s.ticker === "JPM")!;
    expect(jpm.verdict).toBe("downgraded");
    expect(jpm.biasReason).toMatch(/overconfidence/);
  });

  it("keeps a vetoed signal in the list with its reason", () => {
    const vetoed = REPORT.replace("JPM: downgraded", "JPM: vetoed");
    const jpm = parseSignalReport(vetoed).signals.find((s) => s.ticker === "JPM")!;
    expect(jpm).toBeDefined();
    expect(jpm.verdict).toBe("vetoed");
  });

  it("tolerates a sector heading that fired nothing", () => {
    const parsed = parseSignalReport(REPORT);
    expect(parsed.signals.some((s) => s.sector === "Utilities")).toBe(false);
    expect(parsed.signals).toHaveLength(3);
  });

  it("accepts a class share such as BRK.B or BF-B", () => {
    const classShare = REPORT.replace("| NVDA |", "| BF-B |");
    const parsed = parseSignalReport(classShare);
    expect(parsed.signals.some((s) => s.ticker === "BF-B")).toBe(true);
  });
});

describe("parseSignalReport — legacy flat-table reports", () => {
  const LEGACY = `
## Signals

| Symbol | Sector | Raw Signal | HA Signal | Fresh/Continuation | Hit Rate |
|---|---|---|---|---|---|
| AAPL | Information Technology | Long | Long | Fresh crossover | 62% (n=14) |
| TSLA | Consumer Discretionary | Short | Flat | Fresh crossover | no history |

## Bias flags

- TSLA: vetoed -- revenge_trading: sizing is 2x typical after a loss

## Data gaps

none
`;

  it("still structures a pre-per-sector report so history renders", () => {
    const parsed = parseSignalReport(LEGACY);
    expect(parsed.hasSection.signals).toBe(true);
    expect(parsed.signals).toHaveLength(2);
    const aapl = parsed.signals.find((s) => s.ticker === "AAPL")!;
    expect(aapl.sector).toBe("Information Technology");
    expect(aapl.direction).toBe("long");
    const tsla = parsed.signals.find((s) => s.ticker === "TSLA")!;
    expect(tsla.verdict).toBe("vetoed");
    expect(tsla.biasReason).toMatch(/revenge_trading/);
  });
});

describe("parseSignalReport — degraded input", () => {
  it("treats a literal 'none' Data gaps section as no gaps", () => {
    const parsed = parseSignalReport(REPORT);
    expect(parsed.hasSection.dataGaps).toBe(true);
    expect(parsed.dataGapsText).toBeNull();
  });

  it("surfaces real Data gaps text when present", () => {
    const withGaps = REPORT.replace("\nnone\n", "\nHistorical hit rate: journal API returned 503, skipped.\n");
    const parsed = parseSignalReport(withGaps);
    expect(parsed.dataGapsText).toMatch(/journal API returned 503/);
  });

  it("returns an empty signal list before any scan has produced a report", () => {
    const parsed = parseSignalReport("");
    expect(parsed.signals).toEqual([]);
    expect(parsed.hasSection.signals).toBe(false);
  });

  it("returns no rows when Calls has no table at all", () => {
    const prose = "## Calls\n\nNo signals fired today across the universe.\n\n## Bias flags\n\nnone\n";
    const parsed = parseSignalReport(prose);
    expect(parsed.hasSection.signals).toBe(true);
    expect(parsed.signals).toEqual([]);
  });
});

/**
 * The report is no longer written by the model -- `vish_scan` renders it and
 * the agent loop splices those exact bytes into the answer. So the parser is
 * pinned against the tool's real header row, not against a plausible one.
 * Source: `_render_markdown` in agent/src/plutus_ext/vish_scan.py.
 */
describe("parseSignalReport — the header row vish_scan actually renders", () => {
  const TOOL_REPORT = [
    "## Calls",
    "",
    "S&P 500 · Vish's strategy on Heikin-Ashi daily candles · settled close **2026-08-21**",
    "",
    "**503 of 503 constituents scored** (211 long / 292 short in the book) · **60 fresh flips** (12 long / 48 short) · 443 continuations",
    "",
    "### Financials",
    "",
    "2 fired · 0 long · 2 short · 72 scanned",
    "",
    "| Symbol | Action | Since | Bars | Close | HA stop | To stop | Support | Resistance |",
    "|---|---|---|---:|---:|---:|---:|---:|---:|",
    "| JPM | SHORT | 2026-08-20 | 1 | 351.55 | 361.4293 | -2.75% | 343.78 | 366.50 |",
    "| GS | SHORT | 2026-08-20 | 1 | 1001.95 | 1040.8388 | -3.74% | 1000.04 | 1030.20 |",
    "",
    "### Sectors with no fresh flips",
    "",
    "- Utilities — 31 scanned, none fired",
    "",
    "## Data gaps",
    "",
    "none",
    "",
  ].join("\n");

  it("reads every level column off the tool's own headers", () => {
    const jpm = parseSignalReport(TOOL_REPORT).signals.find((s) => s.ticker === "JPM");
    expect(jpm).toBeDefined();
    expect(jpm!.sector).toBe("Financials");
    expect(jpm!.action).toBe("SHORT");
    expect(jpm!.direction).toBe("short");
    expect(jpm!.close).toBe(351.55);
    expect(jpm!.trailingStop).toBe(361.4293);
    expect(jpm!.distancePct).toBe(-2.75);
    expect(jpm!.support).toBe(343.78);
    expect(jpm!.resistance).toBe(366.5);
  });

  it("never renders the HA stop as the strategy state", () => {
    // "HA stop" satisfies the loose /\bha\b/ state probe. Left unguarded the
    // State column printed 361.4293 -- a price where a state belongs.
    const jpm = parseSignalReport(TOOL_REPORT).signals.find((s) => s.ticker === "JPM");
    expect(jpm!.state).toBe("2026-08-20");
    expect(jpm!.state).not.toContain("361");
  });

  it("does not choke on a sector block that lists prose instead of a table", () => {
    const parsed = parseSignalReport(TOOL_REPORT);
    expect(parsed.signals.map((s) => s.ticker)).toEqual(["JPM", "GS"]);
    expect(parsed.hasSection.dataGaps).toBe(true);
  });
});

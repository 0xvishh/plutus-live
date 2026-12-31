/**
 * Best-effort structure extraction over the signal-scan playbook's markdown
 * report (agent/src/scheduled_research/playbooks/signal-scan.md).
 *
 * The backend has no structured per-signal endpoint -- the playbook's
 * `## Output` contract only guarantees a markdown report with five fixed
 * headings. The first is `## Calls`, which is NOT one table: it is one `###`
 * heading per GICS sector with a separate table under each, so the sector
 * lives in the heading rather than in a column. This module reads that
 * contract, not a schema: it locates sections by heading + table shape, not
 * by exact header strings, and cross-references `## Bias flags` prose for
 * each ticker found.
 *
 * A legacy fallback stays in place for `## Signals` -- the older flat-table
 * shape with a Sector column. Reports written before the playbook moved to
 * per-sector tables still render rather than collapsing to a raw markdown
 * dump. Nothing emits that shape any more; it exists to read history.
 *
 * This is NOT a markdown parser -- MarkdownContent (react-markdown) still
 * renders the full report; this only lifts a table-friendly summary out of
 * it. A row this cannot confidently structure is simply omitted -- the full
 * report below the fold is always the source of truth.
 */

export type BiasVerdict = "clean" | "downgraded" | "vetoed";
export type SignalDirection = "long" | "short" | "flat";
/** The playbook's five action buckets; every candidate carries exactly one. */
export type SignalAction = "BUY" | "SHORT" | "CLOSE" | "AVERAGE DOWN" | "WATCH";

export interface ParsedSignal {
  ticker: string;
  sector: string | null;
  /** Action bucket the scan classified this candidate into. */
  action: SignalAction | null;
  /** Direction the strategy is carrying, read from the state cell. */
  direction: SignalDirection | null;
  /** The strategy-state cell verbatim, e.g. "short since 2026-08-20 (1b)". */
  state: string | null;
  /** True on a fresh crossover, false on a continuation, null when unstated. */
  isFresh: boolean | null;
  freshness: string | null;
  /**
   * Real session close. The playbook requires the traded close here, never
   * the Heikin-Ashi value -- the HA series is a smoothed average that never
   * printed on any exchange.
   */
  close: number | null;
  /** Trailing stop, measured on the Heikin-Ashi series. Not an order price. */
  trailingStop: number | null;
  /** Signed distance from close to stop, in percent. */
  distancePct: number | null;
  /**
   * Nearest pivot below and above the close. Context the strategy itself
   * cannot see — it reads the close and an ATR and nothing else. A null
   * resistance means no pivot sits overhead in the window, i.e. the name is
   * at the top of its own range.
   */
  support: number | null;
  resistance: number | null;
  /** How many other signal families agree vs disagree, verbatim. */
  agreement: string | null;
  hitRate: string | null;
  verdict: BiasVerdict;
  biasReason: string | null;
}

export interface ParsedSignalReport {
  signals: ParsedSignal[];
  /** Present iff the corresponding "## <Heading>" section exists at all. */
  hasSection: {
    signals: boolean;
    biasFlags: boolean;
    sectorExposure: boolean;
    holdingsAtLoss: boolean;
    dataGaps: boolean;
  };
  dataGapsText: string | null;
}

/**
 * `signals` accepts either heading: `Calls` is the current contract, `Signals`
 * the pre-per-sector one. Order matters -- the current spelling is tried first
 * so a report carrying both never resolves to the legacy shape.
 */
const HEADING_ALIASES: Record<keyof ParsedSignalReport["hasSection"], string[]> = {
  signals: ["Calls", "Signals"],
  biasFlags: ["Bias flags"],
  sectorExposure: ["Sector exposure"],
  holdingsAtLoss: ["Holdings at a loss"],
  dataGaps: ["Data gaps"],
};

function extractSection(markdown: string, heading: string): string | null {
  const startRe = new RegExp(`^##\\s+${heading}\\s*$`, "im");
  const startMatch = startRe.exec(markdown);
  if (!startMatch) return null;
  const from = startMatch.index + startMatch[0].length;
  const rest = markdown.slice(from);
  // Stop at the next `##` heading. `###` is a sector inside this section, so
  // the pattern requires the hash run to end -- `^##\s` would also match
  // `### Financials` and truncate the section at its first sector.
  const nextHeading = /^##(?!#)\s+/m.exec(rest);
  return (nextHeading ? rest.slice(0, nextHeading.index) : rest).trim();
}

function firstSection(markdown: string, headings: string[]): string | null {
  for (const heading of headings) {
    const text = extractSection(markdown, heading);
    if (text !== null) return text;
  }
  return null;
}

function splitTableRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

const SEPARATOR_ROW = /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

function findFirstTable(section: string): { headers: string[]; rows: string[][] } | null {
  const lines = section.split("\n");
  for (let i = 0; i < lines.length - 1; i++) {
    if (!lines[i].trim().startsWith("|")) continue;
    if (!SEPARATOR_ROW.test(lines[i + 1])) continue;
    const headers = splitTableRow(lines[i]);
    const rows: string[][] = [];
    for (let j = i + 2; j < lines.length; j++) {
      if (!lines[j].trim().startsWith("|")) break;
      rows.push(splitTableRow(lines[j]));
    }
    return { headers, rows };
  }
  return null;
}

/**
 * Split a `## Calls` section into its `### <sector>` blocks.
 *
 * A sector with no candidates is named in one line under its own heading
 * rather than omitted, so a block with no table is normal and yields no rows
 * -- it must not abort the walk.
 */
function sectorBlocks(section: string): Array<{ sector: string; body: string }> {
  const blocks: Array<{ sector: string; body: string }> = [];
  const re = /^###\s+(.+?)\s*$/gm;
  const marks: Array<{ sector: string; from: number }> = [];
  let match: RegExpExecArray | null;
  while ((match = re.exec(section)) !== null) {
    marks.push({ sector: match[1].replace(/[*`]/g, "").trim(), from: match.index + match[0].length });
  }
  for (let i = 0; i < marks.length; i++) {
    const to = i + 1 < marks.length ? section.lastIndexOf("###", marks[i + 1].from) : section.length;
    blocks.push({ sector: marks[i].sector, body: section.slice(marks[i].from, to) });
  }
  return blocks;
}

function findColumn(headers: string[], patterns: RegExp[]): number {
  for (const pattern of patterns) {
    const idx = headers.findIndex((h) => pattern.test(h));
    if (idx !== -1) return idx;
  }
  return -1;
}

function cell(row: string[], idx: number): string | null {
  if (idx === -1) return null;
  const value = row[idx]?.replace(/[*`]/g, "").trim();
  return value ? value : null;
}

/**
 * Read a number out of a table cell, tolerating the currency symbols,
 * thousands separators and percent signs an agent-authored cell carries.
 * An em-dash or "n/a" placeholder is an absent value, not a zero.
 */
function numericCell(row: string[], idx: number): number | null {
  const raw = cell(row, idx);
  if (!raw) return null;
  const cleaned = raw.replace(/[^0-9.+-]/g, "");
  if (!cleaned || !/\d/.test(cleaned)) return null;
  const value = Number.parseFloat(cleaned);
  return Number.isFinite(value) ? value : null;
}

function directionOf(text: string | null): SignalDirection | null {
  if (!text) return null;
  if (/\blong\b/i.test(text)) return "long";
  if (/\bshort\b/i.test(text)) return "short";
  if (/\bflat\b/i.test(text)) return "flat";
  return null;
}

const ACTIONS: SignalAction[] = ["AVERAGE DOWN", "BUY", "SHORT", "CLOSE", "WATCH"];

function actionOf(text: string | null): SignalAction | null {
  if (!text) return null;
  const upper = text.toUpperCase();
  // "AVERAGE DOWN" is tested first: it is the only two-word bucket, and a
  // substring scan that reached "DOWN" alone would never match it.
  for (const action of ACTIONS) {
    if (upper.includes(action)) return action;
  }
  return null;
}

/**
 * Fresh crossover vs continuation. Checked negative-first: "not a fresh
 * crossover" and "continuation" both mean the run was already under way,
 * and a bare /fresh/ test reads the first as its opposite.
 */
function freshnessOf(text: string | null): boolean | null {
  if (!text) return null;
  if (/\bcontinuation\b|\bnot\s+(?:a\s+)?fresh\b/i.test(text)) return false;
  if (/\bfresh\b|\bcrossover\b|\bflip\b/i.test(text)) return true;
  return null;
}

const TICKER_RE = /^[A-Z]{1,6}([.-][A-Z])?$/;

/** Extract the markdown list/bullet lines mentioning `ticker` from a prose
 * section, so the UI can show the agent's own words as the reason. */
function biasLinesFor(section: string, ticker: string): string[] {
  const wordBoundary = new RegExp(`\\b${ticker.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`, "i");
  return section
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l.length > 0 && wordBoundary.test(l));
}

function rowsFromTable(
  table: { headers: string[]; rows: string[][] },
  sectorFromHeading: string | null,
  biasSection: string,
): ParsedSignal[] {
  const tickerCol = findColumn(table.headers, [/symbol|ticker/i]);
  const sectorCol = findColumn(table.headers, [/sector/i]);
  const actionCol = findColumn(table.headers, [/action/i]);
  // A header naming a stop is a LEVEL, never a state cell. `vish_scan` renders
  // the column "HA stop", which satisfies the loose /\bha\b/ probe below, and
  // the UI would then print a stop price where it shows the strategy's state.
  // Blanked before matching rather than reordered: the stop column is found by
  // `stopCol` a few lines down and must stay available to it.
  const stateHeaders = table.headers.map((h) => (/stop/i.test(h) ? "" : h));
  const stateCol = findColumn(stateHeaders, [/state|strategy|since|heikin|\bha\b|signal/i]);
  const freshCol = findColumn(table.headers, [/fresh|continuation/i]);
  const closeCol = findColumn(table.headers, [/close|price|last/i]);
  // `stop` before `support`: "trailing stop" and "support" both survive a
  // loose /s.../ test, and the stop column is the one a mis-hit would corrupt
  // with a level rather than a signal boundary.
  const stopCol = findColumn(table.headers, [/trailing\s*stop/i, /\bstop\b/i]);
  const distCol = findColumn(table.headers, [/distance|to stop|dist/i]);
  const supportCol = findColumn(table.headers, [/support/i]);
  const resistanceCol = findColumn(table.headers, [/resistance/i]);
  const agreeCol = findColumn(table.headers, [/agree|famil|confirm/i]);
  const hitRateCol = findColumn(table.headers, [/hit.?rate|history/i]);

  const out: ParsedSignal[] = [];
  for (const row of table.rows) {
    const tickerRaw = (tickerCol !== -1 ? row[tickerCol] : row[0])?.trim();
    if (!tickerRaw) continue;
    const ticker = tickerRaw.replace(/[*`]/g, "").toUpperCase();
    if (!TICKER_RE.test(ticker)) continue;

    const stateText = cell(row, stateCol);
    const actionText = cell(row, actionCol);
    const freshText = cell(row, freshCol);

    const matchedLines = biasSection ? biasLinesFor(biasSection, ticker) : [];
    let verdict: BiasVerdict = "clean";
    let biasReason: string | null = null;
    if (matchedLines.length > 0) {
      biasReason = matchedLines.join(" ");
      verdict = /veto/i.test(biasReason) ? "vetoed" : "downgraded";
    }

    out.push({
      ticker,
      sector: sectorFromHeading ?? cell(row, sectorCol),
      action: actionOf(actionText),
      // The action bucket carries direction too ("BUY" is a long). It is the
      // fallback when the state cell is prose the direction test cannot read.
      direction: directionOf(stateText) ?? directionOf(actionText === "BUY" ? "long" : actionText),
      state: stateText,
      isFresh: freshnessOf(freshText) ?? freshnessOf(stateText),
      freshness: freshText,
      close: numericCell(row, closeCol),
      trailingStop: numericCell(row, stopCol),
      distancePct: numericCell(row, distCol),
      support: numericCell(row, supportCol),
      resistance: numericCell(row, resistanceCol),
      agreement: cell(row, agreeCol),
      hitRate: cell(row, hitRateCol),
      verdict,
      biasReason,
    });
  }
  return out;
}

export function parseSignalReport(markdown: string): ParsedSignalReport {
  const hasSection = {
    signals: false,
    biasFlags: false,
    sectorExposure: false,
    holdingsAtLoss: false,
    dataGaps: false,
  };
  const sections: Record<string, string | null> = {};
  for (const key of Object.keys(HEADING_ALIASES) as Array<keyof typeof HEADING_ALIASES>) {
    const text = firstSection(markdown, HEADING_ALIASES[key]);
    sections[key] = text;
    hasSection[key] = text !== null;
  }

  const callsSection = sections.signals;
  const biasSection = sections.biasFlags ?? "";

  const signals: ParsedSignal[] = [];
  if (callsSection) {
    const blocks = sectorBlocks(callsSection);
    if (blocks.length > 0) {
      for (const block of blocks) {
        const table = findFirstTable(block.body);
        if (table) signals.push(...rowsFromTable(table, block.sector, biasSection));
      }
    } else {
      // Legacy flat table: sector lives in a column instead of a heading.
      const table = findFirstTable(callsSection);
      if (table) signals.push(...rowsFromTable(table, null, biasSection));
    }
  }

  const dataGapsText = sections.dataGaps && !/^none$/i.test(sections.dataGaps.trim())
    ? sections.dataGaps.trim()
    : null;

  return { signals, hasSection, dataGapsText };
}

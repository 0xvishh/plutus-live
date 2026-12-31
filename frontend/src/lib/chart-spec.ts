/**
 * Parser for the ```chart fenced block the agent emits in its answers.
 *
 * The text comes from a language model, so it is untrusted input: anything
 * that does not parse into a complete, self-consistent spec returns null and
 * the caller falls back to rendering a plain code block. A half-parsed spec
 * must never reach ECharts — mid-stream the JSON is legitimately incomplete
 * for a while, and a truncated one that happens to parse would flash a chart
 * with the wrong data.
 */

export const CHART_LANGUAGE = "chart";

export type ChartSpecType = "line" | "bar" | "area";

export interface ChartSeries {
  name: string;
  data: (number | null)[];
}

export interface ChartSpec {
  type: ChartSpecType;
  title: string;
  x: (string | number)[];
  series: ChartSeries[];
  yLabel?: string;
}

const TYPES: ChartSpecType[] = ["line", "bar", "area"];
const MAX_POINTS = 1000;
const MAX_SERIES = 8;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function parseAxis(raw: unknown): (string | number)[] | null {
  if (!Array.isArray(raw) || raw.length === 0 || raw.length > MAX_POINTS) return null;
  const out: (string | number)[] = [];
  for (const item of raw) {
    if (typeof item === "string") out.push(item);
    else if (typeof item === "number" && Number.isFinite(item)) out.push(item);
    else return null;
  }
  return out;
}

function parseSeries(raw: unknown, expected: number): ChartSeries[] | null {
  if (!Array.isArray(raw) || raw.length === 0 || raw.length > MAX_SERIES) return null;
  const out: ChartSeries[] = [];
  for (const item of raw) {
    if (!isRecord(item)) return null;
    const { name, data } = item;
    if (typeof name !== "string" || name.trim() === "") return null;
    // The length check is the whole reason this is not a bare JSON.parse: a
    // series that does not align with x is mis-plotted, not slightly wrong.
    if (!Array.isArray(data) || data.length !== expected) return null;
    const values: (number | null)[] = [];
    for (const value of data) {
      if (value === null) values.push(null);
      else if (typeof value === "number" && Number.isFinite(value)) values.push(value);
      else return null;
    }
    out.push({ name: name.trim(), data: values });
  }
  return out;
}

/** Parse a ```chart block body, or null if it is not a complete valid spec. */
export function parseChartSpec(source: string): ChartSpec | null {
  const trimmed = source.trim();
  if (!trimmed) return null;

  let raw: unknown;
  try {
    raw = JSON.parse(trimmed);
  } catch {
    return null;
  }
  if (!isRecord(raw)) return null;

  const type = raw.type;
  if (typeof type !== "string" || !TYPES.includes(type as ChartSpecType)) return null;
  const title = raw.title;
  if (typeof title !== "string" || title.trim() === "") return null;

  const x = parseAxis(raw.x);
  if (!x) return null;
  const series = parseSeries(raw.series, x.length);
  if (!series) return null;

  const yLabel = typeof raw.y_label === "string" && raw.y_label.trim() !== "" ? raw.y_label.trim() : undefined;
  return { type: type as ChartSpecType, title: title.trim(), x, series, yLabel };
}

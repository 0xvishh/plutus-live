import { render } from "@testing-library/react";
import { MarkdownContent } from "../MessageBubble";

/**
 * MarkdownChart is deliberately NOT mocked here. `echarts.init` throws when
 * its container cannot be measured — jsdom has no canvas, and in the browser a
 * chart mounted inside a collapsed panel gets a zero-size box. Either way the
 * throw used to reach `MarkdownErrorBoundary`, which replaces the WHOLE
 * rendered answer with plain text: measured on the real 2026-08-21 scan, one
 * bad chart cost 11 tables, 70 rows and every heading, and the page showed
 * bare "15 fired · 3 long · 12 short · 76 scanned" lines with no sector
 * headings above them and no tables below.
 */
const REPORT = [
  "## Calls",
  "",
  "**503 of 503 constituents scored** · **48 fresh flips**",
  "",
  "### Financials",
  "",
  "15 fired · 3 long · 12 short · 76 scanned",
  "",
  "| Symbol | Action | Close | HA stop |",
  "|---|---|---:|---:|",
  "| JPM | SHORT | 351.55 | 361.4293 |",
  "",
  "```chart",
  '{"type":"bar","title":"Fresh flips by sector","x":["Financials"],"series":[{"name":"Short","data":[12]}]}',
  "```",
  "",
  "## Data gaps",
  "",
  "none",
  "",
].join("\n");

describe("a chart that cannot render", () => {
  it("costs the chart, not the report", () => {
    const { container } = render(<MarkdownContent content={REPORT} />);

    expect(container.querySelectorAll("table")).toHaveLength(1);
    expect(container.querySelectorAll("h2")).toHaveLength(2);
    expect(container.querySelectorAll("h3")).toHaveLength(1);
    expect(container.querySelector("h3")?.textContent).toBe("Financials");
    expect(container.querySelectorAll("tbody tr")).toHaveLength(1);
    // The stop is the figure real money is traded off; it must survive.
    expect(container.textContent).toContain("361.4293");
    // And the failure is stated rather than silently swallowed.
    expect(container.textContent).toContain("Chart unavailable");
  });
});

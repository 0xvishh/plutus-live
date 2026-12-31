import { render, screen } from "@testing-library/react";
import { ValueHistoryChart } from "../ValueHistoryChart";
import type { PortfolioSnapshot } from "@/lib/api";

// No canvas in jsdom: stub the echarts instance contract (same approach as
// charts/__tests__/FactorResearchPanel.test.tsx) so init is a no-op and these
// tests assert the DOM around the chart, not its pixels.
vi.mock("@/lib/echarts", () => ({
  CHART_GROUP: "quant-charts",
  connectCharts: vi.fn(),
  echarts: {
    init: vi.fn(() => ({ setOption: vi.fn(), resize: vi.fn(), dispose: vi.fn(), group: "" })),
  },
}));

function snapshot(date: string, marketValue: number, pnl = 0): PortfolioSnapshot {
  return {
    snapshot_date: date,
    recorded_at: `${date}T16:00:00+00:00`,
    market_value: marketValue,
    unrealized_pnl: pnl,
    cash: null,
    position_count: 2,
  };
}

/** ECharts renders to <canvas>, which jsdom cannot paint. The chart's
 * presence is asserted through its labelled container, not its pixels. */
function queryChart() {
  return screen.queryByRole("img", { name: /portfolio value over time/i });
}

describe("ValueHistoryChart", () => {
  it("draws nothing and explains itself when there is no history at all", () => {
    render(<ValueHistoryChart snapshots={[]} />);

    expect(screen.getByText(/value history starts building from today/i)).toBeInTheDocument();
    expect(queryChart()).not.toBeInTheDocument();
  });

  it("refuses to draw a trend through a single point", () => {
    render(<ValueHistoryChart snapshots={[snapshot("2026-08-20", 10_000)]} />);

    expect(screen.getByText(/value history starts building from today/i)).toBeInTheDocument();
    expect(queryChart()).not.toBeInTheDocument();
  });

  it("draws the chart once a second day has been recorded", () => {
    render(
      <ValueHistoryChart
        snapshots={[snapshot("2026-08-19", 10_000, 100), snapshot("2026-08-20", 10_500, 600)]}
      />,
    );

    expect(queryChart()).toBeInTheDocument();
    expect(screen.queryByText(/starts building from today/i)).not.toBeInTheDocument();
  });

  it("shows day change as the delta between the last two snapshots", () => {
    render(
      <ValueHistoryChart
        snapshots={[snapshot("2026-08-19", 10_000, 100), snapshot("2026-08-20", 10_500, 600)]}
      />,
    );

    // +500 derived here, never sent by the backend.
    const dayChange = screen.getByTestId("value-history-day-change");
    expect(dayChange).toHaveTextContent("+$500");
    expect(dayChange.className).toContain("text-success");
    expect(dayChange.className).toContain("tabular-nums");
  });

  it("tones a losing day with the danger token", () => {
    render(
      <ValueHistoryChart
        snapshots={[snapshot("2026-08-19", 10_500, 600), snapshot("2026-08-20", 10_000, 100)]}
      />,
    );

    const dayChange = screen.getByTestId("value-history-day-change");
    expect(dayChange).toHaveTextContent("-$500");
    expect(dayChange.className).toContain("text-danger");
  });
});

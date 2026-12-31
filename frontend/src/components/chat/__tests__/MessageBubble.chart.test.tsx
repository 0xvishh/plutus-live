import { render, screen } from "@testing-library/react";
import { MarkdownContent } from "../MessageBubble";
import type { ChartSpec } from "@/lib/chart-spec";

// react-markdown is NOT mocked here: these tests exercise the real fence
// pipeline. MarkdownChart is, because ECharts needs a real canvas.
vi.mock("@/components/charts/MarkdownChart", () => ({
  MarkdownChart: ({ spec }: { spec: ChartSpec }) => (
    <div data-testid="chart" data-type={spec.type} data-series={spec.series.length}>
      {spec.title}
    </div>
  ),
}));

function fence(body: string): string {
  return "Here it is.\n\n```chart\n" + body + "\n```\n";
}

const SPEC = '{"type":"bar","title":"Sector returns","x":["Tech","Energy"],"series":[{"name":"YTD","data":[12,-3]}]}';

describe("chart fences in an answer", () => {
  it("renders a complete spec as a chart", () => {
    render(<MarkdownContent content={fence(SPEC)} />);
    const chart = screen.getByTestId("chart");
    expect(chart).toHaveAttribute("data-type", "bar");
    expect(chart).toHaveTextContent("Sector returns");
  });

  it("renders a malformed spec as a plain code block, never a chart", () => {
    const { container } = render(<MarkdownContent content={fence("{not json at all")} />);
    expect(screen.queryByTestId("chart")).toBeNull();
    expect(container.querySelector("pre")).not.toBeNull();
    expect(container.textContent).toContain("{not json at all");
  });

  it("renders a series/x length mismatch as a plain code block", () => {
    const mismatched = SPEC.replace("[12,-3]", "[12]");
    const { container } = render(<MarkdownContent content={fence(mismatched)} />);
    expect(screen.queryByTestId("chart")).toBeNull();
    expect(container.querySelector("pre")).not.toBeNull();
  });

  it("holds a placeholder while streaming instead of parsing a partial fence", () => {
    const partial = 'Here it is.\n\n```chart\n{"type":"bar","title":"Sector re';
    const { container } = render(<MarkdownContent content={partial} streaming />);
    expect(screen.queryByTestId("chart")).toBeNull();
    expect(screen.getByRole("status")).toBeInTheDocument();
    // The half-written JSON must not be dumped into the answer either.
    expect(container.textContent).not.toContain('"type":"bar"');
  });

  it("resolves the same fence to a chart once streaming ends", () => {
    const { rerender } = render(<MarkdownContent content={fence(SPEC)} streaming />);
    expect(screen.queryByTestId("chart")).toBeNull();
    rerender(<MarkdownContent content={fence(SPEC)} />);
    expect(screen.getByTestId("chart")).toBeInTheDocument();
  });

  it("leaves ordinary code fences alone", () => {
    const { container } = render(<MarkdownContent content={"```python\nprint(1)\n```\n"} />);
    expect(screen.queryByTestId("chart")).toBeNull();
    expect(container.querySelector("pre")).not.toBeNull();
    expect(container.textContent).toContain("print(1)");
  });

  it("does not turn a bare image URL into an image", () => {
    render(<MarkdownContent content="Chart: https://example.com/chart.png" />);
    expect(document.querySelector("img")).toBeNull();
  });

  it("refuses a remote markdown image, showing its alt text instead", () => {
    const { container } = render(
      <MarkdownContent content="![Q3 revenue](https://quickchart.io/chart?c=bar)" />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("Q3 revenue");
  });

  it("still renders a same-origin artifact image", () => {
    const { container } = render(<MarkdownContent content="![tearsheet](/runs/abc/tearsheet.png)" />);
    expect(container.querySelector("img")).toHaveAttribute("src", "/runs/abc/tearsheet.png");
  });
});

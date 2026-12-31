import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { OpenSignals } from "@/components/journal/OpenSignals";
import type { OpenSignal } from "@/lib/api";

function signal(over: Partial<OpenSignal> = {}): OpenSignal {
  return {
    journal_id: Math.random(),
    ticker: "AAA",
    direction: "long",
    price_at_signal: 100,
    conviction: 0.5,
    signal_date: "2026-08-20",
    horizons_settled: 0,
    horizons_total: 4,
    ...over,
  } as OpenSignal;
}

const ROWS: OpenSignal[] = [
  signal({ journal_id: 1, ticker: "NVDA", price_at_signal: 216.85, conviction: 0.65, direction: "short", signal_date: "2026-08-21" }),
  signal({ journal_id: 2, ticker: "COST", price_at_signal: 933.51, conviction: 0.55, direction: "short", signal_date: "2026-08-21" }),
  signal({ journal_id: 3, ticker: "LLY", price_at_signal: 1244.4, conviction: 0.7, direction: "long", signal_date: "2026-08-19", horizons_settled: 2 }),
];

function bodyTickers(): string[] {
  const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1);
  return rows.map((r) => within(r).getAllByRole("cell")[0].textContent ?? "");
}

describe("OpenSignals", () => {
  it("renders nothing when there is nothing awaiting settlement", () => {
    const { container } = render(<OpenSignals signals={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("defaults to newest-recorded first — the rows a reader just added", () => {
    render(<OpenSignals signals={ROWS} />);
    expect(bodyTickers()[2]).toBe("LLY"); // oldest date sinks to the bottom
  });

  it("sorts by a column when its header is clicked, and reverses on a second click", async () => {
    const user = userEvent.setup();
    render(<OpenSignals signals={ROWS} />);

    await user.click(screen.getByRole("button", { name: /called at/i }));
    expect(bodyTickers()).toEqual(["LLY", "COST", "NVDA"]); // numeric desc

    await user.click(screen.getByRole("button", { name: /called at/i }));
    expect(bodyTickers()).toEqual(["NVDA", "COST", "LLY"]); // reversed
  });

  it("marks the active column with aria-sort so the order is announced", async () => {
    const user = userEvent.setup();
    render(<OpenSignals signals={ROWS} />);
    await user.click(screen.getByRole("button", { name: /symbol/i }));
    const header = screen.getByRole("columnheader", { name: /symbol/i });
    expect(header).toHaveAttribute("aria-sort", "ascending");
    expect(screen.getByRole("columnheader", { name: /conviction/i })).toHaveAttribute("aria-sort", "none");
  });

  it("sorts Settled by progress through settlement, not by its label text", async () => {
    const user = userEvent.setup();
    render(<OpenSignals signals={ROWS} />);
    await user.click(screen.getByRole("button", { name: /settled/i }));
    // LLY is 2/4; everything else is 0/4, so it leads on a descending sort.
    expect(bodyTickers()[0]).toBe("LLY");
  });

  it("pages at 50 rows rather than scrolling forever", async () => {
    const many = Array.from({ length: 120 }, (_, i) =>
      signal({ journal_id: i, ticker: `T${String(i).padStart(3, "0")}` }),
    );
    const user = userEvent.setup();
    render(<OpenSignals signals={many} />);

    expect(bodyTickers()).toHaveLength(50);
    expect(screen.getByText("1–50 of 120")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /next/i }));
    expect(screen.getByText("51–100 of 120")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /next/i }));
    expect(bodyTickers()).toHaveLength(20);
    expect(screen.getByRole("button", { name: /next/i })).toBeDisabled();
  });

  // The sticky Symbol header sat at bg-muted/40. At 40% alpha the Direction
  // column scrolled underneath and read straight through it, so the two
  // headers rendered on top of each other.
  it("gives the pinned Symbol header an opaque background", () => {
    render(<OpenSignals signals={ROWS} />);
    const header = screen.getByRole("columnheader", { name: /symbol/i });
    expect(header.className).toMatch(/sticky/);
    expect(header.className).not.toMatch(/bg-muted\/\d/);
  });

  // Six columns cannot fit a 390px screen however they scroll, and a
  // sideways-scrolling table hides the column you are reading by.
  it("renders every row as a card as well, for phones", () => {
    const { container } = render(<OpenSignals signals={ROWS} />);
    const list = container.querySelector("ul.sm\\:hidden");
    expect(list).not.toBeNull();
    expect(list!.querySelectorAll("li")).toHaveLength(ROWS.length);
    expect(list!.textContent).toContain("NVDA");
  });

  it("keeps the desktop table off small screens", () => {
    render(<OpenSignals signals={ROWS} />);
    expect(screen.getByRole("table").parentElement!.className).toMatch(/hidden/);
  });

  it("filters rows by symbol as you type", async () => {
    const user = userEvent.setup();
    render(<OpenSignals signals={ROWS} />);
    await user.type(screen.getByRole("searchbox"), "nvd");
    expect(bodyTickers()).toEqual(["NVDA"]);
    expect(screen.getByText("1 of 3 recorded")).toBeInTheDocument();
  });

  it("says a search matched nothing rather than showing an empty table", async () => {
    const user = userEvent.setup();
    render(<OpenSignals signals={ROWS} />);
    await user.type(screen.getByRole("searchbox"), "ZZZZ");
    expect(screen.getByText(/No recorded call matches/i)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("returns to the first page when the search changes", async () => {
    const many = Array.from({ length: 120 }, (_, i) =>
      signal({ journal_id: i, ticker: `T${String(i).padStart(3, "0")}` }),
    );
    const user = userEvent.setup();
    render(<OpenSignals signals={many} />);
    await user.click(screen.getByRole("button", { name: /next/i }));
    expect(screen.getByText("51–100 of 120")).toBeInTheDocument();
    await user.type(screen.getByRole("searchbox"), "T0");
    // Page 2 of the old list is nowhere in the filtered one.
    expect(screen.getByText(/^1–/)).toBeInTheDocument();
  });

  it("hides pagination when everything fits on one page", () => {
    render(<OpenSignals signals={ROWS} />);
    expect(screen.queryByRole("button", { name: /next/i })).not.toBeInTheDocument();
  });

  it("returns to the first page when the sort changes", async () => {
    const many = Array.from({ length: 120 }, (_, i) =>
      signal({ journal_id: i, ticker: `T${String(i).padStart(3, "0")}` }),
    );
    const user = userEvent.setup();
    render(<OpenSignals signals={many} />);
    await user.click(screen.getByRole("button", { name: /next/i }));
    expect(screen.getByText("51–100 of 120")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /symbol/i }));
    // Staying on page 2 after a re-sort shows an arbitrary middle slice.
    expect(screen.getByText("1–50 of 120")).toBeInTheDocument();
  });
});

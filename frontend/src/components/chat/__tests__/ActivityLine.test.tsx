import { act, fireEvent, render, screen } from "@testing-library/react";
import { ActivityLine, formatActivityElapsed } from "../ActivityLine";
import type { AgentActivity } from "@/stores/agent";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, string | number>) => {
      const labels: Record<string, string> = {
        "agent.activity.verbs.working": "Working",
        "agent.activity.verbs.readingMarketData": "Reading the market data",
        "agent.activity.verbs.writingStrategy": "Writing the strategy",
        "agent.activity.verbs.runningBacktest": "Running the backtest",
        "agent.activity.verbs.validatingNumbers": "Double-checking the numbers",
        "agent.activity.done": "Done",
        "agent.activity.failed": "Failed",
        "agent.activity.stopped": "Stopped by you",
        "agent.activity.continue": "Continue",
        "agent.activity.reattach": "Re-attach",
      };
      if (key === "agent.activity.steps") return `${values?.count} steps`;
      if (key === "agent.activity.timeout") {
        return `Stopped waiting after ${values?.elapsed} — the run may still be finishing`;
      }
      if (key === "toolProgress.step") return `Step ${values?.step} · ${values?.tool}`;
      return labels[key] ?? key;
    },
  }),
}));

function makeActivity(overrides: Partial<AgentActivity> = {}): AgentActivity {
  return {
    attemptId: "attempt-1",
    state: "working",
    verb: "runningBacktest",
    steps: [{
      id: "tool-1",
      tool: "backtest",
      arguments: {},
      status: "running",
      timestamp: 5000,
    }],
    startedAt: 5000,
    ...overrides,
  };
}

describe("ActivityLine", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("renders the compact verb, newest step, timer and count", () => {
    vi.spyOn(Date, "now").mockReturnValue(10_000);
    render(<ActivityLine activity={makeActivity()} />);

    expect(screen.getByText(
      "Running the backtest · Run the backtest · 5s · 1 steps",
    )).toBeInTheDocument();
  });

  it("ticks only while the page is visible and freezes at endedAt", () => {
    vi.useFakeTimers();
    vi.setSystemTime(10_000);
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(false);
    const { rerender } = render(<ActivityLine activity={makeActivity()} />);

    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(screen.getByText(/6s/)).toBeInTheDocument();

    hidden.mockReturnValue(true);
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    act(() => {
      vi.setSystemTime(20_000);
      vi.advanceTimersByTime(9000);
    });
    expect(screen.getByText(/6s/)).toBeInTheDocument();

    rerender(<ActivityLine activity={makeActivity({
      state: "done",
      endedAt: 12_000,
    })} />);
    expect(screen.getByText("1 steps · 7s")).toBeInTheDocument();
  });

  it("auto-collapses 900ms after a terminal state", () => {
    vi.useFakeTimers();
    render(<ActivityLine activity={makeActivity({
      state: "done",
      endedAt: 6000,
    })} />);

    const disclosure = screen.getByRole("button");
    expect(disclosure).toHaveAttribute("aria-expanded", "true");
    act(() => vi.advanceTimersByTime(900));
    expect(disclosure).toHaveAttribute("aria-expanded", "false");
  });

  it("respects an explicit user disclosure choice across state changes", () => {
    vi.useFakeTimers();
    const { rerender } = render(<ActivityLine activity={makeActivity()} />);
    const disclosure = screen.getByRole("button");
    fireEvent.click(disclosure);
    expect(disclosure).toHaveAttribute("aria-expanded", "false");

    rerender(<ActivityLine activity={makeActivity({
      state: "done",
      endedAt: 6000,
    })} />);
    act(() => vi.advanceTimersByTime(900));
    expect(disclosure).toHaveAttribute("aria-expanded", "false");
  });

  it("renders stopped and timeout terminal affordances", () => {
    const onContinue = vi.fn();
    const onReattach = vi.fn();
    const { rerender } = render(
      <ActivityLine
        activity={makeActivity({ state: "stopped", endedAt: 8000 })}
        onContinue={onContinue}
      />,
    );
    expect(screen.getByText("Stopped by you · 1 steps · 3s")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(onContinue).toHaveBeenCalledOnce();

    rerender(
      <ActivityLine
        activity={makeActivity({ state: "timeout", endedAt: 10_000 })}
        onReattach={onReattach}
      />,
    );
    expect(screen.getByText(
      "Stopped waiting after 5s — the run may still be finishing · 1 steps",
    )).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Re-attach" }));
    expect(onReattach).toHaveBeenCalledOnce();
  });

  it("uses one elapsed format for seconds and minutes", () => {
    expect(formatActivityElapsed(59_999)).toBe("59s");
    expect(formatActivityElapsed(65_000)).toBe("1m 5s");
  });

  describe("stage mapping", () => {
    // The stage LABEL is the product semantics and is still asserted here.
    // The coloured pastel pill it used to sit in is gone: pale colour on a
    // white ground read as washed-out and broken rather than informative, so
    // the label is now plain muted text. These tests deliberately no longer
    // pin the pill's classes — only that the right verb produces the right
    // label, and that the active dot still carries its stage colour so
    // "something is running" stays legible at a glance.
    it.each([
      ["readingMarketData", "READING", "bg-stage-reading"],
      ["runningBacktest", "BACKTESTING", "bg-stage-scanning"],
      ["validatingNumbers", "VALIDATING", "bg-stage-thinking"],
      ["writingStrategy", "WRITING", "bg-stage-writing"],
    ])("maps %s to the %s label", (verb, label, dotClass) => {
      const { container } = render(
        <ActivityLine activity={makeActivity({ state: "working", verb: verb as never })} />,
      );
      expect(screen.getByText(label)).toBeInTheDocument();
      // The breathing dot is the one place stage colour survives.
      expect(container.querySelector(`.${dotClass}.trace-breathe`)).not.toBeNull();
    });

    it("labels the thinking state, and done with a check glyph", () => {
      const { container, rerender } = render(
        <ActivityLine activity={makeActivity({ state: "thinking", verb: "working" })} />,
      );
      expect(screen.getByText("THINKING")).toBeInTheDocument();

      rerender(<ActivityLine activity={makeActivity({ state: "done", endedAt: 6000 })} />);
      // The uppercase DONE pill was removed as the third restatement of
    // "finished" in one row; the check glyph is the surviving signal.
    expect(screen.queryByText("DONE")).toBeNull();
      expect(container.querySelector("svg")).not.toBeNull();
    });

    it("gives the neutral working verb no stage label at all", () => {
      render(<ActivityLine activity={makeActivity({ state: "working", verb: "working" })} />);
      expect(screen.queryByText(/^(READING|BACKTESTING|VALIDATING|WRITING|THINKING|DONE)$/)).not.toBeInTheDocument();
    });

    it("renders no pastel pill and surfaces the error text for a failed activity", () => {
      const { container } = render(
        <ActivityLine
          activity={makeActivity({
            state: "failed",
            endedAt: 9000,
            steps: [{
              id: "tool-1",
              tool: "backtest",
              arguments: {},
              status: "error",
              preview: "rate limited",
              timestamp: 5000,
            }],
          })}
        />,
      );
      // No timeline-pastel class anywhere in the row — failure stays out of
      // the pastel channel and uses the plain semantic danger dot instead.
      expect(container.querySelector('[class*="stage-"]')).toBeNull();
      expect(container.querySelector(".bg-danger")).not.toBeNull();
      expect(screen.getByText(/rate limited/)).toBeInTheDocument();
    });
  });

  describe("live reasoning stream", () => {
    const tail = "Pulling the daily closes, then annualising the 20-day realized vol.";

    it("streams the reasoning in a bounded, top-faded, transform-driven column", () => {
      const { container } = render(
        <ActivityLine activity={makeActivity()} reasoningTail={tail} />,
      );

      const text = screen.getByText(tail);
      // Secondary, never full-contrast body colour.
      expect(text).toHaveClass("text-muted-foreground");
      // The slide is a CSS transform, not a scrollTop jump per token.
      expect(text.style.transform).toMatch(/^translateY\(-\d/);
      expect(text.className).toContain("motion-safe:transition-transform");

      const viewport = text.parentElement!;
      expect(viewport).toHaveClass("overflow-hidden");
      // ~4.5 lines at 1.6 line-height, faded out at the top edge.
      expect(viewport.className).toContain("h-[7.2em]");
      expect(viewport.className).toContain("mask-image:linear-gradient(to_bottom,transparent_0%,#000_38%)");
    });

    it("drops the stream once the attempt is no longer active", () => {
      render(
        <ActivityLine
          activity={makeActivity({ state: "done", endedAt: 9000 })}
          reasoningTail={tail}
        />,
      );

      expect(screen.queryByText(tail)).toBeNull();
    });
  });
});

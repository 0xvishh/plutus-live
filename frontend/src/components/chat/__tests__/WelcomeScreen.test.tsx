import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import i18n from "../../../i18n";
import en from "../../../i18n/locales/en.json";
import { WelcomeScreen, WelcomeSuggestions } from "../WelcomeScreen";

describe("WelcomeScreen", () => {
  const onExample = vi.fn();

  beforeAll(async () => {
    i18n.addResourceBundle(
      "en",
      "translation",
      {
        welcome: {
          taskSubtitle: "What would you like to research, test, or understand today?",
          quickActions: "Quick actions",
          browseAllExamples: "Browse all examples",
          greetings: {
            morning1: "Good morning.",
            morning2: "Morning — ready when you are.",
            morning3: "Good morning. Let's get started.",
            afternoon1: "Good afternoon.",
            afternoon2: "Ready for the next question?",
            afternoon3: "What are we exploring this afternoon?",
            evening1: "Good evening.",
            evening2: "Let's make sense of the market.",
            evening3: "Ready for some focused research?",
            night1: "Still thinking?",
            night2: "Let's work through it.",
            night3: "One more idea before you wrap up?",
          },
        },
      },
      true,
      true,
    );
    await i18n.changeLanguage("en");
  });

  beforeEach(() => onExample.mockClear());

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it.each([
    [5, "Good morning."],
    [12, "Good afternoon."],
    [17, "Good evening."],
    [22, "Still thinking?"],
  ])("renders the local-hour greeting for %i:00", (hour, greeting) => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 6, 29, hour));
    vi.spyOn(Math, "random").mockReturnValue(0);

    render(<WelcomeScreen onExample={onExample} />);

    expect(screen.getByRole("heading", { name: greeting })).toBeInTheDocument();
    expect(
      screen.getByText("What would you like to research, test, or understand today?"),
    ).toBeInTheDocument();
  });

  it("hands off every quick-action prompt unchanged", async () => {
    const actions = [
      {
        // The two the operator asked for lead the row.
        label: "what should i buy today?",
        prompt: en.welcome.examples.buyTodayPrompt,
      },
      {
        label: "should i sell anything? anything to average out?",
        prompt: en.welcome.examples.sellOrAveragePrompt,
      },
      {
        label: "is this stock too expensive?",
        prompt:
          "Use the financial_rigor tool to verify Kweichow Moutai's valuation: price 1500, EPS 68.6, book value per share 180 — compute PE, PB, ROE exactly, then a three-scenario valuation (growth 12%/8%/0%, PE 22/18/14, 3 years)",
      },
      {
        label: "how risky are my options?",
        prompt:
          "Calculate option Greeks using Black-Scholes: spot=100, strike=105, risk-free rate=3%, vol=25%, expiry=90 days, analyze Delta/Gamma/Theta/Vega",
      },
      {
        label: "balance my portfolio",
        prompt:
          "Build a risk-parity portfolio with 000001.SZ, 600519.SH, 000858.SZ, backtest for the full year of 2024, and compare with equal-weighted benchmark",
      },
      {
        label: "let the committee fight about it",
        prompt:
          "[Swarm Team Mode] Use the investment_committee preset to evaluate whether to go long or short on 600519.SH given current market conditions",
      },
    ];
    const user = userEvent.setup();
    render(<WelcomeSuggestions onExample={onExample} />);

    const quickActions = screen.getByRole("group", { name: "Quick actions" });
    expect(within(quickActions).getAllByRole("button")).toHaveLength(actions.length);

    for (const [index, action] of actions.entries()) {
      await user.click(
        within(quickActions).getByRole("button", { name: action.label }),
      );
      expect(onExample).toHaveBeenNthCalledWith(index + 1, action.prompt);
    }
    expect(onExample).toHaveBeenCalledTimes(actions.length);
  });

  it("reveals eight category tabs and switches example cards from the disclosure", async () => {
    const user = userEvent.setup();
    render(<WelcomeSuggestions onExample={onExample} />);

    const trigger = screen.getByRole("button", { name: "Browse all examples" });
    const library = document.getElementById("welcome-example-library");
    expect(library).not.toBeNull();
    expect(library).toHaveAttribute("aria-hidden", "true");
    expect(
      screen.queryByRole("button", { name: /A-Share MACD Strategy/ }),
    ).not.toBeInTheDocument();

    await user.click(trigger);

    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(library).toHaveAttribute("aria-hidden", "false");
    // One category at a time: 8 tab chips, only the active category's cards.
    expect(within(library!).getAllByRole("tab")).toHaveLength(8);
    expect(within(library!).getAllByRole("button")).toHaveLength(3);
    // Keyboard users must get a visible focus ring on the example cards.
    // Asserted as intent rather than an exact class: the previous version
    // pinned `focus-visible:ring-primary/40` and broke purely because the
    // colour moved to the `--ring` token, which is a restyle, not a
    // regression. What must not change is that a ring exists and is
    // focus-visible-scoped (never plain `:focus`, which fires on mouse click).
    const cardClasses = within(library!).getAllByRole("button")[0].className;
    expect(cardClasses).toMatch(/focus-visible:ring-\d/);
    expect(cardClasses).toMatch(/focus-visible:ring-(ring|primary)/);
    expect(cardClasses).not.toMatch(/(?<!-)\bfocus:ring/);
    for (const category of [
      "A-Share Backtest",
      "Research & Analysis",
      "Value Investing",
      "AI Analyst Teams",
      "Document & Web Research",
      "Trade Journal",
      "Trading Connectors",
      "Shadow Account",
    ]) {
      expect(within(library!).getByText(category)).toBeInTheDocument();
    }

    await user.click(within(library!).getByRole("tab", { name: /Value Investing/ }));
    expect(within(library!).getByRole("tab", { name: /Value Investing/ })).toHaveAttribute("aria-selected", "true");
    expect(within(library!).getAllByRole("button")).toHaveLength(4);
    expect(
      within(library!).getByRole("button", { name: /Check if a stock is expensive/ }),
    ).toBeInTheDocument();
  });

  it("closes the example library with Escape and restores focus to its trigger", async () => {
    const user = userEvent.setup();
    render(<WelcomeSuggestions onExample={onExample} />);

    const trigger = screen.getByRole("button", { name: "Browse all examples" });
    await user.click(trigger);
    const library = document.getElementById("welcome-example-library")!;
    const firstExample = within(library).getAllByRole("button")[0];
    firstExample.focus();

    await user.keyboard("{Escape}");

    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(library).toHaveAttribute("aria-hidden", "true");
    expect(trigger).toHaveFocus();
  });

  it("does not render capability chips", () => {
    render(<WelcomeSuggestions onExample={onExample} />);

    expect(screen.queryByText("Finance Skills Library")).not.toBeInTheDocument();
    expect(screen.queryByText("Swarm Agent Teams")).not.toBeInTheDocument();
    expect(screen.queryByText("Shadow Account Backtest")).not.toBeInTheDocument();
  });
});

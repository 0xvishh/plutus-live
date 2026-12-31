import { render, screen, waitFor, within } from "@testing-library/react";
import { Portfolio } from "../Portfolio";
import type { PlutusPortfolioResponse, SectorExposureResponse } from "@/lib/api";

const apiMock = vi.hoisted(() => ({
  getPlutusPortfolio: vi.fn(),
  getPlutusSectorExposure: vi.fn(),
  getPlutusPortfolioHistory: vi.fn(),
  getIbkrCportalStatus: vi.fn(),
  saveIbkrLocalConfig: vi.fn(),
}));

// No canvas in jsdom -- the value-history chart's own behaviour is covered in
// components/portfolio/__tests__/ValueHistoryChart.test.tsx.
vi.mock("@/lib/echarts", () => ({
  CHART_GROUP: "quant-charts",
  connectCharts: vi.fn(),
  echarts: {
    init: vi.fn(() => ({ setOption: vi.fn(), resize: vi.fn(), dispose: vi.fn(), group: "" })),
  },
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, api: apiMock };
});

function emptySector(): SectorExposureResponse {
  return { ok: true, by_sector: {}, unclassified: [] };
}

describe("Portfolio page", () => {
  beforeEach(() => {
    apiMock.getPlutusPortfolio.mockReset();
    apiMock.getPlutusSectorExposure.mockReset();
    apiMock.getPlutusSectorExposure.mockResolvedValue(emptySector());
    apiMock.getPlutusPortfolioHistory.mockReset();
    apiMock.getPlutusPortfolioHistory.mockResolvedValue({ ok: true, snapshots: [] });
    apiMock.getIbkrCportalStatus.mockReset();
    apiMock.saveIbkrLocalConfig.mockReset();
    apiMock.getIbkrCportalStatus.mockResolvedValue({
      reachable: true,
      authenticated: false,
      message: "session is not authenticated",
    });
  });

  it("renders a calm not-connected state when the backend reports ok:false", async () => {
    apiMock.getPlutusPortfolio.mockResolvedValueOnce({
      ok: false,
      positions: [],
      error: "portfolio data is unavailable -- check the broker connection",
    } satisfies PlutusPortfolioResponse);

    render(<Portfolio />);

    expect(await screen.findByText(/one step left: sign in to IBKR/i)).toBeInTheDocument();
    expect(screen.getByText(/check the broker connection/)).toBeInTheDocument();
    // Not styled/announced as an application error.
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    // ...and it teaches the step that is actually outstanding: the daily login.
    expect(await screen.findByTestId("ibkr-login-steps")).toHaveTextContent(/ssh -N -L 5000/);
  });

  it("renders an honest empty state for a connected but flat account", async () => {
    apiMock.getPlutusPortfolio.mockResolvedValueOnce({
      ok: true,
      account: null,
      positions: [],
    } satisfies PlutusPortfolioResponse);

    render(<Portfolio />);

    expect(await screen.findByText("No open positions")).toBeInTheDocument();
  });

  it("colors a losing SHORT position as a gain, not a loss", async () => {
    apiMock.getPlutusPortfolio.mockResolvedValueOnce({
      ok: true,
      account: null,
      positions: [
        {
          symbol: "SPY",
          position: -10,
          avg_cost: 100,
          current_price: 90,
          unrealized_pct: 10, // backend already computed this sign-aware
          averaging_down: null,
        },
      ],
    } satisfies PlutusPortfolioResponse);

    render(<Portfolio />);

    // Both the desktop table and the mobile card render the same figure
    // (CSS, not the DOM, decides which is visible) -- scope to the table.
    const table = await screen.findByRole("table");
    const pctCell = within(table).getByText("+10.00%");
    expect(pctCell).toHaveClass("text-success");
  });

  it("shows the averaging-down card only for a losing long, not a winning long or a short", async () => {
    apiMock.getPlutusPortfolio.mockResolvedValueOnce({
      ok: true,
      account: null,
      positions: [
        {
          symbol: "LOSER",
          quantity: 10,
          avg_cost: 100,
          current_price: 90,
          unrealized_pct: -10,
          averaging_down: {
            new_avg_cost: 95,
            breakeven_move_pct_needed: 5.6,
            note: "if an equal number of shares were added (doubling this position) at the current price",
          },
        },
        {
          symbol: "WINNER",
          quantity: 10,
          avg_cost: 100,
          current_price: 110,
          unrealized_pct: 10,
          averaging_down: null,
        },
        {
          symbol: "SHORT",
          position: -10,
          avg_cost: 100,
          current_price: 90,
          unrealized_pct: 10,
          averaging_down: null,
        },
      ],
    } satisfies PlutusPortfolioResponse);

    render(<Portfolio />);

    const heading = await screen.findByText("Averaging-down analysis");
    expect(screen.getByText("Breakeven requires +5.6%")).toBeInTheDocument();

    // Every position appears in the positions table...
    const table = screen.getByRole("table");
    expect(within(table).getByText("LOSER")).toBeInTheDocument();
    expect(within(table).getByText("WINNER")).toBeInTheDocument();
    expect(within(table).getByText("SHORT")).toBeInTheDocument();

    // ...but only the losing long gets an averaging-down card.
    const panel = heading.closest("section")!;
    expect(within(panel).getByText("LOSER")).toBeInTheDocument();
    expect(within(panel).queryByText("WINNER")).not.toBeInTheDocument();
    expect(within(panel).queryByText("SHORT")).not.toBeInTheDocument();
  });

  it("omits the averaging-down section entirely when nothing qualifies", async () => {
    apiMock.getPlutusPortfolio.mockResolvedValueOnce({
      ok: true,
      account: null,
      positions: [
        { symbol: "WINNER", quantity: 10, avg_cost: 100, current_price: 110, unrealized_pct: 10, averaging_down: null },
      ],
    } satisfies PlutusPortfolioResponse);

    render(<Portfolio />);

    await waitFor(() => expect(screen.getByRole("table")).toBeInTheDocument());
    expect(within(screen.getByRole("table")).getByText("WINNER")).toBeInTheDocument();
    expect(screen.queryByText("Averaging-down analysis")).not.toBeInTheDocument();
  });

  it("renders a real error state (not the calm empty state) when the request throws", async () => {
    const { ApiError } = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
    apiMock.getPlutusPortfolio.mockRejectedValueOnce(new ApiError("HTTP 500", 500));

    render(<Portfolio />);

    const alert = await screen.findByRole("alert");
    // Copy changed to distinguish OUR backend failing from the BROKER being
    // unlinked — the old wording let a transient outage read as a problem with
    // the account. The assertion that matters is unchanged: a thrown request
    // is still a real alert, not the calm not-connected path.
    expect(alert).toHaveTextContent("Couldn't reach the portfolio service");
    expect(alert).toHaveTextContent(/your account is unaffected/i);
    // The dashed preview may sit beneath it, but it must never be mistaken for
    // data: no digits anywhere outside the alert's own error detail.
    expect(screen.getByTestId("portfolio-preview").textContent ?? "").not.toMatch(/\d/);
  });
});

import { render, screen, within } from "@testing-library/react";
import { Journal } from "../Journal";
import type { CalibrationBucket, MemoryCalibrationResponse } from "@/lib/api";

const apiMock = vi.hoisted(() => ({
  getPlutusMemoryCalibration: vi.fn(),
  getPlutusMemoryAvoidList: vi.fn(),
  getPlutusMemoryOpenSignals: vi.fn(),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, api: apiMock };
});

function emptyCurve(): MemoryCalibrationResponse {
  return { ok: true, calibration_curve: [] };
}

describe("Journal page", () => {
  beforeEach(() => {
    apiMock.getPlutusMemoryCalibration.mockReset();
    apiMock.getPlutusMemoryAvoidList.mockReset();
    apiMock.getPlutusMemoryAvoidList.mockResolvedValue({ ok: true, avoid_list: [] });
    // No pending calls by default: these cases are about the GRADED panels,
    // and an unstubbed fetch would reject and change what the page renders.
    apiMock.getPlutusMemoryOpenSignals.mockReset();
    apiMock.getPlutusMemoryOpenSignals.mockResolvedValue({ ok: true, signals: [] });
  });

  it("shows an honest empty state -- not an error, not a zero score -- for a fresh journal", async () => {
    apiMock.getPlutusMemoryCalibration.mockResolvedValue(emptyCurve());

    render(<Journal />);

    expect(await screen.findByText("No signals graded yet")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText(/0%/)).not.toBeInTheDocument();
  });

  it("renders a real error state when the memory DB errors", async () => {
    apiMock.getPlutusMemoryCalibration.mockResolvedValue({
      ok: false,
      calibration_curve: [],
      error: "memory db is corrupt",
    } satisfies MemoryCalibrationResponse);

    render(<Journal />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load the journal");
  });

  it("de-emphasizes a low-sample hit rate next to a well-evidenced one", async () => {
    const lowSampleBucket: CalibrationBucket[] = [
      { conviction_range: [0.8, 1], sample_count: 3, realized_win_rate: 1.0 },
    ];
    const highSampleBucket: CalibrationBucket[] = [
      { conviction_range: [0.8, 1], sample_count: 300, realized_win_rate: 0.55 },
    ];
    // 1d and 5d get the low-sample curve, 10d/20d get the well-evidenced one.
    apiMock.getPlutusMemoryCalibration.mockImplementation((horizon: number) =>
      Promise.resolve({
        ok: true,
        calibration_curve: horizon <= 5 ? lowSampleBucket : highSampleBucket,
      } satisfies MemoryCalibrationResponse),
    );

    render(<Journal />);

    // 1d and 5d share the 3-sample bucket, 10d and 20d share the 300-sample
    // one -- each rate string legitimately appears twice.
    const lowRates = await screen.findAllByText("100%");
    const highRates = screen.getAllByText("55%");
    expect(lowRates).toHaveLength(2);
    expect(highRates).toHaveLength(2);
    expect(screen.getAllByText("n = 3")).toHaveLength(2);
    expect(screen.getAllByText("n = 300")).toHaveLength(2);

    // The low-sample figure reads visually smaller AND lighter than the
    // well-evidenced one -- never the same weight.
    for (const el of lowRates) {
      expect(el.className).toContain("text-title-md");
      expect(el.className).toContain("text-muted-foreground");
    }
    for (const el of highRates) {
      expect(el.className).toContain("text-display-sm");
      expect(el.className).toContain("text-foreground");
    }
  });
});


describe("Journal page — calls awaiting settlement", () => {
  it("shows recorded calls before any of them has been graded", async () => {
    // 23 real recorded calls used to render as a completely empty page,
    // because every graded panel needs OUTCOMES and a signal recorded today
    // has none for at least a day.
    apiMock.getPlutusMemoryCalibration.mockResolvedValue(emptyCurve());
    apiMock.getPlutusMemoryAvoidList.mockResolvedValue({ ok: true, avoid_list: [] });
    apiMock.getPlutusMemoryOpenSignals.mockResolvedValue({
      ok: true,
      signals: [{
        journal_id: 1, ticker: "NVDA.US", setup_type: "vish_trend",
        sector: "Information Technology", direction: "short", conviction: 0.78,
        price_at_signal: 216.85, signal_date: "2026-08-20",
        horizons_settled: 0, horizons_total: 4,
      }],
    });

    render(<Journal />);

    // Scoped to the table: the panel renders each row twice — a table from
    // sm up and a card list below it, switched with CSS — and jsdom applies
    // no CSS, so an unscoped query finds both copies.
    const table = within(await screen.findByRole("table"));
    expect(table.getByText("NVDA.US")).toBeInTheDocument();
    expect(table.getByText("Short")).toBeInTheDocument();
    // And the empty state must NOT claim nothing happened.
    expect(screen.queryByText(/No signals graded yet/i)).not.toBeInTheDocument();
  });

  it("still shows the honest empty state when nothing is recorded at all", async () => {
    apiMock.getPlutusMemoryCalibration.mockResolvedValue(emptyCurve());
    apiMock.getPlutusMemoryOpenSignals.mockResolvedValue({ ok: true, signals: [] });

    render(<Journal />);

    expect(await screen.findByText(/No signals graded yet/i)).toBeInTheDocument();
  });
});

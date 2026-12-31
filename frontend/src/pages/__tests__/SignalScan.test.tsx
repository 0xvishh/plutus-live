import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { SignalScan } from "../SignalScan";
import type { MessageItem, PlaybookDetail, ScheduledRun, SessionItem } from "@/lib/api";

const apiMock = vi.hoisted(() => ({
  getScheduledPlaybook: vi.fn(),
  listScheduledRuns: vi.fn(),
  listSessions: vi.fn(),
  getSessionMessages: vi.fn(),
  createScheduledRun: vi.fn(),
  getPlutusMemoryAvoidList: vi.fn(),
  getPlutusPortfolio: vi.fn(),
  createSession: vi.fn(),
  sendMessage: vi.fn(),
  // The page subscribes to the run's live tool events while it is in flight;
  // without this the whole render throws "api.sseUrl is not a function".
  sseUrl: vi.fn((id: string) => `http://test/sessions/${id}/events`),
}));

/**
 * jsdom has no EventSource, and the page opens one for every in-flight run to
 * read live tool progress. Captured rather than merely stubbed so a test can
 * push `tool_call` events at the page the way the backend does.
 */
class FakeEventSource {
  static instances: FakeEventSource[] = [];
  listeners: Record<string, (e: MessageEvent) => void> = {};
  constructor(public url: string) {
    FakeEventSource.instances.push(this);
  }
  addEventListener(type: string, fn: (e: MessageEvent) => void) {
    this.listeners[type] = fn;
  }
  removeEventListener() {}
  close() {}
  emit(type: string, data: unknown) {
    this.listeners[type]?.({ data: JSON.stringify(data) } as MessageEvent);
  }
  static get latest() {
    return FakeEventSource.instances[FakeEventSource.instances.length - 1];
  }
}
vi.stubGlobal("EventSource", FakeEventSource);

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, api: apiMock };
});

const PLAYBOOK: PlaybookDetail = {
  slug: "signal-scan",
  name: "Signal Scan",
  description: "Daily UT Bot scan screened through a trading-psychology bias check.",
  suggested_schedule: "30 16 * * 1-5",
  suggested_timezone: "America/New_York",
  markets: ["us"],
  data_capabilities: [
    "An ATR trailing-stop trend signal on raw and Heikin-Ashi candles",
    "GICS sector classification for every candidate",
    "A trading-psychology bias check for each candidate",
  ],
  variables: { universe: "S&P 500", holdings: "(no holdings provided)" },
  body: "Scan **{{universe}}** for the UT Bot trailing-stop signal.",
};

function scanJob(overrides: Partial<ScheduledRun> = {}): ScheduledRun {
  return {
    id: "signal-scan-close",
    prompt: "# Signal scan\n\nScan **S&P 500** …",
    schedule: "30 16 * * 1-5",
    next_run_at: 1_790_000_000_000,
    status: "pending",
    created_at: 1_780_000_000_000,
    last_run_at: null,
    consecutive_failures: 0,
    last_error: null,
    failure_kind: null,
    config: { playbook: "signal-scan" },
    timezone: "America/New_York",
    ...overrides,
  };
}

function dispatchSession(jobId = "signal-scan-close", sessionId = "sess-1"): SessionItem {
  return {
    session_id: sessionId,
    title: `scheduled-research:${jobId}`,
    status: "active",
    created_at: "2026-08-20T20:30:00Z",
  };
}

// Mirrors the playbook's `## Output` contract exactly: `## Calls` with one
// `### <sector>` table each. The page used to be tested only against the older
// flat `## Signals` shape, so when the playbook moved to per-sector tables the
// suite stayed green while the page rendered nothing.
const REPORT_WITH_SIGNALS = `
## Calls

### Information Technology

| Symbol | Action | Vish's strategy | Close | Trailing stop | To stop | Support | Resistance | Fresh/Continuation | Hit Rate |
|---|---|---|---|---|---|---|---|---|---|
| AAPL | BUY | long since 2026-08-19 (2b) | 231.40 | 226.18 | +2.31% | 214.50 | 248.90 | Fresh crossover | 62% (n=14) |
| MSFT | WATCH | long since 2026-07-30 (16b) | 471.20 | 476.12 | -1.03% | 452.10 | — | Continuation | 40% (n=9) |

### Consumer Discretionary

| Symbol | Action | Vish's strategy | Close | Trailing stop | To stop | Support | Resistance | Fresh/Continuation | Hit Rate |
|---|---|---|---|---|---|---|---|---|---|
| TSLA | SHORT | short since 2026-08-20 (1b) | 402.11 | 415.66 | -3.26% | 388.00 | 431.75 | Fresh crossover | no history |

## Bias flags

- TSLA: vetoed -- revenge_trading: sizing is 2x typical after a loss
- MSFT: downgraded -- overconfidence: 6 consecutive wins >= 5

## Sector exposure

Information Technology: 2 candidates, 1 held.

## Holdings at a loss

No holdings supplied -- section skipped.

## Data gaps

none
`;

function assistantMessage(content: string, status = "completed"): MessageItem {
  return {
    message_id: "m1",
    session_id: "sess-1",
    role: "assistant",
    content,
    created_at: "2026-08-20T20:31:00Z",
    metadata: { status },
  };
}

/** The page's happy path: one registered job whose dispatch session has a report. */
function withCompletedScan(report = REPORT_WITH_SIGNALS) {
  apiMock.listScheduledRuns.mockResolvedValue([scanJob()]);
  apiMock.listSessions.mockResolvedValue([dispatchSession()]);
  apiMock.getSessionMessages.mockResolvedValue([assistantMessage(report)]);
}

/**
 * Scope a query to one sector's desktop table.
 *
 * `ScanResults` renders each sector twice — a table for >=sm and a card list
 * below it — switched with CSS, the same split `PositionsTable` uses. jsdom
 * applies no CSS, so both are in the document and a bare `getByText` finds
 * two of everything. Querying inside the named table is how the Portfolio
 * tests handle the same shape.
 */
async function sectorTable(name: string): Promise<HTMLElement> {
  return await screen.findByRole("table", { name: `${name} calls` });
}

function renderPage() {
  return render(
    <MemoryRouter>
      <SignalScan />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  apiMock.getScheduledPlaybook.mockResolvedValue(PLAYBOOK);
  apiMock.listScheduledRuns.mockResolvedValue([]);
  apiMock.listSessions.mockResolvedValue([]);
  apiMock.getSessionMessages.mockResolvedValue([]);
  apiMock.getPlutusMemoryAvoidList.mockResolvedValue({ ok: true, avoid_list: [] });
  apiMock.getPlutusPortfolio.mockResolvedValue({ ok: true, positions: [] });
});

describe("SignalScan page", () => {
  it("reads the latest scheduled run's output instead of sending a chat message", async () => {
    withCompletedScan();
    renderPage();

    expect(within(await sectorTable("Information Technology")).getByText("AAPL")).toBeInTheDocument();
    expect(apiMock.getSessionMessages).toHaveBeenCalledWith("sess-1");
    // The whole point of the rework: the page never impersonates the operator.
    expect(apiMock.createSession).not.toHaveBeenCalled();
    expect(apiMock.sendMessage).not.toHaveBeenCalled();
  });

  it("picks the newest dispatch session across the open and close jobs", async () => {
    apiMock.listScheduledRuns.mockResolvedValue([
      scanJob({ id: "signal-scan-open" }),
      scanJob({ id: "signal-scan-close" }),
    ]);
    apiMock.listSessions.mockResolvedValue([
      { ...dispatchSession("signal-scan-open", "older"), created_at: "2026-08-20T13:00:00Z" },
      { ...dispatchSession("signal-scan-close", "newer"), created_at: "2026-08-20T20:30:00Z" },
      { session_id: "unrelated", title: "AAPL chat", created_at: "2026-08-20T21:00:00Z" },
    ]);
    apiMock.getSessionMessages.mockResolvedValue([assistantMessage(REPORT_WITH_SIGNALS)]);
    renderPage();

    expect(within(await sectorTable("Information Technology")).getByText("AAPL")).toBeInTheDocument();
    expect(apiMock.getSessionMessages).toHaveBeenCalledWith("newer");
  });

  it("teaches how to schedule a scan when no job is registered", async () => {
    renderPage();

    expect(await screen.findByText("No scan is scheduled")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /run now/i })).toBeDisabled();
  });

  it("shows the next scheduled run when a job exists but has never fired", async () => {
    apiMock.listScheduledRuns.mockResolvedValue([scanJob()]);
    renderPage();

    expect(await screen.findByText("No scan has run yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /run now/i })).toBeEnabled();
  });

  it("'Run now' re-arms the scheduled job rather than pasting the playbook into chat", async () => {
    apiMock.listScheduledRuns.mockResolvedValue([scanJob()]);
    apiMock.createScheduledRun.mockResolvedValue(scanJob());
    renderPage();

    const button = await screen.findByRole("button", { name: /run now/i });
    button.click();

    await waitFor(() =>
      expect(apiMock.createScheduledRun).toHaveBeenCalledWith(
        expect.objectContaining({
          id: "signal-scan-close",
          schedule: "30 16 * * 1-5",
          timezone: "America/New_York",
          next_run_at: expect.any(Number),
        }),
      ),
    );
    expect(apiMock.sendMessage).not.toHaveBeenCalled();
    expect(await screen.findByText(/Queued — waiting for the scheduler/)).toBeInTheDocument();
  });

  it("shows the run as in flight while the dispatch session has no reply yet", async () => {
    apiMock.listScheduledRuns.mockResolvedValue([scanJob({ status: "running" })]);
    apiMock.listSessions.mockResolvedValue([dispatchSession()]);
    apiMock.getSessionMessages.mockResolvedValue([
      { message_id: "u1", session_id: "sess-1", role: "user", content: "# Signal scan", created_at: "2026-08-20T20:30:00Z" },
    ]);
    renderPage();

    expect(await screen.findByText("Running the scan")).toBeInTheDocument();
    expect(screen.getByText(/GICS sector classification/i)).toBeInTheDocument();
    // The page must be LISTENING, not just polling: session messages carry a
    // tool trail only on the final reply, so without the stream the checklist
    // sits at 0/6 for the whole run and then jumps to 6/6.
    expect(apiMock.sseUrl).toHaveBeenCalledWith("sess-1", { replay: "active" });
  });

  it("ticks a checklist row when the run's live stream reports that tool", async () => {
    apiMock.listScheduledRuns.mockResolvedValue([scanJob({ status: "running" })]);
    apiMock.listSessions.mockResolvedValue([dispatchSession()]);
    apiMock.getSessionMessages.mockResolvedValue([
      { message_id: "u1", session_id: "sess-1", role: "user", content: "# Signal scan", created_at: "2026-08-20T20:30:00Z" },
    ]);
    renderPage();
    await screen.findByText("Running the scan");

    expect(screen.getByText(/0 of 3 tasks completed/)).toBeInTheDocument();

    await act(async () => {
      FakeEventSource.latest.emit("tool_call", { tool: "sector_exposure" });
    });

    await waitFor(() =>
      expect(screen.getByText(/1 of 3 tasks completed/)).toBeInTheDocument(),
    );
  });

  it("surfaces a failed scheduled run instead of rendering it as a result", async () => {
    apiMock.listScheduledRuns.mockResolvedValue([scanJob()]);
    apiMock.listSessions.mockResolvedValue([dispatchSession()]);
    apiMock.getSessionMessages.mockResolvedValue([
      assistantMessage("provider returned 503", "failed"),
    ]);
    renderPage();

    expect(await screen.findByText(/The last scan failed: provider returned 503/)).toBeInTheDocument();
  });

  it("groups calls under their GICS sector heading", async () => {
    withCompletedScan();
    renderPage();

    expect(await screen.findByRole("heading", { name: "Information Technology" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Consumer Discretionary" })).toBeInTheDocument();
  });

  it("renders the real close beside the Heikin-Ashi stop, and labels which is which", async () => {
    withCompletedScan();
    renderPage();

    // The traded close and the smoothed stop are different numbers and must
    // both reach the screen — quoting the HA value as the price is the
    // failure this column split exists to prevent.
    const it_ = within(await sectorTable("Information Technology"));
    expect(it_.getByText("231.40")).toBeInTheDocument();
    expect(it_.getByText("226.18")).toBeInTheDocument();
    expect(it_.getByText("+2.31%")).toBeInTheDocument();
    // The legend must keep saying the HA level is not a tradeable price —
    // that caveat is the whole reason the two columns are separate.
    expect(screen.getByText(/never traded — not an order price/i)).toBeInTheDocument();
  });

  it("shows the action bucket the scan assigned each candidate", async () => {
    withCompletedScan();
    renderPage();

    const it_ = within(await sectorTable("Information Technology"));
    expect(it_.getByText("BUY")).toBeInTheDocument();
    expect(it_.getByText("WATCH")).toBeInTheDocument();
    expect(within(await sectorTable("Consumer Discretionary")).getByText("SHORT")).toBeInTheDocument();
  });

  it("carries one action per row — Ask Vish, not a separate Chart button", async () => {
    withCompletedScan();
    renderPage();

    const it_ = within(await sectorTable("Information Technology"));
    // Both old buttons called openTickerChat; the row now has a single door.
    expect(it_.getByRole("button", { name: /ask vish about aapl/i })).toBeInTheDocument();
    expect(it_.queryByRole("button", { name: /chart/i })).not.toBeInTheDocument();
  });

  it("strips the agent's bullet, ticker and verdict prefix off a bias reason", async () => {
    withCompletedScan();
    renderPage();

    const it_ = within(await sectorTable("Information Technology"));
    // The raw line is "- MSFT: downgraded -- overconfidence: 6 consecutive
    // wins >= 5". Ticker and verdict are already the row and the badge, so
    // the cell shows only what they do not say.
    expect(it_.getByText("overconfidence: 6 consecutive wins >= 5")).toBeInTheDocument();
    expect(it_.queryByText(/^- MSFT: downgraded/)).not.toBeInTheDocument();
  });

  it("marks a fresh flip and a continuation differently", async () => {
    withCompletedScan();
    renderPage();

    const it_ = within(await sectorTable("Information Technology"));
    expect(it_.getByText("fresh flip on this bar")).toBeInTheDocument();
    expect(it_.getByText(/continuation of a run already under way/i)).toBeInTheDocument();
  });

  it("filters the calls to buys or shorts", async () => {
    withCompletedScan();
    renderPage();
    const user = userEvent.setup();

    // Fixture: AAPL BUY + MSFT WATCH (both long) in IT, TSLA SHORT in CD.
    await user.click(await screen.findByRole("button", { name: /^Buys,/ }));
    expect(screen.getByRole("heading", { name: "Information Technology" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Consumer Discretionary" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Shorts,/ }));
    expect(screen.getByRole("heading", { name: "Consumer Discretionary" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Information Technology" })).not.toBeInTheDocument();
  });

  it("carries the count on each side so an empty side is visibly empty", async () => {
    withCompletedScan();
    renderPage();
    // 2 long (AAPL, MSFT) and 1 short (TSLA) out of 3 fired.
    expect(await screen.findByRole("button", { name: "All, 3" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Buys, 2" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Shorts, 1" })).toBeInTheDocument();
  });

  it("searches the calls by symbol", async () => {
    withCompletedScan();
    renderPage();
    const user = userEvent.setup();

    await user.type(await screen.findByRole("searchbox"), "tsla");
    expect(screen.getByRole("heading", { name: "Consumer Discretionary" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Information Technology" })).not.toBeInTheDocument();
  });

  it("distinguishes an empty filter from a scan that fired nothing", async () => {
    withCompletedScan();
    renderPage();
    const user = userEvent.setup();

    await user.type(await screen.findByRole("searchbox"), "ZZZZ");
    expect(screen.getByText("No call matches this filter.")).toBeInTheDocument();
    // "No signals fired" is a claim about the SCAN, not about the filter.
    expect(screen.queryByText(/No signals fired in this run/i)).not.toBeInTheDocument();
  });

  it("shows a vetoed signal visibly suppressed with its reason stated, never hidden", async () => {
    withCompletedScan();
    renderPage();

    const cd = within(await sectorTable("Consumer Discretionary"));
    const tsla = cd.getByText("TSLA");
    expect(cd.getByText("Vetoed")).toBeInTheDocument();
    expect(cd.getByText(/revenge_trading/i)).toBeInTheDocument();

    // Dimmed, not removed. The exact opacity step is a styling choice; that
    // the row is still in the document carrying a suppression class is the
    // guarantee — a vetoed signal is never silently dropped.
    const suppressedRow = tsla.closest('[class*="opacity-"]');
    expect(suppressedRow).not.toBeNull();
    expect(suppressedRow).toHaveTextContent("TSLA");
  });

  it("shows a downgraded signal with its warning reason", async () => {
    withCompletedScan();
    renderPage();

    const it_ = within(await sectorTable("Information Technology"));
    expect(it_.getByText("MSFT")).toBeInTheDocument();
    expect(it_.getByText("Downgraded")).toBeInTheDocument();
    expect(it_.getByText(/overconfidence/i)).toBeInTheDocument();
  });
});

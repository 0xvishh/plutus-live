import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { Activity, CalendarClock, Loader2 } from "@/lib/icons";
import {
  api,
  ApiError,
  type AvoidListEntry,
  type MessageItem,
  type PlaybookDetail,
  type ScheduledRun,
  type SessionItem,
} from "@/lib/api";
import { PlanPanel, PlanMeta } from "@/components/signals/PlanPanel";
import { MemoryStrip } from "@/components/signals/MemoryStrip";
import { ScanResults } from "@/components/signals/ScanResults";
import { stageStatuses, toolsSeen } from "@/lib/scanProgress";
import { parseSignalReport } from "@/components/signals/parseSignalReport";
import {
  SCHEDULED_SESSION_PREFIX,
  latestScanSession,
  nextDueJob,
  selectPlaybookJobs,
} from "@/components/signals/scheduledScan";
import { TodoList, type TodoItem } from "@/components/agents/todo-list";
import { PageHeader, PageShell } from "@/components/common/PageHeader";
import { useSSE } from "@/hooks/useSSE";

const PLAYBOOK_SLUG = "signal-scan";
/** Poll cadence while a run is in flight vs. idle-watching for the next one. */
const ACTIVE_POLL_MS = 2_500;
const IDLE_POLL_MS = 30_000;
/**
 * How long a queued run may sit undispatched before the page says so. The
 * executor ticks well inside this; a longer silence means the scheduler is not
 * running, which is a fact worth surfacing rather than spinning forever.
 */
const DISPATCH_STALL_MS = 180_000;
// ponytail: fixed lookback for the avoid-list/hit-rate strip; promote to a
// user setting if the operator ever wants a different horizon than 30 days.
const AVOID_LIST_HORIZON_DAYS = 30;

function lastAssistantMessage(messages: MessageItem[]): MessageItem | null {
  for (let i = messages.length - 1; i >= 0; i--) {
    if (messages[i].role === "assistant") return messages[i];
  }
  return null;
}

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : err instanceof Error ? err.message : fallback;
}

function formatWhen(epochMs: number): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(epochMs));
}

function formatWhenIso(iso: string): string | null {
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? formatWhen(ms) : null;
}

interface ScanState {
  session: SessionItem | null;
  report: string | null;
  reportAt: string | null;
  /** A dispatch exists but its assistant reply has not landed yet. */
  inFlight: boolean;
  failure: string | null;
  /** Stage tools observed in this run's transcript so far. */
  toolsSeen: Set<string>;
}

const EMPTY_SCAN: ScanState = { session: null, report: null, reportAt: null, inFlight: false, failure: null, toolsSeen: new Set<string>() };

export function SignalScan() {
  const navigate = useNavigate();

  const [playbook, setPlaybook] = useState<PlaybookDetail | null>(null);
  const [playbookError, setPlaybookError] = useState<string | null>(null);

  const [jobs, setJobs] = useState<ScheduledRun[] | null>(null);
  const [scan, setScan] = useState<ScanState>(EMPTY_SCAN);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [queuedAt, setQueuedAt] = useState<number | null>(null);
  const [triggerError, setTriggerError] = useState<string | null>(null);
  const [stalled, setStalled] = useState(false);

  const [avoidList, setAvoidList] = useState<AvoidListEntry[] | null>(null);
  const [avoidListError, setAvoidListError] = useState<string | null>(null);
  const [heldTickers, setHeldTickers] = useState<ReadonlySet<string>>(new Set());

  /**
   * Tool names seen on the live event stream for the run in flight.
   *
   * The stored session messages only carry a tool trail on the FINAL assistant
   * reply, so polling them gives no mid-run signal at all: the checklist sat at
   * 0/6 for the whole nine-minute scan and then jumped to 6/6. The tool events
   * were always there, on the session's SSE stream -- this page just never
   * listened. `replay: "active"` means a page opened mid-run catches up on the
   * calls it missed rather than starting blind.
   */
  const [liveTools, setLiveTools] = useState<ReadonlySet<string>>(new Set());
  const { connect, disconnect } = useSSE();

  // The session id in view when "Run now" was pressed. A queued run is
  // considered dispatched once a *different* (newer) session appears, so a
  // stale report from the previous scan is never mistaken for the new one.
  const sessionBeforeTrigger = useRef<string | null>(null);

  // --- Static reference data ---------------------------------------------

  useEffect(() => {
    api.getScheduledPlaybook(PLAYBOOK_SLUG)
      .then(setPlaybook)
      .catch((err) => setPlaybookError(errorMessage(err, "Could not load the scan plan.")));
  }, []);

  useEffect(() => {
    api.getPlutusMemoryAvoidList(AVOID_LIST_HORIZON_DAYS)
      .then((res) => {
        if (res.ok) setAvoidList(res.avoid_list);
        else setAvoidListError(res.error || "avoid-list unavailable");
      })
      .catch((err) => setAvoidListError(errorMessage(err, "avoid-list unavailable")));
  }, []);

  useEffect(() => {
    api.getPlutusPortfolio()
      .then((res) => {
        if (!res.ok) return;
        const tickers = res.positions
          .map((p) => (typeof p.symbol === "string" ? p.symbol.toUpperCase() : null))
          .filter((t): t is string => Boolean(t));
        setHeldTickers(new Set(tickers));
      })
      .catch(() => { /* disconnected/uncredentialed broker — cards just skip the "Held" tag */ });
  }, []);

  // --- Read the latest scheduled scan -------------------------------------

  const loadLatestScan = useCallback(async () => {
    const runs = await api.listScheduledRuns();
    const playbookJobs = selectPlaybookJobs(runs, PLAYBOOK_SLUG);
    setJobs(playbookJobs);
    if (playbookJobs.length === 0) {
      setScan(EMPTY_SCAN);
      return;
    }

    const sessions = await api.listSessions(SCHEDULED_SESSION_PREFIX);
    const session = latestScanSession(sessions, playbookJobs.map((job) => job.id));
    if (!session) {
      setScan(EMPTY_SCAN);
      return;
    }

    const messages = await api.getSessionMessages(session.session_id);
    const assistant = lastAssistantMessage(messages);
    const failed = assistant?.metadata?.status === "failed";
    setScan({
      session,
      report: failed ? null : assistant?.content?.trim() || null,
      reportAt: assistant?.created_at ?? null,
      inFlight: !assistant,
      failure: failed ? assistant?.content?.trim() || "The scan failed." : null,
      // The transcript already says which stages have actually run; the
      // checklist used to throw that away and sit at 0/6 until the report.
      toolsSeen: toolsSeen(messages),
    });
  }, []);

  const refresh = useCallback(async () => {
    try {
      await loadLatestScan();
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err, "Could not read the latest scan."));
    } finally {
      setLoaded(true);
    }
  }, [loadLatestScan]);

  // Clear the queued flag once the dispatch this page is waiting for lands.
  useEffect(() => {
    if (queuedAt === null) return;
    if (scan.session && scan.session.session_id !== sessionBeforeTrigger.current) {
      setQueuedAt(null);
      setStalled(false);
    }
  }, [scan.session, queuedAt]);

  const liveSessionId = scan.inFlight ? scan.session?.session_id ?? null : null;
  useEffect(() => {
    if (!liveSessionId) {
      // Tools from a finished run must not leak into the next one's checklist.
      setLiveTools(new Set());
      return;
    }
    const note = (d: Record<string, unknown>) => {
      const tool = String(d.tool || "");
      if (!tool) return;
      setLiveTools((prev) => (prev.has(tool) ? prev : new Set(prev).add(tool)));
    };
    connect(api.sseUrl(liveSessionId, { replay: "active" }), {
      tool_call: note,
      tool_result: note,
    });
    return () => disconnect();
  }, [liveSessionId, connect, disconnect]);

  const dueJob = useMemo(() => nextDueJob(jobs ?? []), [jobs]);
  const jobRunning = jobs?.some((job) => job.status === "running") ?? false;
  const waiting = queuedAt !== null || jobRunning || scan.inFlight;

  useEffect(() => {
    let cancelled = false;
    const tick = () => { if (!cancelled) void refresh(); };
    tick();
    const interval = setInterval(tick, waiting ? ACTIVE_POLL_MS : IDLE_POLL_MS);
    return () => { cancelled = true; clearInterval(interval); };
  }, [refresh, waiting]);

  // A queued run that never gets dispatched is a broken scheduler, not a slow
  // one — say so instead of spinning indefinitely.
  useEffect(() => {
    if (queuedAt === null) { setStalled(false); return; }
    const timer = setTimeout(() => setStalled(true), Math.max(0, queuedAt + DISPATCH_STALL_MS - Date.now()));
    return () => clearTimeout(timer);
  }, [queuedAt]);

  // --- Derived ---------------------------------------------------------

  const parsed = useMemo(() => parseSignalReport(scan.report ?? ""), [scan.report]);

  const avoidTickers = useMemo(() => new Set((avoidList ?? []).map((e) => e.ticker.toUpperCase())), [avoidList]);

  // Genuine progress, still not decoration -- but the evidence exists now. A
  // stage is complete when the tool that performs it has actually appeared in
  // the run's transcript, so the checklist advances because work happened,
  // never on a timer.
  const todoItems: TodoItem[] = useMemo(() => {
    const capabilities = playbook?.data_capabilities ?? [];
    // Both sources: the live stream carries the run in flight, the transcript
    // carries a run whose reply has already landed (and a reload's history).
    const seen = new Set([...scan.toolsSeen, ...liveTools]);
    const statuses = stageStatuses(capabilities, seen, Boolean(scan.report));
    return capabilities.map((capability, index) => ({
      id: `cap-${index}`,
      title: capability,
      status: statuses[index],
    }));
  }, [playbook, scan.toolsSeen, liveTools, scan.report]);

  const trackHitRateStats = useMemo(() => {
    const rates: number[] = [];
    for (const signal of parsed.signals) {
      const match = signal.hitRate ? /^(\d+(?:\.\d+)?)\s*%/.exec(signal.hitRate) : null;
      if (match) rates.push(Number(match[1]) / 100);
    }
    if (rates.length === 0) return { trackedSetupCount: 0, avgHitRate: null as number | null };
    return { trackedSetupCount: rates.length, avgHitRate: rates.reduce((a, b) => a + b, 0) / rates.length };
  }, [parsed.signals]);

  // --- Actions -------------------------------------------------------------

  /**
   * Trigger the scheduled job, not a chat turn.
   *
   * The backend has no run-now endpoint, but `POST /scheduled-runs` is an
   * upsert keyed on id: re-posting the job with `next_run_at: now` makes the
   * executor dispatch it on its next tick, through the very same path the
   * 09:00 and 16:30 runs take. The result therefore lands in the same
   * `scheduled-research:{id}` session this page already reads, and the job's
   * own cadence is untouched (the executor recomputes the next fire after).
   */
  async function runNow() {
    if (!dueJob) return;
    setTriggerError(null);
    sessionBeforeTrigger.current = scan.session?.session_id ?? null;
    try {
      await api.createScheduledRun({
        id: dueJob.id,
        prompt: dueJob.prompt,
        schedule: dueJob.schedule,
        timezone: dueJob.timezone,
        config: dueJob.config,
        next_run_at: Date.now(),
      });
      setQueuedAt(Date.now());
      void refresh();
    } catch (err) {
      setTriggerError(errorMessage(err, "Could not queue the scan."));
    }
  }

  async function openTickerChat(ticker: string, prompt: string) {
    try {
      const session = await api.createSession(`${ticker} — Signal Scan`);
      await api.sendMessage(session.session_id, prompt);
      navigate(`/agent?session=${session.session_id}`);
    } catch (err) {
      toast.error(errorMessage(err, "Could not open Agent."));
    }
  }

  const openInAgent = (ticker: string) =>
    void openTickerChat(
      ticker,
      `From today's signal scan, tell me about ${ticker} — what fired, its sector, and anything else worth knowing. Research only, not a trade instruction.`,
    );
  const noJobRegistered = jobs !== null && jobs.length === 0;
  const showEmptyState = loaded && !waiting && !scan.report && !scan.failure && !noJobRegistered;

  return (
    <PageShell>
      <PageHeader
        title={playbook?.name || "Signal Scan"}
        description={
          playbook?.description ||
          // Heikin-Ashi is the analysis surface, not one of two variants —
          // the older copy advertised "raw and Heikin-Ashi", a contract the
          // scan no longer has.
          "S&P 500, run through Vish's strategy and screened for bias."
        }
        actions={
          <PlanPanel
            playbook={playbook}
            playbookError={playbookError}
            running={waiting}
            queued={queuedAt !== null && !scan.inFlight && !jobRunning}
            canRun={Boolean(dueJob)}
            onRun={() => void runNow()}
          />
        }
        meta={
          <PlanMeta
            playbook={playbook}
            nextScheduledLabel={dueJob ? formatWhen(dueJob.next_run_at) : null}
            lastRunLabel={
              scan.reportAt
                ? formatWhenIso(scan.reportAt)
                : dueJob?.last_run_at
                  ? formatWhen(dueJob.last_run_at)
                  : null
            }
          />
        }
      />

      {playbookError ? (
        <p className="rounded-lg bg-black/[0.02] px-3 py-2 text-sm text-danger">{playbookError}</p>
      ) : null}

      {loadError ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-black/[0.02] px-4 py-3 text-sm">
          <span className="text-danger">{loadError}</span>
          <button
            type="button"
            onClick={() => void refresh()}
            className="min-h-11 shrink-0 rounded-md px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-black/[0.05] sm:min-h-0 sm:py-1"
          >
            Retry
          </button>
        </div>
      ) : null}

      {triggerError ? (
        <p role="alert" className="rounded-lg bg-black/[0.02] px-3 py-2 text-sm text-danger">{triggerError}</p>
      ) : null}

      {stalled ? (
        <p className="rounded-lg bg-black/[0.02] px-3 py-2 text-sm text-warning">
          The run is queued but the scheduler has not picked it up. Scheduled research only fires when the
          agent is running with its scheduler enabled.
        </p>
      ) : null}

      {waiting ? (
        <TodoList
          items={todoItems}
          title={queuedAt !== null && !scan.inFlight ? "Queued — waiting for the scheduler" : "Running the scan"}
          defaultOpen
          collapseOnComplete={false}
        />
      ) : null}

      {scan.failure ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-black/[0.02] px-4 py-3 text-sm">
          <span className="min-w-0 break-words text-danger">The last scan failed: {scan.failure}</span>
          {dueJob ? (
            <button
              type="button"
              onClick={() => void runNow()}
              className="min-h-11 shrink-0 rounded-md px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-black/[0.05] sm:min-h-0 sm:py-1"
            >
              Run again
            </button>
          ) : null}
        </div>
      ) : null}

      <MemoryStrip
        avoidList={avoidList}
        avoidListError={avoidListError}
        trackedSetupCount={trackHitRateStats.trackedSetupCount}
        avgHitRate={trackHitRateStats.avgHitRate}
      />

      {!loaded ? (
        <div className="flex items-center justify-center gap-2 py-16 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          Loading…
        </div>
      ) : noJobRegistered ? (
        <div className="flex flex-col items-center gap-2 rounded-xl bg-black/[0.02] px-6 py-16 text-center">
          <CalendarClock className="h-6 w-6 text-muted-foreground" aria-hidden="true" />
          <p className="text-sm font-medium text-foreground">No scan is scheduled</p>
          <p className="max-w-sm text-sm text-muted-foreground">
            This page reads the results of the scheduled Signal Scan. Add it from the Scheduled page to start
            getting a scan at the open and the close.
          </p>
          <button
            type="button"
            onClick={() => navigate("/scheduled")}
            className="mt-2 inline-flex min-h-11 items-center rounded-lg bg-foreground px-3.5 text-sm font-medium text-background transition-opacity hover:opacity-90 active:scale-[0.97]"
          >
            Open Scheduled
          </button>
        </div>
      ) : showEmptyState ? (
        <div className="flex flex-col items-center gap-2 rounded-xl bg-black/[0.02] px-6 py-16 text-center">
          <Activity className="h-6 w-6 text-muted-foreground" aria-hidden="true" />
          <p className="text-sm font-medium text-foreground">No scan has run yet</p>
          <p className="max-w-sm text-sm text-muted-foreground">
            {dueJob
              ? `The next scheduled scan runs ${formatWhen(dueJob.next_run_at)}. "Run now" fires that same job immediately.`
              : "Waiting for the next scheduled run."}
          </p>
        </div>
      ) : scan.report ? (
        <ScanResults
          reportMarkdown={scan.report}
          parsed={parsed}
          runLabel={scan.reportAt ? formatWhenIso(scan.reportAt) : null}
          heldTickers={heldTickers}
          avoidTickers={avoidTickers}
          onAgent={openInAgent}
        />
      ) : null}
    </PageShell>
  );
}

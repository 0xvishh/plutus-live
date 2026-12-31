import { CalendarClock, Play } from "@/lib/icons";
import { Skeleton } from "@/components/ui/skeleton";
import type { PlaybookDetail } from "@/lib/api";

export interface PlanPanelProps {
  playbook: PlaybookDetail | null;
  playbookError: string | null;
  /** A run is queued or in flight — the control is busy either way. */
  running: boolean;
  /** Queued but not yet dispatched by the scheduler. */
  queued?: boolean;
  /** False when no scheduled job exists to fire. */
  canRun?: boolean;
  onRun: () => void;
}

export interface PlanMetaProps {
  playbook: PlaybookDetail | null;
  nextScheduledLabel: string | null;
  lastRunLabel: string | null;
}

/**
 * Page-level run control for SignalScan's PageHeader actions slot.
 *
 * "Run now" fires the *scheduled job*; it does not compose a chat message. The
 * label says "now" rather than "scan" because the run is queued for the
 * scheduler's next tick, not started in-process.
 */
export function PlanPanel({ playbook, playbookError, running, queued, canRun = true, onRun }: PlanPanelProps) {

  if (!playbook && !playbookError) {
    return <Skeleton className="h-11 w-40 sm:h-9" />;
  }
  if (!playbook) return null;

  return (
    <button
      type="button"
      onClick={onRun}
      disabled={running || !canRun}
      title={canRun ? undefined : "No scheduled Signal Scan to run — add one from the Scheduled page."}
      className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-foreground px-3.5 text-sm font-medium text-background transition-opacity hover:opacity-90 active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-40 sm:min-h-0 sm:py-2"
    >
      <Play className="h-3.5 w-3.5" aria-hidden="true" />
      {running ? (queued ? "Queued…" : "Running…") : "Run now"}
    </button>
  );
}

/**
 * The scan's standing facts. Rendered in PageHeader's `meta` row rather than
 * beside the Run button, where they read as button chrome and stole the
 * description's width.
 */
export function PlanMeta({ playbook, nextScheduledLabel, lastRunLabel }: PlanMetaProps) {
  if (!playbook) return null;
  const universe = playbook.variables?.universe || "S&P 500";
  return (
    <>
      <span>Universe {universe}</span>
      {nextScheduledLabel ? (
        <span className="inline-flex items-center gap-1.5">
          <CalendarClock className="h-3.5 w-3.5" aria-hidden="true" />
          Next {nextScheduledLabel}
        </span>
      ) : null}
      {lastRunLabel ? <span>Last run {lastRunLabel}</span> : null}
    </>
  );
}

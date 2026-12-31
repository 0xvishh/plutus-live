import { Ban, Gauge } from "@/lib/icons";
import { Skeleton } from "@/components/ui/skeleton";
import type { AvoidListEntry } from "@/lib/api";

export interface MemoryStripProps {
  avoidList: AvoidListEntry[] | null;
  avoidListError: string | null;
  /** Count of today's signals that carry a recorded historical hit rate. */
  trackedSetupCount: number;
  /** Average of those recorded hit rates, 0-1. Null when none are recorded. */
  avgHitRate: number | null;
}

export function MemoryStrip({ avoidList, avoidListError, trackedSetupCount, avgHitRate }: MemoryStripProps) {
  return (
    <section aria-label="Track record" className="flex flex-col gap-3 rounded-xl bg-black/[0.02] px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex items-center gap-2 text-sm">
        <Gauge className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
        {trackedSetupCount > 0 && avgHitRate !== null ? (
          <span className="text-foreground">
            {(avgHitRate * 100).toFixed(0)}% avg hit rate
            <span className="text-muted-foreground"> across {trackedSetupCount} tracked setup{trackedSetupCount === 1 ? "" : "s"} in today's scan</span>
          </span>
        ) : (
          <span className="text-muted-foreground">No historical setups recorded for today's candidates yet.</span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Ban className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        {avoidListError ? (
          <span className="text-muted-foreground">Avoid-list unavailable — {avoidListError}</span>
        ) : avoidList === null ? (
          <Skeleton className="h-4 w-32" />
        ) : avoidList.length === 0 ? (
          <span className="text-muted-foreground">Avoid-list is empty.</span>
        ) : (
          <>
            <span className="text-muted-foreground">Avoid-list:</span>
            {avoidList.slice(0, 8).map((entry) => (
              <span key={`${entry.ticker}-${entry.setup_type}`} className="rounded bg-black/[0.05] px-1.5 py-0.5 font-mono text-xs text-foreground" title={`${(entry.hit_rate * 100).toFixed(0)}% over ${entry.sample_count} signals`}>
                {entry.ticker}
              </span>
            ))}
            {avoidList.length > 8 ? <span className="text-xs text-muted-foreground">+{avoidList.length - 8} more</span> : null}
          </>
        )}
      </div>
    </section>
  );
}

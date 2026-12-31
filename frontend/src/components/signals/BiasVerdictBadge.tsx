import type { BiasVerdict } from "@/components/signals/parseSignalReport";
import { cn } from "@/lib/utils";

/**
 * The psychology layer's whole point made legible: clean stays quiet,
 * downgraded is amber and states why, vetoed is visibly suppressed but
 * NEVER hidden -- the operator must see what was rejected and why.
 */
export function BiasVerdictBadge({ verdict, className }: { verdict: BiasVerdict; className?: string }) {
  if (verdict === "clean") return null;
  if (verdict === "downgraded") {
    return (
      <span className={cn("inline-flex items-center rounded-md bg-warning/10 px-2 py-0.5 text-xs font-medium text-warning", className)}>
        Downgraded
      </span>
    );
  }
  return (
    <span className={cn("inline-flex items-center rounded-md bg-black/[0.05] px-2 py-0.5 text-xs font-medium text-muted-foreground", className)}>
      Vetoed
    </span>
  );
}

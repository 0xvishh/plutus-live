import { useTranslation } from "react-i18next";
import type { CalibrationBucket } from "@/lib/api";
import { sampleConfidence } from "@/lib/journal";
import { cn } from "@/lib/utils";

interface Props {
  buckets: CalibrationBucket[];
}

/** Predicted conviction (the bucket's own range) vs. realized win rate, one
 * row per bucket. Two neutral bars, not colored -- this isn't a P&L number,
 * it's a calibration check. Low-sample buckets fade out rather than
 * pretending to be as solid as a well-evidenced one. */
export function CalibrationChart({ buckets }: Props) {
  const { t } = useTranslation();
  const withSamples = buckets.filter((b) => b.sample_count > 0);
  if (withSamples.length === 0) {
    return (
      <p className="text-body-sm text-muted-foreground">
        {t("journal.calibration.empty", { defaultValue: "No calibrated signals for this horizon yet." })}
      </p>
    );
  }

  return (
    <div className="space-y-3">
      {buckets.map((bucket, i) => {
        const predicted = ((bucket.conviction_range[0] + bucket.conviction_range[1]) / 2) * 100;
        const actual = bucket.realized_win_rate != null ? bucket.realized_win_rate * 100 : null;
        const confidence = sampleConfidence(bucket.sample_count);
        const faded = confidence === "none" || confidence === "low";
        return (
          <div key={i} className={cn("flex items-center gap-3", faded && "opacity-50")}>
            <div className="w-20 shrink-0 text-caption tabular-nums text-muted-foreground">
              {Math.round(bucket.conviction_range[0] * 100)}–{Math.round(bucket.conviction_range[1] * 100)}%
            </div>
            <div className="relative h-4 flex-1 rounded-full bg-black/[0.04]">
              <div className="absolute inset-y-0 start-0 rounded-full bg-foreground/25" style={{ width: `${predicted}%` }} />
              {actual != null && (
                <div className="absolute inset-y-0 start-0 rounded-full bg-foreground/70" style={{ width: `${actual}%` }} />
              )}
            </div>
            <div className="w-28 shrink-0 text-caption tabular-nums text-muted-foreground">
              {actual == null
                ? t("journal.calibration.noData", { defaultValue: "n = 0" })
                : t("journal.calibration.actualVsSample", {
                    defaultValue: "{{actual}}% · n={{n}}",
                    actual: Math.round(actual),
                    n: bucket.sample_count,
                  })}
            </div>
          </div>
        );
      })}
      <div className="flex items-center gap-4 text-caption text-muted-foreground">
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-sm bg-foreground/25" /> {t("journal.calibration.predictedLegend", { defaultValue: "predicted" })}
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-sm bg-foreground/70" /> {t("journal.calibration.actualLegend", { defaultValue: "actual" })}
        </span>
      </div>
    </div>
  );
}

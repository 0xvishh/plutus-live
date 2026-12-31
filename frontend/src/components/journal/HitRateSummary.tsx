import { useTranslation } from "react-i18next";
import type { HitRateAggregate } from "@/lib/journal";
import { sampleConfidence } from "@/lib/journal";

export interface HorizonRow extends HitRateAggregate {
  horizonDays: number;
}

const CONFIDENCE_CLASS: Record<string, string> = {
  none: "text-muted-foreground/50",
  low: "text-muted-foreground",
  medium: "text-body",
  high: "text-foreground",
};

/**
 * One block per horizon. The rate never appears without its sample count
 * beside it, and a low-sample rate is visually smaller/lighter than a
 * well-evidenced one -- the page's core integrity requirement: 3 samples
 * must not look like 300.
 */
export function HitRateSummary({ rows }: { rows: HorizonRow[] }) {
  const { t } = useTranslation();

  return (
    <div className="flex flex-wrap gap-x-8 gap-y-4">
      {rows.map((row) => {
        const confidence = sampleConfidence(row.sampleCount);
        const big = confidence === "high" || confidence === "medium";
        return (
          <div key={row.horizonDays}>
            <div className="text-label uppercase tracking-wide text-muted-foreground">
              {t("journal.hitRate.horizon", { defaultValue: "{{n}}d", n: row.horizonDays })}
            </div>
            {/* Plain template, not cn()/twMerge: twMerge doesn't know this
                project's custom text-{size} scale, so it wrongly treats
                e.g. "text-title-md" and "text-muted-foreground" as the same
                conflicting utility and silently drops one. */}
            <div className={`tabular-nums font-semibold ${big ? "text-display-sm" : "text-title-md"} ${CONFIDENCE_CLASS[confidence]}`}>
              {row.hitRate == null ? "—" : `${Math.round(row.hitRate * 100)}%`}
            </div>
            <div className="text-caption text-muted-foreground">
              {t("journal.hitRate.sampleCount", { defaultValue: "n = {{n}}", n: row.sampleCount })}
            </div>
          </div>
        );
      })}
    </div>
  );
}

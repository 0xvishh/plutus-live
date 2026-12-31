import { useTranslation } from "react-i18next";
import type { AvoidListEntry } from "@/lib/api";
import { Ban } from "@/lib/icons";

interface Props {
  entries: AvoidListEntry[];
  horizonDays: number;
}

/** Setups the journal has flagged as poor performers -- a fact the memory
 * system derived (min-sample, low-hit-rate grouping), stated plainly. */
export function AvoidList({ entries, horizonDays }: Props) {
  const { t } = useTranslation();

  if (entries.length === 0) {
    return (
      <p className="text-body-sm text-muted-foreground">
        {t("journal.avoidList.empty", { defaultValue: "No setups currently flagged for this horizon." })}
      </p>
    );
  }

  return (
    <ul className="space-y-2">
      {entries.map((entry, i) => (
        <li key={`${entry.ticker}-${entry.setup_type}-${i}`} className="flex items-start gap-3 rounded-xl bg-black/[0.02] p-3.5">
          <Ban className="mt-0.5 h-4 w-4 shrink-0 text-danger" aria-hidden="true" />
          <div className="min-w-0">
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-mono text-[13px] font-semibold text-foreground">{entry.ticker}</span>
              <span className="text-body-sm text-muted-foreground">{entry.setup_type}</span>
            </div>
            <p className="mt-0.5 text-caption text-muted-foreground">
              {t("journal.avoidList.reason", {
                defaultValue: "{{hitRate}}% hit rate over {{n}} signals at {{horizon}}d",
                hitRate: Math.round(entry.hit_rate * 100),
                n: entry.sample_count,
                horizon: horizonDays,
              })}
            </p>
          </div>
        </li>
      ))}
    </ul>
  );
}

import { useTranslation } from "react-i18next";
import type { SectorSlice } from "@/lib/portfolio";
import { CONCENTRATION_THRESHOLD_PCT } from "@/lib/portfolio";
import { AlertTriangle } from "@/lib/icons";
import { cn } from "@/lib/utils";

// Neutral greyscale steps only -- sector allocation isn't P&L, so it gets no
// color, just shade. Segments are separated by a hairline gap, not borders.
const SHADE_STEPS = ["bg-foreground/75", "bg-foreground/55", "bg-foreground/38", "bg-foreground/24", "bg-foreground/14"];

function shadeFor(index: number): string {
  return SHADE_STEPS[index] ?? SHADE_STEPS[SHADE_STEPS.length - 1];
}

interface Props {
  slices: SectorSlice[];
}

export function SectorExposureBar({ slices }: Props) {
  const { t } = useTranslation();
  if (slices.length === 0) return null;

  const concentrated = slices.find((s) => s.pct > CONCENTRATION_THRESHOLD_PCT);

  return (
    <div>
      <div className="mb-2.5 flex items-baseline justify-between gap-3">
        <h2 className="text-title-sm text-foreground">{t("portfolio.sectors.title", { defaultValue: "Sector exposure" })}</h2>
        {concentrated && (
          <span className="inline-flex items-center gap-1.5 rounded-md bg-warning/10 px-2 py-1 text-caption font-medium text-warning">
            <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
            {t("portfolio.sectors.concentrated", {
              defaultValue: "{{pct}}% concentrated in {{sector}}",
              pct: Math.round(concentrated.pct),
              sector: concentrated.sector,
            })}
          </span>
        )}
      </div>

      <div className="flex h-2.5 w-full gap-0.5 overflow-hidden rounded-full" role="img" aria-label={t("portfolio.sectors.ariaLabel", { defaultValue: "Portfolio value by sector" })}>
        {slices.map((slice, i) => (
          <div
            key={slice.sector}
            className={cn("h-full first:rounded-s-full last:rounded-e-full", shadeFor(i))}
            style={{ width: `${Math.max(slice.pct, 0.5)}%` }}
            title={`${slice.sector} — ${slice.pct.toFixed(1)}%`}
          />
        ))}
      </div>

      <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5">
        {slices.map((slice, i) => (
          <li key={slice.sector} className="flex items-center gap-1.5 text-caption text-body">
            <span className={cn("h-2 w-2 shrink-0 rounded-sm", shadeFor(i))} aria-hidden="true" />
            <span>{slice.sector}</span>
            <span className="tabular-nums text-muted-foreground">{slice.pct.toFixed(1)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

import { useTranslation } from "react-i18next";
import type { PlutusPosition } from "@/lib/api";
import { tickerOf } from "@/lib/portfolio";

interface Props {
  positions: PlutusPosition[];
}

/**
 * Arithmetic, not advice. Every position here already carries a backend-
 * computed `averaging_down` block (only losing longs get one -- see
 * portfolio.py), so this component just renders it impersonally. No action
 * affordance: this product never places an order.
 */
export function AveragingDownPanel({ positions }: Props) {
  const { t } = useTranslation();
  const eligible = positions.filter((p) => p.averaging_down != null);
  if (eligible.length === 0) return null;

  return (
    <section aria-labelledby="averaging-down-heading">
      <h2 id="averaging-down-heading" className="mb-2.5 text-title-sm text-foreground">
        {t("portfolio.averagingDown.title", { defaultValue: "Averaging-down analysis" })}
      </h2>
      <p className="mb-3 text-caption text-muted-foreground">
        {t("portfolio.averagingDown.subtitle", {
          defaultValue: "Breakeven arithmetic for losing long positions only -- not a recommendation.",
        })}
      </p>
      <ul className="space-y-2">
        {eligible.map((pos, i) => {
          const ticker = tickerOf(pos);
          const ad = pos.averaging_down!;
          return (
            <li key={`${ticker}-${i}`} className="rounded-xl bg-black/[0.02] p-3.5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <span className="font-mono text-[13px] font-semibold text-foreground">{ticker}</span>
                <span className="tabular-nums text-body-sm font-medium text-foreground">
                  {t("portfolio.averagingDown.breakeven", {
                    defaultValue: "Breakeven requires +{{pct}}%",
                    pct: ad.breakeven_move_pct_needed.toFixed(1),
                  })}
                </span>
              </div>
              <p className="mt-1 text-caption text-muted-foreground">
                {t("portfolio.averagingDown.newAvgCost", {
                  defaultValue: "New average cost would be {{cost}}",
                  cost: ad.new_avg_cost.toLocaleString(undefined, { style: "currency", currency: "USD" }),
                })}
                {" — "}
                {ad.note}
              </p>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

import { useTranslation } from "react-i18next";
import type { PlutusPosition } from "@/lib/api";
import { avgCost, pnlToneClass, signedQuantity, tickerOf, unrealizedDollar } from "@/lib/portfolio";
import { cn } from "@/lib/utils";
import { ArrowDown, ArrowUp } from "@/lib/icons";

function formatMoney(value: number | null): string {
  if (value == null) return "—";
  return value.toLocaleString(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 2 });
}

function formatSignedPct(value: number | null | undefined): string {
  if (value == null) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(2)}%`;
}

function formatQty(pos: PlutusPosition): string {
  const qty = signedQuantity(pos);
  return qty.toLocaleString(undefined, { maximumFractionDigits: 4 });
}

interface Props {
  positions: PlutusPosition[];
  sectorOf: (ticker: string) => string | null;
}

/** Desktop table + mobile card list in one component -- both render off the
 * same row data, switched with CSS (`hidden sm:block` / `sm:hidden`) so
 * there is exactly one source of truth for a row's numbers. A 9-column
 * table is unreadable at 390px no matter how it scrolls. */
export function PositionsTable({ positions, sectorOf }: Props) {
  const { t } = useTranslation();

  return (
    <div>
      {/* Desktop / tablet: table */}
      <div className="hidden overflow-x-auto sm:block">
        <table className="w-full text-left text-body-sm">
          <thead>
            <tr className="text-label uppercase tracking-wide text-muted-foreground">
              <th className="py-2 pe-3 font-medium">{t("portfolio.table.ticker", { defaultValue: "Ticker" })}</th>
              <th className="py-2 pe-3 font-medium">{t("portfolio.table.sector", { defaultValue: "Sector" })}</th>
              <th className="py-2 pe-3 text-right font-medium">{t("portfolio.table.qty", { defaultValue: "Qty" })}</th>
              <th className="py-2 pe-3 text-right font-medium">{t("portfolio.table.avgCost", { defaultValue: "Avg cost" })}</th>
              <th className="py-2 pe-3 text-right font-medium">{t("portfolio.table.last", { defaultValue: "Last" })}</th>
              <th className="py-2 pe-3 text-right font-medium">{t("portfolio.table.unrealized", { defaultValue: "Unrealized" })}</th>
              <th className="py-2 text-right font-medium">{t("portfolio.table.unrealizedPct", { defaultValue: "%" })}</th>
            </tr>
          </thead>
          <tbody>
            {positions.map((pos, i) => {
              const ticker = tickerOf(pos);
              const losing = typeof pos.unrealized_pct === "number" && pos.unrealized_pct < 0;
              const dollar = unrealizedDollar(pos);
              return (
                <tr key={`${ticker}-${i}`} className={cn("border-t border-transparent", losing && "bg-black/[0.02]")}>
                  <td className="py-2.5 pe-3 font-mono text-[13px] font-medium text-foreground">{ticker}</td>
                  <td className="py-2.5 pe-3 text-muted-foreground">{sectorOf(ticker) ?? "—"}</td>
                  <td className="py-2.5 pe-3 text-right tabular-nums">{formatQty(pos)}</td>
                  <td className="py-2.5 pe-3 text-right tabular-nums">{formatMoney(avgCost(pos))}</td>
                  <td className="py-2.5 pe-3 text-right tabular-nums">{formatMoney(pos.current_price ?? null)}</td>
                  <td className={cn("py-2.5 pe-3 text-right tabular-nums font-medium", pnlToneClass(pos.unrealized_pct))}>
                    {formatMoney(dollar)}
                  </td>
                  <td className={cn("py-2.5 text-right tabular-nums font-medium", pnlToneClass(pos.unrealized_pct))}>
                    {formatSignedPct(pos.unrealized_pct)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Mobile: one card per position */}
      <ul className="space-y-2 sm:hidden">
        {positions.map((pos, i) => {
          const ticker = tickerOf(pos);
          const losing = typeof pos.unrealized_pct === "number" && pos.unrealized_pct < 0;
          const dollar = unrealizedDollar(pos);
          const gaining = typeof pos.unrealized_pct === "number" && pos.unrealized_pct > 0;
          return (
            <li key={`${ticker}-${i}`} className={cn("rounded-xl p-3.5", losing ? "bg-black/[0.03]" : "bg-black/[0.02]")}>
              <div className="flex items-baseline justify-between gap-2">
                <div>
                  <span className="font-mono text-[14px] font-semibold text-foreground">{ticker}</span>
                  <span className="ms-2 text-caption text-muted-foreground">{sectorOf(ticker) ?? "—"}</span>
                </div>
                {/* Template, not cn(): twMerge doesn't know the custom
                    text-{size} scale and would drop text-body-sm as a false
                    conflict with the color class. */}
                <div className={`flex items-center gap-1 tabular-nums text-body-sm font-medium ${pnlToneClass(pos.unrealized_pct)}`}>
                  {gaining ? <ArrowUp className="h-3 w-3" /> : losing ? <ArrowDown className="h-3 w-3" /> : null}
                  {formatSignedPct(pos.unrealized_pct)}
                </div>
              </div>
              <div className="mt-2.5 grid grid-cols-3 gap-2 text-caption">
                <div>
                  <div className="text-muted-foreground">{t("portfolio.table.qty", { defaultValue: "Qty" })}</div>
                  <div className="tabular-nums text-foreground">{formatQty(pos)}</div>
                </div>
                <div>
                  <div className="text-muted-foreground">{t("portfolio.table.avgCost", { defaultValue: "Avg cost" })}</div>
                  <div className="tabular-nums text-foreground">{formatMoney(avgCost(pos))}</div>
                </div>
                <div>
                  <div className="text-muted-foreground">{t("portfolio.table.last", { defaultValue: "Last" })}</div>
                  <div className="tabular-nums text-foreground">{formatMoney(pos.current_price ?? null)}</div>
                </div>
              </div>
              <div className={`mt-2 text-body-sm font-medium tabular-nums ${pnlToneClass(pos.unrealized_pct)}`}>
                {formatMoney(dollar)} {t("portfolio.table.unrealizedLabel", { defaultValue: "unrealized" })}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

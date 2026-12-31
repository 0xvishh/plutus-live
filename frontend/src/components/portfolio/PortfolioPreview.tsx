import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

/**
 * What the Portfolio page becomes once a broker is connected.
 *
 * The not-connected state used to be a lone panel on an otherwise blank page,
 * which read as a failure rather than as a setup step. This shows the real
 * shape of the page — the same stat row, chart frame, table columns and panels
 * that appear afterwards — so connecting feels like filling something in
 * rather than crossing into the unknown.
 *
 * Every value is an em dash, never a zero. `$0.00` is a claim about the
 * account: it says you hold nothing. `—` says we have not looked yet. On a
 * page about someone's money those are different sentences, and only one of
 * them is true before login.
 *
 * `aria-hidden` throughout: a screen reader should hear the connect panel's
 * instructions, not a table of dashes.
 */

const DASH = "—";

function StatSlot({ label }: { label: ReactNode }) {
  return (
    <div>
      <span className="text-muted-foreground">{label} </span>
      <span className="tabular-nums font-medium text-muted-foreground/40">{DASH}</span>
    </div>
  );
}

export function PortfolioPreview() {
  const { t } = useTranslation();

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none select-none space-y-8 opacity-55"
      data-testid="portfolio-preview"
    >
      {/* Same inline stat row the connected page renders. */}
      <div className="flex flex-wrap items-baseline gap-x-7 gap-y-2 text-body-sm">
        <StatSlot label={t("portfolio.stats.value", { defaultValue: "Market value" })} />
        <StatSlot label={t("portfolio.stats.unrealized", { defaultValue: "Unrealized P&L" })} />
        <StatSlot label={t("portfolio.stats.count", { defaultValue: "Positions" })} />
      </div>

      {/* Chart frame with its axis, but no plotted line. A drawn curve here
          would be indistinguishable from real performance at a glance. */}
      <section className="rounded-2xl bg-black/[0.02] p-4">
        <p className="text-[13px] font-medium text-muted-foreground">
          {t("portfolio.preview.chartTitle", { defaultValue: "Value over time" })}
        </p>
        <div className="mt-3 flex h-[260px] items-end gap-px sm:h-[380px] lg:h-[440px]">
          {/* A flat baseline: the axis exists, the series does not. */}
          <div className="h-px w-full bg-border" />
        </div>
        <p className="mt-2 text-[12px] text-muted-foreground/70">
          {t("portfolio.preview.chartHint", {
            defaultValue: "Recorded once a day, starting the day you connect.",
          })}
        </p>
      </section>

      {/* Table with real column headers and dashed rows. */}
      <section className="overflow-hidden rounded-2xl bg-black/[0.02]">
        <div className="grid grid-cols-[1.4fr_1fr_1fr_1fr] gap-4 px-4 py-2.5 text-[12px] text-muted-foreground">
          <span>{t("portfolio.table.ticker", { defaultValue: "Ticker" })}</span>
          <span>{t("portfolio.table.qty", { defaultValue: "Qty" })}</span>
          <span>{t("portfolio.table.last", { defaultValue: "Last" })}</span>
          <span>{t("portfolio.table.unrealized", { defaultValue: "Unrealized" })}</span>
        </div>
        {[0, 1, 2].map((row) => (
          <div
            key={row}
            className="grid grid-cols-[1.4fr_1fr_1fr_1fr] gap-4 px-4 py-2.5 text-[13px] text-muted-foreground/40"
          >
            <span className="font-mono">{DASH}</span>
            <span className="tabular-nums">{DASH}</span>
            <span className="tabular-nums">{DASH}</span>
            <span className="tabular-nums">{DASH}</span>
          </div>
        ))}
      </section>

      {/* The two analyses that make this page worth opening. Named, so the
          value of connecting is legible before there is any data. */}
      <div className="grid gap-3 sm:grid-cols-2">
        {[
          {
            title: t("portfolio.preview.sectorTitle", { defaultValue: "Sector exposure" }),
            body: t("portfolio.preview.sectorBody", {
              defaultValue: "Where the money actually sits, and a flag when one sector runs hot.",
            }),
          },
          {
            title: t("portfolio.preview.averagingTitle", { defaultValue: "Averaging down" }),
            body: t("portfolio.preview.averagingBody", {
              defaultValue: "For every losing position, the new average cost and the move needed to break even.",
            }),
          },
        ].map((card) => (
          <div key={card.title as string} className="rounded-2xl bg-black/[0.02] px-4 py-3.5">
            <p className="text-[13.5px] font-medium text-foreground">{card.title}</p>
            <p className="mt-1.5 text-[12.5px] leading-[1.5] text-muted-foreground">{card.body}</p>
          </div>
        ))}
      </div>
    </div>
  );
}

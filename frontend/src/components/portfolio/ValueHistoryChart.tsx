import { useEffect, useMemo, useRef } from "react";
import { useTranslation } from "react-i18next";
import type { PortfolioSnapshot } from "@/lib/api";
import { getChartTheme } from "@/lib/chart-theme";
import { echarts } from "@/lib/echarts";
import { abbreviateNum } from "@/lib/formatters";
import { pnlToneClass } from "@/lib/portfolio";
import { useThemeDark } from "@/lib/theme-store";
import { StatePanel } from "@/components/common/StatePanel";
import { cn } from "@/lib/utils";

/**
 * Portfolio value over time.
 *
 * The series is exactly what was recorded, one point per day a live broker
 * read succeeded. Nothing here back-fills, interpolates across gaps, or
 * extends the line to today -- a missing day is a day nobody read the
 * account, and on a financial tool an invented curve is worse than no curve.
 *
 * Two points is not a trend: under two snapshots the chart is not drawn at
 * all, and the panel says so plainly.
 */

/** Below two snapshots there is no line to draw, only a pair of dots that
 * would read as a direction the account never took. */
const MIN_SNAPSHOTS_TO_DRAW = 2;

interface Props {
  snapshots: PortfolioSnapshot[];
}

function money(n: number): string {
  return n.toLocaleString(undefined, {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  });
}

function signedMoney(n: number): string {
  return `${n >= 0 ? "+" : "-"}${money(Math.abs(n))}`;
}

/** Day change is a derived delta between consecutive snapshots -- the
 * backend stores levels, never changes. Index 0 has no prior day, so it has
 * no change (null, not zero). */
export function dayChanges(snapshots: PortfolioSnapshot[]): (number | null)[] {
  return snapshots.map((snap, i) =>
    i === 0 ? null : snap.market_value - snapshots[i - 1].market_value,
  );
}

export function ValueHistoryChart({ snapshots }: Props) {
  const { t } = useTranslation();
  const ref = useRef<HTMLDivElement>(null);
  const dark = useThemeDark();

  const deltas = useMemo(() => dayChanges(snapshots), [snapshots]);
  const latestDayChange = deltas.length ? deltas[deltas.length - 1] : null;
  const enoughToDraw = snapshots.length >= MIN_SNAPSHOTS_TO_DRAW;

  useEffect(() => {
    if (!enoughToDraw || !ref.current) return;
    const theme = getChartTheme();
    const chart = echarts.init(ref.current);

    const dates = snapshots.map((s) => s.snapshot_date);
    const values = snapshots.map((s) => s.market_value);
    const pnl = snapshots.map((s) => s.unrealized_pnl);

    // Only P&L carries semantic colour, and only by its own sign. The value
    // series stays neutral: per DESIGN.md the chrome carries no colour, and
    // a portfolio's market value is a level, not a gain or a loss.
    const latestPnl = pnl[pnl.length - 1] ?? 0;
    const pnlColor = latestPnl < 0 ? theme.downColor : theme.upColor;
    const valueColor = theme.axisColor;

    const valueLabel = t("portfolio.history.marketValue", { defaultValue: "Market value" });
    const pnlLabel = t("portfolio.history.unrealized", { defaultValue: "Unrealized P&L" });
    const changeLabel = t("portfolio.history.dayChange", { defaultValue: "Day change" });

    chart.setOption({
      backgroundColor: "transparent",
      animation: false,
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "line" },
        backgroundColor: theme.tooltipBg,
        borderColor: theme.tooltipBorder,
        textStyle: { color: theme.tooltipText, fontSize: 11 },
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        formatter: (params: any) => {
          if (!Array.isArray(params) || !params.length) return "";
          let html = `<b>${params[0].axisValue}</b>`;
          for (const p of params) {
            html += `<br/>${p.marker} ${p.seriesName}: <b>${signedOrPlain(p.seriesName, Number(p.value), pnlLabel)}</b>`;
          }
          const delta = deltas[params[0].dataIndex];
          if (delta !== null && delta !== undefined) {
            html += `<br/>${changeLabel}: <b>${signedMoney(delta)}</b>`;
          }
          return html;
        },
      },
      // The legend doubles as the P&L toggle -- built-in series show/hide
      // beats a hand-rolled control that does the same thing.
      legend: {
        data: [valueLabel, pnlLabel],
        textStyle: { color: theme.textColor, fontSize: 11 },
        icon: "roundRect",
        itemHeight: 8,
        itemWidth: 12,
        left: 0,
        top: 0,
      },
      grid: { left: 4, right: 8, top: 32, bottom: 4, containLabel: true },
      xAxis: {
        type: "category",
        data: dates,
        boundaryGap: false,
        axisLine: { lineStyle: { color: theme.axisColor } },
        axisTick: { show: false },
        axisLabel: { color: theme.textColor, fontSize: 10 },
      },
      yAxis: {
        type: "value",
        scale: true,
        splitLine: { lineStyle: { color: theme.gridColor } },
        axisLabel: {
          color: theme.textColor,
          fontSize: 10,
          formatter: (v: number) => abbreviateNum(v),
        },
      },
      series: [
        {
          name: valueLabel,
          type: "line",
          data: values,
          smooth: false,
          symbol: "circle",
          symbolSize: 4,
          showSymbol: snapshots.length <= 30,
          lineStyle: { color: valueColor, width: 1.5 },
          itemStyle: { color: valueColor },
          areaStyle: {
            color: {
              type: "linear",
              x: 0,
              y: 0,
              x2: 0,
              y2: 1,
              colorStops: [
                { offset: 0, color: valueColor + "22" },
                { offset: 1, color: valueColor + "00" },
              ],
            },
          },
        },
        {
          name: pnlLabel,
          type: "line",
          data: pnl,
          smooth: false,
          symbol: "none",
          lineStyle: { color: pnlColor, width: 1, type: "dashed" },
          itemStyle: { color: pnlColor },
        },
      ],
    });

    // Height is CSS-driven (shorter at 390px), so a breakpoint change is a
    // container resize -- one observer covers both that and window resizes.
    let frame: number | null = null;
    const observer = new ResizeObserver(() => {
      if (frame !== null) cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        frame = null;
        chart.resize();
      });
    });
    observer.observe(ref.current);
    return () => {
      observer.disconnect();
      if (frame !== null) cancelAnimationFrame(frame);
      chart.dispose();
    };
  }, [snapshots, deltas, enoughToDraw, dark, t]);

  if (!enoughToDraw) {
    return (
      <StatePanel
        title={t("portfolio.history.building.title", {
          defaultValue: "Value history starts building from today",
        })}
        body={t("portfolio.history.building.body", {
          defaultValue:
            "A point is recorded each day this portfolio is read. The curve appears once there are at least two days to compare — nothing is back-filled.",
        })}
      />
    );
  }

  return (
    <section aria-labelledby="value-history-heading" className="space-y-2">
      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
        <h2 id="value-history-heading" className="text-body-sm text-muted-foreground">
          {t("portfolio.history.title", { defaultValue: "Value history" })}
        </h2>
        {latestDayChange !== null && (
          <p className="text-body-sm">
            <span className="text-muted-foreground">
              {t("portfolio.history.dayChange", { defaultValue: "Day change" })}{" "}
            </span>
            <span
              data-testid="value-history-day-change"
              className={cn("tabular-nums font-medium", pnlToneClass(latestDayChange))}
            >
              {signedMoney(latestDayChange)}
            </span>
          </p>
        )}
        <p className="text-body-sm text-muted-foreground tabular-nums">
          {t("portfolio.history.days", {
            defaultValue: "{{count}} days recorded",
            count: snapshots.length,
          })}
        </p>
      </div>
      <div
        ref={ref}
        role="img"
        aria-label={t("portfolio.history.chartLabel", {
          defaultValue: "Portfolio value over time",
        })}
        className="h-[260px] w-full sm:h-[380px] lg:h-[440px]"
      />
    </section>
  );
}

/** P&L reads as a signed gain/loss; market value reads as a plain level. */
function signedOrPlain(seriesName: string, value: number, pnlLabel: string): string {
  return seriesName === pnlLabel ? signedMoney(value) : money(value);
}

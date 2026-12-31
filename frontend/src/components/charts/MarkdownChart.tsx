import { useEffect, useMemo, useRef } from "react";
import { getChartTheme } from "@/lib/chart-theme";
import { abbreviateNum } from "@/lib/formatters";
import { echarts } from "@/lib/echarts";
import { useThemeDark } from "@/lib/theme-store";
import type { ChartSpec } from "@/lib/chart-spec";

interface Props {
  spec: ChartSpec;
}

// Wide category axes squish into an unreadable comb on a phone. Bars get a
// per-category floor and scroll inside their own container instead; a dense
// line series is legible squished, so it does not.
const BAR_MIN_CATEGORY_PX = 28;

function seriesPalette(theme: ReturnType<typeof getChartTheme>): string[] {
  // Every entry is a themed token, so light/dark and the zh up/down swap are
  // inherited rather than re-decided here.
  return [theme.infoColor, theme.warningColor, theme.upColor, theme.downColor, ...theme.maColors];
}

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches === true;
}

/**
 * Renders one ```chart spec from an agent answer.
 *
 * Deliberately not connected to CHART_GROUP: an answer's chart shares no axis
 * with the backtest charts, so cross-hair syncing would jump the page.
 */
export function MarkdownChart({ spec }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const dark = useThemeDark();

  const minWidth = useMemo(
    () => (spec.type === "bar" ? spec.x.length * BAR_MIN_CATEGORY_PX : 0),
    [spec.type, spec.x.length],
  );

  useEffect(() => {
    if (!ref.current) return;
    const t = getChartTheme();
    const palette = seriesPalette(t);
    const chart = echarts.init(ref.current);
    const still = prefersReducedMotion();
    const multi = spec.series.length > 1;

    chart.setOption({
      animation: !still,
      backgroundColor: "transparent",
      tooltip: {
        trigger: "axis",
        axisPointer: { type: spec.type === "bar" ? "shadow" : "line" },
        backgroundColor: t.tooltipBg,
        borderColor: t.tooltipBorder,
        textStyle: { color: t.tooltipText, fontSize: 11 },
      },
      legend: multi
        ? { data: spec.series.map((s) => s.name), textStyle: { color: t.textColor, fontSize: 11 }, top: 0, type: "scroll" }
        : { show: false },
      grid: { left: 4, right: 8, top: multi ? 28 : 8, bottom: 4, containLabel: true },
      xAxis: {
        type: "category",
        data: spec.x,
        boundaryGap: spec.type === "bar",
        axisLine: { lineStyle: { color: t.axisColor } },
        axisTick: { show: false },
        axisLabel: { color: t.textColor, fontSize: 10, hideOverlap: true },
      },
      yAxis: {
        type: "value",
        name: spec.yLabel,
        nameTextStyle: { color: t.textColor, fontSize: 10, align: "left" },
        splitLine: { lineStyle: { color: t.gridColor } },
        axisLabel: { color: t.textColor, fontSize: 10, formatter: (v: number) => abbreviateNum(v) },
      },
      series: spec.series.map((s, i) => {
        const color = palette[i % palette.length];
        return {
          name: s.name,
          type: spec.type === "bar" ? "bar" : "line",
          data: s.data,
          symbol: "none",
          smooth: false,
          connectNulls: false,
          barMaxWidth: 32,
          itemStyle: { color },
          lineStyle: { color, width: 2 },
          ...(spec.type === "area"
            ? {
                areaStyle: {
                  color: {
                    type: "linear",
                    x: 0, y: 0, x2: 0, y2: 1,
                    colorStops: [
                      { offset: 0, color: color + "40" },
                      { offset: 1, color: color + "00" },
                    ],
                  },
                },
              }
            : {}),
        };
      }),
    });

    let resizeFrame: number | null = null;
    const ro = new ResizeObserver(() => {
      if (resizeFrame !== null) cancelAnimationFrame(resizeFrame);
      resizeFrame = requestAnimationFrame(() => {
        resizeFrame = null;
        chart.resize();
      });
    });
    ro.observe(ref.current);
    return () => {
      ro.disconnect();
      if (resizeFrame !== null) cancelAnimationFrame(resizeFrame);
      chart.dispose();
    };
  }, [spec, dark]);

  return (
    <figure className="my-4 not-prose">
      <figcaption className="mb-1.5 text-[13px] text-muted-foreground">{spec.title}</figcaption>
      {/* The page body never scrolls sideways: a wide chart scrolls in here. */}
      <div className="overflow-x-auto">
        <div
          ref={ref}
          role="img"
          aria-label={spec.title}
          className="h-[220px] sm:h-[280px]"
          style={minWidth ? { minWidth } : undefined}
        />
      </div>
    </figure>
  );
}

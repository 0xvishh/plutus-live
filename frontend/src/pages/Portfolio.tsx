import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError, type PlutusPosition, type PortfolioSnapshot, type SectorExposureResponse } from "@/lib/api";
import { computeSectorExposure, marketValue, unrealizedDollar, pnlToneClass } from "@/lib/portfolio";
import { formatTimestamp } from "@/lib/formatters";
import { AnimatedNumber } from "@/components/motion/animated-number";
import { Skeleton } from "@/components/ui/skeleton";
import { PositionsTable } from "@/components/portfolio/PositionsTable";
import { SectorExposureBar } from "@/components/portfolio/SectorExposureBar";
import { AveragingDownPanel } from "@/components/portfolio/AveragingDownPanel";
import { StatePanel } from "@/components/common/StatePanel";
import { PortfolioPreview } from "@/components/portfolio/PortfolioPreview";
import { BrokerConnectPanel } from "@/components/portfolio/BrokerConnectPanel";
import { ValueHistoryChart } from "@/components/portfolio/ValueHistoryChart";
import { Landmark } from "@/lib/icons";
import { cn } from "@/lib/utils";
import { PageHeader, PageShell } from "@/components/common/PageHeader";

type Status = "loading" | "not-connected" | "error" | "ready";

function money(n: number): string {
  return n.toLocaleString(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 0 });
}

export function Portfolio() {
  const { t } = useTranslation();
  const [status, setStatus] = useState<Status>("loading");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [positions, setPositions] = useState<PlutusPosition[]>([]);
  const [syncedAt, setSyncedAt] = useState<number | null>(null);
  const [sectorData, setSectorData] = useState<SectorExposureResponse | null>(null);
  const [history, setHistory] = useState<PortfolioSnapshot[]>([]);

  useEffect(() => {
    let cancelled = false;
    setStatus("loading");
    api
      .getPlutusPortfolio()
      .then((res) => {
        if (cancelled) return;
        if (!res.ok) {
          setErrorMessage(res.error ?? null);
          setStatus("not-connected");
          return;
        }
        setPositions(res.positions);
        setSyncedAt(Date.now());
        setStatus("ready");
      })
      .catch((err) => {
        if (cancelled) return;
        setErrorMessage(err instanceof ApiError ? err.message : String(err));
        setStatus("error");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Sector data is a secondary, non-blocking fetch: the positions list is
  // fully usable without it, so its own failure never takes down the page.
  useEffect(() => {
    if (status !== "ready" || positions.length === 0) return;
    let cancelled = false;
    const tickers = Array.from(
      new Set(positions.map((p) => (typeof p.symbol === "string" ? p.symbol.toUpperCase() : null)).filter((s): s is string => !!s)),
    );
    if (tickers.length === 0) return;
    api
      .getPlutusSectorExposure(tickers, tickers)
      .then((res) => {
        if (!cancelled && res.ok) setSectorData(res);
      })
      .catch(() => {
        /* non-critical: the page reads fine without a sector breakdown */
      });
    return () => {
      cancelled = true;
    };
  }, [status, positions]);

  // Value history is fetched after the portfolio read, because that read is
  // also what records today's snapshot (see _record_snapshot in
  // plutus_routes.py) -- ordering it second means today's point is already
  // in the series. Failure is non-blocking: the positions list stands alone.
  useEffect(() => {
    if (status !== "ready") return;
    let cancelled = false;
    api
      .getPlutusPortfolioHistory(365)
      .then((res) => {
        if (!cancelled && res.ok) setHistory(res.snapshots);
      })
      .catch(() => {
        /* non-critical: an unwritable/missing memory DB just means no curve */
      });
    return () => {
      cancelled = true;
    };
  }, [status]);

  const totals = useMemo(() => {
    let value = 0;
    let unrealized = 0;
    let haveValue = false;
    for (const pos of positions) {
      const mv = marketValue(pos);
      const ud = unrealizedDollar(pos);
      if (mv != null) {
        value += mv;
        haveValue = true;
      }
      if (ud != null) unrealized += ud;
    }
    return { value, unrealized, haveValue };
  }, [positions]);

  const sectorSlices = useMemo(() => {
    if (!sectorData) return [];
    return computeSectorExposure(positions, sectorData.by_sector).slices;
  }, [positions, sectorData]);

  const tickerSectorMap = useMemo(() => {
    const map = new Map<string, string>();
    if (sectorData) {
      for (const [sector, info] of Object.entries(sectorData.by_sector)) {
        for (const ticker of info.candidates ?? []) map.set(ticker.toUpperCase(), sector);
      }
    }
    return map;
  }, [sectorData]);

  return (
    <PageShell>
      <PageHeader title={t("portfolio.title", { defaultValue: "Portfolio" })} />

      {status === "loading" && (
        <div className="space-y-6" aria-busy="true" aria-label={t("portfolio.loading", { defaultValue: "Loading portfolio" })}>
          <div className="flex gap-6">
            <Skeleton className="h-5 w-24" />
            <Skeleton className="h-5 w-24" />
            <Skeleton className="h-5 w-20" />
          </div>
          <div className="space-y-2">
            {[1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </div>
        </div>
      )}

      {status === "not-connected" && (
        <>
          <BrokerConnectPanel error={errorMessage} />
          {/* The page's real shape, dashed out. Connecting then reads as
              filling something in rather than as entering the unknown. */}
          <PortfolioPreview />
        </>
      )}

      {status === "error" && (
        <>
          {/* Kept distinct from not-connected on purpose: "the server is
              unreachable" and "no broker is linked" are different problems and
              collapsing them would hide a real outage. But the page still
              shows what it will hold, so a transient blip is not a red box on
              an otherwise blank screen. */}
          <StatePanel
            tone="error"
            title={t("portfolio.error.title", { defaultValue: "Couldn't reach the portfolio service" })}
            body={
              <>
                {t("portfolio.error.body", {
                  defaultValue:
                    "This is Vish's own backend, not your broker — your account is unaffected. It usually clears on its own; reload in a moment.",
                })}
                <span className="mt-2 block font-mono text-[12px] opacity-70">{errorMessage}</span>
              </>
            }
          />
          <PortfolioPreview />
        </>
      )}

      {status === "ready" && positions.length === 0 && (
        <div className="flex flex-col items-start gap-3 rounded-xl bg-black/[0.02] p-8">
          <Landmark className="h-6 w-6 text-muted-foreground" aria-hidden="true" />
          <p className="text-body-md font-medium text-foreground">
            {t("portfolio.empty.title", { defaultValue: "No open positions" })}
          </p>
          <p className="text-body-sm text-muted-foreground">
            {t("portfolio.empty.body", { defaultValue: "The connected account is flat right now." })}
          </p>
        </div>
      )}

      {status === "ready" && positions.length > 0 && (
        <>
          {/* Quiet header row -- inline stats, not tiles. */}
          <div className="flex flex-wrap items-baseline gap-x-7 gap-y-2 text-body-sm">
            <div>
              <span className="text-muted-foreground">{t("portfolio.stats.value", { defaultValue: "Market value" })} </span>
              <span className="tabular-nums font-medium text-foreground">
                {totals.haveValue ? <AnimatedNumber value={totals.value} format={money} /> : "—"}
              </span>
            </div>
            <div>
              <span className="text-muted-foreground">{t("portfolio.stats.unrealized", { defaultValue: "Unrealized P&L" })} </span>
              <span className={cn("tabular-nums font-medium", pnlToneClass(totals.unrealized))}>
                <AnimatedNumber value={totals.unrealized} format={(n) => `${n >= 0 ? "+" : ""}${money(n)}`} />
              </span>
            </div>
            <div>
              <span className="text-muted-foreground">{t("portfolio.stats.count", { defaultValue: "Positions" })} </span>
              <span className="tabular-nums font-medium text-foreground">{positions.length}</span>
            </div>
            {syncedAt && (
              <div className="text-muted-foreground">
                {t("portfolio.stats.synced", { defaultValue: "Synced {{time}}", time: formatTimestamp(syncedAt) })}
              </div>
            )}
          </div>

          <ValueHistoryChart snapshots={history} />

          <PositionsTable positions={positions} sectorOf={(ticker) => tickerSectorMap.get(ticker.toUpperCase()) ?? null} />

          {sectorSlices.length > 0 && <SectorExposureBar slices={sectorSlices} />}

          <AveragingDownPanel positions={positions} />
        </>
      )}
    </PageShell>
  );
}

import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError, type AvoidListEntry, type CalibrationBucket, type OpenSignal } from "@/lib/api";
import { aggregateHitRate } from "@/lib/journal";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { HitRateSummary, type HorizonRow } from "@/components/journal/HitRateSummary";
import { CalibrationChart } from "@/components/journal/CalibrationChart";
import { AvoidList } from "@/components/journal/AvoidList";
import { OpenSignals } from "@/components/journal/OpenSignals";
import { PageHeader, PageShell } from "@/components/common/PageHeader";
import { StatePanel } from "@/components/common/StatePanel";

const HORIZONS = [1, 5, 10, 20] as const;

type Status = "loading" | "error" | "ready";

export function Journal() {
  const { t } = useTranslation();
  const [status, setStatus] = useState<Status>("loading");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [curvesByHorizon, setCurvesByHorizon] = useState<Record<number, CalibrationBucket[]>>({});
  const [horizon, setHorizon] = useState<number>(20);
  const [avoidList, setAvoidList] = useState<AvoidListEntry[]>([]);
  const [avoidListLoading, setAvoidListLoading] = useState(true);
  const [openSignals, setOpenSignals] = useState<OpenSignal[]>([]);

  // Recorded-but-unsettled calls. Fetched separately and failure-tolerant:
  // this panel exists so the page is not blank before the first outcome
  // lands, and it must never be the reason the page errors.
  useEffect(() => {
    let cancelled = false;
    api
      .getPlutusMemoryOpenSignals()
      .then((res) => {
        if (!cancelled && res.ok) setOpenSignals(res.signals);
      })
      .catch(() => { /* the graded panels below still render */ });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setStatus("loading");
    Promise.all(HORIZONS.map((h) => api.getPlutusMemoryCalibration(h)))
      .then((results) => {
        if (cancelled) return;
        const failed = results.find((r) => !r.ok);
        if (failed) {
          setErrorMessage(failed.error ?? null);
          setStatus("error");
          return;
        }
        const byHorizon: Record<number, CalibrationBucket[]> = {};
        HORIZONS.forEach((h, i) => {
          byHorizon[h] = results[i].calibration_curve;
        });
        setCurvesByHorizon(byHorizon);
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

  useEffect(() => {
    if (status !== "ready") return;
    let cancelled = false;
    setAvoidListLoading(true);
    api
      .getPlutusMemoryAvoidList(horizon)
      .then((res) => {
        if (cancelled) return;
        setAvoidList(res.ok ? res.avoid_list : []);
      })
      .catch(() => {
        if (!cancelled) setAvoidList([]);
      })
      .finally(() => {
        if (!cancelled) setAvoidListLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [status, horizon]);

  const hitRateRows: HorizonRow[] = useMemo(
    () => HORIZONS.map((h) => ({ horizonDays: h, ...aggregateHitRate(curvesByHorizon[h] ?? []) })),
    [curvesByHorizon],
  );

  // Nothing GRADED is not the same as nothing recorded: with calls awaiting
  // settlement the page has something real to show, and the empty state would
  // be a false statement about the day's work.
  const journalIsEmpty =
    status === "ready" && hitRateRows.every((r) => r.sampleCount === 0) && openSignals.length === 0;

  return (
    <PageShell>
      <PageHeader
        title={t("journal.title", { defaultValue: "Journal" })}
        description={t("journal.subtitle", { defaultValue: "How the agent's calls actually turned out. Every signal is recorded when it fires, then marked to market at 1, 5, 10 and 20 days — so hit rate and conviction can be checked against what happened, not against how confident it sounded." })}
      />

      {status === "loading" && (
        <div className="space-y-6" aria-busy="true" aria-label={t("journal.loading", { defaultValue: "Loading journal" })}>
          <div className="flex gap-8">
            {HORIZONS.map((h) => (
              <div key={h} className="space-y-1.5">
                <Skeleton className="h-3 w-8" />
                <Skeleton className="h-7 w-14" />
              </div>
            ))}
          </div>
          <Skeleton className="h-40 w-full" />
        </div>
      )}

      {status === "error" && (
        <StatePanel
          tone="error"
          title={t("journal.error.title", { defaultValue: "Couldn't load the journal" })}
          body={errorMessage}
        />
      )}

      {status === "ready" && openSignals.length > 0 && <OpenSignals signals={openSignals} />}

      {status === "ready" && journalIsEmpty && (
        <StatePanel
          title={t("journal.empty.title", { defaultValue: "No signals graded yet" })}
          body={t("journal.empty.body", {
            defaultValue:
              "Every signal the scan surfaces gets recorded here, then marked to market at 1, 5, 10 and 20 days. Nothing has come due yet — an empty journal is missing history, not a score of zero.",
          })}
        />
      )}

      {status === "ready" && !journalIsEmpty && (
        <>
          <section aria-labelledby="hit-rate-heading">
            <h2 id="hit-rate-heading" className="mb-3 text-title-sm text-foreground">
              {t("journal.hitRate.title", { defaultValue: "Hit rate by horizon" })}
            </h2>
            <HitRateSummary rows={hitRateRows} />
          </section>

          <Tabs value={String(horizon)} onValueChange={(v) => setHorizon(Number(v))}>
            <TabsList>
              {HORIZONS.map((h) => (
                <TabsTrigger key={h} value={String(h)}>
                  {t("journal.hitRate.horizon", { defaultValue: "{{n}}d", n: h })}
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>

          <section aria-labelledby="calibration-heading">
            <h2 id="calibration-heading" className="mb-3 text-title-sm text-foreground">
              {t("journal.calibration.title", { defaultValue: "Calibration: predicted vs. actual" })}
            </h2>
            <CalibrationChart buckets={curvesByHorizon[horizon] ?? []} />
          </section>

          <section aria-labelledby="avoid-list-heading">
            <h2 id="avoid-list-heading" className="mb-3 text-title-sm text-foreground">
              {t("journal.avoidList.title", { defaultValue: "Avoid list" })}
            </h2>
            {avoidListLoading ? (
              <div className="space-y-2">
                <Skeleton className="h-14 w-full" />
                <Skeleton className="h-14 w-full" />
              </div>
            ) : (
              <AvoidList entries={avoidList} horizonDays={horizon} />
            )}
          </section>
        </>
      )}
    </PageShell>
  );
}

/**
 * Pure helpers over the forward-performance journal. No React, no fetch.
 */
import type { CalibrationBucket } from "@/lib/api";

export interface HitRateAggregate {
  sampleCount: number;
  hitRate: number | null;
}

/**
 * The aggregate hit rate for a horizon, derived from /memory/calibration.
 *
 * calibration_curve's SQL query has no setup_type filter -- it already
 * aggregates every recorded setup/ticker for the horizon, binned only by
 * conviction. Summing each bucket's sample_count and weighting its
 * realized_win_rate by that count reconstructs the true overall hit rate
 * for the horizon, without needing a "list all setup types" endpoint that
 * doesn't exist (/memory/hit-rate requires one specific setup_type).
 */
export function aggregateHitRate(buckets: CalibrationBucket[]): HitRateAggregate {
  let sampleCount = 0;
  let weightedHits = 0;
  for (const bucket of buckets) {
    if (!bucket.sample_count || bucket.realized_win_rate == null) continue;
    sampleCount += bucket.sample_count;
    weightedHits += bucket.realized_win_rate * bucket.sample_count;
  }
  return { sampleCount, hitRate: sampleCount > 0 ? weightedHits / sampleCount : null };
}

/**
 * Sample-size confidence tiers for de-emphasizing a rate that isn't backed
 * by enough evidence yet. Thresholds are a judgment call, not a statistical
 * derivation -- 3 samples and 300 samples must never read the same weight.
 * ponytail: fixed cutoffs, revisit if journal volume patterns turn out very
 * different from these guesses.
 */
export type SampleConfidence = "none" | "low" | "medium" | "high";

const LOW_SAMPLE_MAX = 9;
const MEDIUM_SAMPLE_MAX = 29;

export function sampleConfidence(sampleCount: number): SampleConfidence {
  if (sampleCount <= 0) return "none";
  if (sampleCount <= LOW_SAMPLE_MAX) return "low";
  if (sampleCount <= MEDIUM_SAMPLE_MAX) return "medium";
  return "high";
}

export function isLowSample(sampleCount: number): boolean {
  return sampleCount > 0 && sampleCount <= LOW_SAMPLE_MAX;
}

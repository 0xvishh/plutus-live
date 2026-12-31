import { aggregateHitRate, isLowSample, sampleConfidence } from "@/lib/journal";
import type { CalibrationBucket } from "@/lib/api";

describe("aggregateHitRate", () => {
  it("weights bucket win rates by sample count", () => {
    const buckets: CalibrationBucket[] = [
      { conviction_range: [0, 0.2], sample_count: 10, realized_win_rate: 0.5 },
      { conviction_range: [0.8, 1], sample_count: 90, realized_win_rate: 0.9 },
    ];
    const { sampleCount, hitRate } = aggregateHitRate(buckets);
    expect(sampleCount).toBe(100);
    // (10*0.5 + 90*0.9) / 100 = 0.86
    expect(hitRate).toBeCloseTo(0.86);
  });

  it("returns null hit rate and 0 samples for an all-empty curve", () => {
    const buckets: CalibrationBucket[] = [
      { conviction_range: [0, 0.5], sample_count: 0, realized_win_rate: null },
      { conviction_range: [0.5, 1], sample_count: 0, realized_win_rate: null },
    ];
    expect(aggregateHitRate(buckets)).toEqual({ sampleCount: 0, hitRate: null });
  });

  it("skips buckets with a count but no realized rate", () => {
    const buckets: CalibrationBucket[] = [{ conviction_range: [0, 1], sample_count: 5, realized_win_rate: null }];
    expect(aggregateHitRate(buckets)).toEqual({ sampleCount: 0, hitRate: null });
  });
});

describe("sampleConfidence / isLowSample — the 3-vs-300 integrity check", () => {
  it("a 3-sample rate is low confidence", () => {
    expect(sampleConfidence(3)).toBe("low");
    expect(isLowSample(3)).toBe(true);
  });

  it("a 300-sample rate is high confidence and never flagged low", () => {
    expect(sampleConfidence(300)).toBe("high");
    expect(isLowSample(300)).toBe(false);
  });

  it("zero samples is its own tier, not merged with low", () => {
    expect(sampleConfidence(0)).toBe("none");
    expect(isLowSample(0)).toBe(false);
  });
});

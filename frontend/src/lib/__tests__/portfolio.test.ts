import {
  avgCost,
  computeSectorExposure,
  marketValue,
  pnlToneClass,
  signedQuantity,
  unrealizedDollar,
} from "@/lib/portfolio";
import type { PlutusPosition } from "@/lib/api";

describe("signedQuantity", () => {
  it("reads position before quantity, coercing strings", () => {
    expect(signedQuantity({ position: "-10" })).toBe(-10);
    expect(signedQuantity({ quantity: 5 })).toBe(5);
    expect(signedQuantity({ position: "-10", quantity: 5 })).toBe(-10);
  });

  it("falls back to 0 for missing/unparsable values", () => {
    expect(signedQuantity({})).toBe(0);
    expect(signedQuantity({ quantity: "not-a-number" })).toBe(0);
  });
});

describe("avgCost", () => {
  it("reads avg_cost before average_cost", () => {
    expect(avgCost({ avg_cost: 100, average_cost: 200 })).toBe(100);
    expect(avgCost({ average_cost: 200 })).toBe(200);
    expect(avgCost({})).toBeNull();
  });
});

describe("unrealizedDollar — sign-aware P&L", () => {
  it("a losing short is a dollar GAIN", () => {
    // Short 10 shares at avg cost 100, price drops to 90.
    const pos: PlutusPosition = { symbol: "SPY", position: -10, avg_cost: 100, current_price: 90 };
    expect(unrealizedDollar(pos)).toBe(100);
  });

  it("a winning short is a dollar LOSS", () => {
    const pos: PlutusPosition = { symbol: "SPY", position: -10, avg_cost: 100, current_price: 110 };
    expect(unrealizedDollar(pos)).toBe(-100);
  });

  it("a losing long is a dollar loss", () => {
    const pos: PlutusPosition = { symbol: "AAPL", quantity: 10, avg_cost: 100, current_price: 90 };
    expect(unrealizedDollar(pos)).toBe(-100);
  });

  it("a winning long is a dollar gain", () => {
    const pos: PlutusPosition = { symbol: "AAPL", quantity: 10, avg_cost: 100, current_price: 110 };
    expect(unrealizedDollar(pos)).toBe(100);
  });

  it("returns null when price or cost is unknown", () => {
    expect(unrealizedDollar({ quantity: 10, avg_cost: 100 })).toBeNull();
    expect(unrealizedDollar({ quantity: 10, current_price: 90 })).toBeNull();
  });
});

describe("pnlToneClass — sign-aware coloring", () => {
  it("colors a short's gain green even though price fell", () => {
    const pos: PlutusPosition = { position: -10, avg_cost: 100, current_price: 90, unrealized_pct: 10 };
    expect(pnlToneClass(pos.unrealized_pct)).toBe("text-success");
  });

  it("colors a short's loss red even though price rose", () => {
    expect(pnlToneClass(-10)).toBe("text-danger");
  });

  it("is neutral for zero or missing", () => {
    expect(pnlToneClass(0)).toBe("text-muted-foreground");
    expect(pnlToneClass(null)).toBe("text-muted-foreground");
    expect(pnlToneClass(undefined)).toBe("text-muted-foreground");
  });
});

describe("marketValue", () => {
  it("is abs(qty) * price, direction-independent", () => {
    expect(marketValue({ position: -10, current_price: 50 })).toBe(500);
    expect(marketValue({ quantity: 10, current_price: 50 })).toBe(500);
  });

  it("returns null without a price", () => {
    expect(marketValue({ quantity: 10 })).toBeNull();
  });
});

describe("computeSectorExposure", () => {
  it("weights sectors by dollar exposure, not position count", () => {
    const positions: PlutusPosition[] = [
      { symbol: "AAPL", quantity: 100, current_price: 10 }, // $1000, tech
      { symbol: "MSFT", quantity: 1, current_price: 9000 }, // $9000, tech
      { symbol: "XOM", quantity: 10, current_price: 100 }, // $1000, energy
    ];
    const bySector = {
      "Information Technology": { candidates: ["AAPL", "MSFT"], held_count: 2 },
      Energy: { candidates: ["XOM"], held_count: 1 },
    };
    const { slices, totalValue } = computeSectorExposure(positions, bySector);
    expect(totalValue).toBe(11000);
    const tech = slices.find((s) => s.sector === "Information Technology")!;
    const energy = slices.find((s) => s.sector === "Energy")!;
    expect(tech.value).toBe(10000);
    expect(tech.pct).toBeCloseTo((10000 / 11000) * 100);
    expect(energy.pct).toBeCloseTo((1000 / 11000) * 100);
  });

  it("buckets tickers missing from by_sector as Unclassified", () => {
    const positions: PlutusPosition[] = [{ symbol: "ZZZZ", quantity: 1, current_price: 100 }];
    const { slices } = computeSectorExposure(positions, {});
    expect(slices).toEqual([{ sector: "Unclassified", value: 100, pct: 100, tickers: ["ZZZZ"] }]);
  });
});

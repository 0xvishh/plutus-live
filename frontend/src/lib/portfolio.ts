/**
 * Pure helpers over PlutusPosition / SectorExposureResponse. No React, no
 * fetch -- everything here is unit-testable in isolation, and Portfolio.tsx
 * is just wiring these into markup.
 */
import type { PlutusPosition, SectorExposureResponse } from "@/lib/api";

function asNumber(raw: unknown): number | null {
  if (typeof raw === "number") return Number.isFinite(raw) ? raw : null;
  if (typeof raw === "string") {
    const n = parseFloat(raw);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

/** Signed share/contract count. Mirrors portfolio.py's _QUANTITY_KEYS
 * reading order (position, then quantity) so a short stays negative here
 * exactly like it does server-side. */
export function signedQuantity(pos: PlutusPosition): number {
  return asNumber(pos.position) ?? asNumber(pos.quantity) ?? 0;
}

export function avgCost(pos: PlutusPosition): number | null {
  return asNumber(pos.avg_cost) ?? asNumber(pos.average_cost);
}

export function tickerOf(pos: PlutusPosition): string {
  return typeof pos.symbol === "string" && pos.symbol ? pos.symbol : "—";
}

/** abs(qty) * last price -- broker-agnostic; unlike the raw `market_value`
 * field, current_price is always present (portfolio.py computes it via
 * get_quote for every position), so this works across every connector. */
export function marketValue(pos: PlutusPosition): number | null {
  const price = pos.current_price;
  const qty = signedQuantity(pos);
  if (typeof price !== "number" || qty === 0) return null;
  return Math.abs(qty) * price;
}

/** Sign-aware dollar P&L: (price - cost) * signed qty. For a short (qty <
 * 0), a price drop yields a positive result -- a gain -- same sign
 * convention the backend already uses for unrealized_pct. */
export function unrealizedDollar(pos: PlutusPosition): number | null {
  const price = pos.current_price;
  const cost = avgCost(pos);
  const qty = signedQuantity(pos);
  if (typeof price !== "number" || cost === null || qty === 0) return null;
  return (price - cost) * qty;
}

/** Tailwind text color for a signed P&L value. Neutral at zero/unknown --
 * never green or red for "no data", only for a real gain or loss. */
export function pnlToneClass(value: number | null | undefined): string {
  if (value == null || value === 0) return "text-muted-foreground";
  return value > 0 ? "text-success" : "text-danger";
}

export interface SectorSlice {
  sector: string;
  value: number;
  pct: number;
  tickers: string[];
}

const UNCLASSIFIED_SECTOR = "Unclassified";

/** Groups held positions' market value by GICS sector, weighting by dollar
 * exposure (not position count) -- by_sector.candidates gives the
 * ticker->sector mapping, positions[] gives the dollar amount per ticker. */
export function computeSectorExposure(
  positions: PlutusPosition[],
  bySector: SectorExposureResponse["by_sector"],
): { slices: SectorSlice[]; totalValue: number } {
  const tickerSector = new Map<string, string>();
  for (const [sector, info] of Object.entries(bySector)) {
    for (const ticker of info.candidates ?? []) tickerSector.set(ticker.toUpperCase(), sector);
  }

  const bySectorValue = new Map<string, { value: number; tickers: Set<string> }>();
  let totalValue = 0;
  for (const pos of positions) {
    const value = marketValue(pos);
    if (value == null) continue;
    totalValue += value;
    const ticker = tickerOf(pos).toUpperCase();
    const sector = tickerSector.get(ticker) ?? UNCLASSIFIED_SECTOR;
    const entry = bySectorValue.get(sector) ?? { value: 0, tickers: new Set<string>() };
    entry.value += value;
    entry.tickers.add(ticker);
    bySectorValue.set(sector, entry);
  }

  const slices = Array.from(bySectorValue.entries())
    .map(([sector, { value, tickers }]) => ({
      sector,
      value,
      pct: totalValue > 0 ? (value / totalValue) * 100 : 0,
      tickers: Array.from(tickers),
    }))
    .sort((a, b) => b.value - a.value);

  return { slices, totalValue };
}

/** >30% of dollar exposure in one sector is called out as a concentration. */
export const CONCENTRATION_THRESHOLD_PCT = 30;

import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Search } from "@/lib/icons";
import { cn } from "@/lib/utils";
import type { OpenSignal } from "@/lib/api";

/**
 * Calls already recorded whose horizons have not all settled.
 *
 * Every other panel on this page needs OUTCOMES, and a signal recorded today
 * has none for at least a day -- so a day of real work rendered as a
 * completely empty journal, which reads as "nothing happened" rather than
 * "nothing has come due yet".
 *
 * The journal ACCUMULATES: a row leaves this table only when all four
 * horizons settle, never because a newer scan replaced it. A single scan can
 * record sixty calls, so the table pages rather than scrolling forever.
 */

type SortKey = "ticker" | "direction" | "price_at_signal" | "conviction" | "signal_date" | "settled";
type SortDir = "asc" | "desc";

const PAGE_SIZE = 50;

interface Column {
  key: SortKey;
  label: string;
  align: "left" | "right";
}

const COLUMNS: readonly Column[] = [
  { key: "ticker", label: "Symbol", align: "left" },
  { key: "direction", label: "Direction", align: "left" },
  { key: "price_at_signal", label: "Called at", align: "right" },
  { key: "conviction", label: "Conviction", align: "right" },
  { key: "signal_date", label: "Recorded", align: "left" },
  { key: "settled", label: "Settled", align: "right" },
];

function sortValue(signal: OpenSignal, key: SortKey): string | number {
  switch (key) {
    case "ticker":
      return signal.ticker;
    case "direction":
      return signal.direction;
    case "price_at_signal":
      return signal.price_at_signal;
    case "conviction":
      return signal.conviction;
    case "signal_date":
      return signal.signal_date;
    case "settled":
      // Sort by how far through settlement a row is, not the "2/4" label —
      // the fraction is what the reader is ordering by.
      return signal.horizons_total ? signal.horizons_settled / signal.horizons_total : 0;
  }
}

export function OpenSignals({ signals }: { signals: readonly OpenSignal[] }) {
  const { t } = useTranslation();
  // Newest first by default: the rows a reader wants are the ones just added.
  const [sortKey, setSortKey] = useState<SortKey>("signal_date");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [page, setPage] = useState(0);
  const [query, setQuery] = useState("");

  // Ticker only. The other columns are a price, a score, a date and a
  // fraction — none is something anyone types to find a row, and matching
  // them would surface "0.65" against a conviction while the reader was
  // looking for a symbol.
  const matching = useMemo(() => {
    const needle = query.trim().toUpperCase();
    if (!needle) return signals;
    return signals.filter((s) => s.ticker.toUpperCase().includes(needle));
  }, [signals, query]);

  const sorted = useMemo(() => {
    const rows = [...matching];
    rows.sort((a, b) => {
      const av = sortValue(a, sortKey);
      const bv = sortValue(b, sortKey);
      let cmp: number;
      if (typeof av === "number" && typeof bv === "number") cmp = av - bv;
      else cmp = String(av).localeCompare(String(bv));
      // Ticker breaks every tie so the order is total — without it, rows with
      // equal values shuffle between renders and the table looks unstable.
      if (cmp === 0) cmp = a.ticker.localeCompare(b.ticker);
      return sortDir === "asc" ? cmp : -cmp;
    });
    return rows;
  }, [matching, sortKey, sortDir]);

  const pageCount = Math.max(1, Math.ceil(sorted.length / PAGE_SIZE));
  // Clamp rather than store: the list shrinks as rows settle, and a page index
  // left pointing past the end would render an empty table with no way back.
  const current = Math.min(page, pageCount - 1);
  const rows = sorted.slice(current * PAGE_SIZE, current * PAGE_SIZE + PAGE_SIZE);

  if (signals.length === 0) return null;

  function toggleSort(key: SortKey) {
    if (key === sortKey) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      // Text reads naturally A-Z; numbers and dates are most useful biggest
      // or newest first.
      setSortDir(key === "ticker" || key === "direction" ? "asc" : "desc");
    }
    setPage(0);
  }

  return (
    <section aria-labelledby="open-signals-heading" className="space-y-3">
      <div className="flex items-baseline justify-between gap-4">
        <h2 id="open-signals-heading" className="text-sm font-medium text-foreground">
          {t("journal.open.title", { defaultValue: "Awaiting settlement" })}
        </h2>
        <p className="text-xs text-muted-foreground">
          {query.trim()
            ? `${sorted.length} of ${signals.length} recorded`
            : t("journal.open.count", {
                defaultValue: "{{count}} recorded, not yet graded",
                count: signals.length,
              })}
        </p>
      </div>

      <label className="relative block">
        <span className="sr-only">
          {t("journal.open.searchLabel", { defaultValue: "Search recorded calls by symbol" })}
        </span>
        <Search
          className="pointer-events-none absolute start-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground"
          aria-hidden="true"
        />
        <input
          type="search"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            // A filtered list is shorter; page 3 of the old list is nowhere.
            setPage(0);
          }}
          placeholder={t("journal.open.searchPlaceholder", { defaultValue: "Filter by symbol" })}
          className="w-full rounded-lg border border-border bg-background py-2 ps-9 pe-3 text-body-sm outline-none transition-colors placeholder:text-muted-foreground focus:border-border-strong focus-visible:ring-2 focus-visible:ring-ring"
        />
      </label>

      {sorted.length === 0 ? (
        <p className="rounded-lg border border-border bg-card px-4 py-6 text-center text-body-sm text-muted-foreground">
          {t("journal.open.noMatch", {
            defaultValue: 'No recorded call matches "{{query}}".',
            query: query.trim(),
          })}
        </p>
      ) : null}

      {sorted.length > 0 ? (
      <div className="hidden overflow-x-auto rounded-lg border border-border sm:block">
        <table className="w-full text-sm">
          <thead className="bg-muted/40 text-xs text-muted-foreground">
            <tr>
              {COLUMNS.map((col) => {
                const active = col.key === sortKey;
                return (
                  <th
                    key={col.key}
                    scope="col"
                    // aria-sort is what tells a screen reader the column is
                    // sortable and which way it currently runs.
                    aria-sort={active ? (sortDir === "asc" ? "ascending" : "descending") : "none"}
                    className={cn(
                      "px-3 py-2 font-medium",
                      col.align === "right" ? "text-right" : "text-left",
                      // Symbol stays put while the rest scrolls. Six columns
                      // overflow a phone, and scrolling the ticker off-screen
                      // leaves rows of numbers identifying nothing.
                      // Must be OPAQUE. At bg-muted/40 the next column
                      // scrolled underneath and showed straight through, so
                      // "Symbol" and "Direction" rendered on top of each
                      // other. The row keeps the tint; this cell owns a solid
                      // one mixed to the same result.
                      col.key === "ticker" &&
                        "sticky left-0 z-20 border-e border-border/60 bg-[color-mix(in_srgb,hsl(var(--muted))_40%,hsl(var(--card)))]",
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => toggleSort(col.key)}
                      className={cn(
                        "inline-flex items-center gap-1 rounded transition-colors hover:text-foreground",
                        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                        col.align === "right" && "flex-row-reverse",
                        active && "text-foreground",
                      )}
                    >
                      {col.label}
                      {active ? (
                        sortDir === "asc" ? (
                          <ArrowUp className="h-3 w-3" />
                        ) : (
                          <ArrowDown className="h-3 w-3" />
                        )
                      ) : (
                        // Reserve the arrow's width on every column so the
                        // header does not jump sideways when sort moves.
                        <span className="inline-block h-3 w-3" aria-hidden="true" />
                      )}
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((signal) => (
              <tr key={signal.journal_id} className="border-t border-border/60">
                <td className="sticky left-0 z-10 border-e border-border/60 bg-card px-3 py-2 font-medium">
                  {signal.ticker}
                </td>
                <td className="px-3 py-2">
                  <span
                    className={
                      signal.direction === "long"
                        ? "text-emerald-700 dark:text-emerald-400"
                        : "text-rose-700 dark:text-rose-400"
                    }
                  >
                    {signal.direction === "long" ? "Long" : "Short"}
                  </span>
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {signal.price_at_signal.toLocaleString(undefined, {
                    style: "currency",
                    currency: "USD",
                  })}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {signal.conviction.toFixed(2)}
                </td>
                <td className="px-3 py-2 text-muted-foreground">{signal.signal_date}</td>
                <td className="px-3 py-2 text-right tabular-nums text-muted-foreground">
                  {signal.horizons_settled}/{signal.horizons_total}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      ) : null}

      {/* Phones get cards. Six columns cannot fit 390px however they scroll,
          and a sideways-scrolling table hides the very column you are reading
          by. Same rows, same order, same paging — laid out down instead of
          across. Mirrors PositionsTable and the signal-scan results. */}
      {sorted.length > 0 ? (
      <ul className="space-y-2 sm:hidden">
        {rows.map((signal) => (
          <li key={signal.journal_id} className="rounded-lg border border-border bg-card p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-mono text-[13px] font-medium text-foreground">
                  {signal.ticker}
                </span>
                <span
                  className={cn(
                    "rounded-sm px-1.5 py-0.5 font-mono text-[10px] font-semibold tracking-wider",
                    signal.direction === "long"
                      ? "bg-success/10 text-success"
                      : "bg-danger/10 text-danger",
                  )}
                >
                  {signal.direction === "long" ? "LONG" : "SHORT"}
                </span>
              </div>
              <span className="font-mono text-sm tabular-nums text-foreground">
                {signal.price_at_signal.toLocaleString(undefined, {
                  style: "currency",
                  currency: "USD",
                })}
              </span>
            </div>
            <dl className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-caption text-muted-foreground">
              <div className="flex gap-1">
                <dt>Conviction</dt>
                <dd className="font-mono tabular-nums text-foreground">
                  {signal.conviction.toFixed(2)}
                </dd>
              </div>
              <div className="flex gap-1">
                <dt>Recorded</dt>
                <dd className="font-mono tabular-nums">{signal.signal_date}</dd>
              </div>
              <div className="flex gap-1">
                <dt>Settled</dt>
                <dd className="font-mono tabular-nums">
                  {signal.horizons_settled}/{signal.horizons_total}
                </dd>
              </div>
            </dl>
          </li>
        ))}
      </ul>
      ) : null}

      {pageCount > 1 ? (
        <nav
          className="flex items-center justify-between gap-3"
          aria-label={t("journal.open.pagination", { defaultValue: "Awaiting settlement pages" })}
        >
          <p className="text-xs text-muted-foreground tabular-nums">
            {current * PAGE_SIZE + 1}&ndash;{current * PAGE_SIZE + rows.length} of {sorted.length}
          </p>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setPage((p) => Math.max(0, p - 1))}
              disabled={current === 0}
              className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-muted-foreground transition-colors hover:bg-foreground/[0.05] hover:text-foreground disabled:pointer-events-none disabled:opacity-40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              {t("journal.open.prev", { defaultValue: "Previous" })}
            </button>
            <span className="px-1 text-xs tabular-nums text-muted-foreground">
              {current + 1} / {pageCount}
            </span>
            <button
              type="button"
              onClick={() => setPage((p) => Math.min(pageCount - 1, p + 1))}
              disabled={current >= pageCount - 1}
              className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-muted-foreground transition-colors hover:bg-foreground/[0.05] hover:text-foreground disabled:pointer-events-none disabled:opacity-40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {t("journal.open.next", { defaultValue: "Next" })}
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </nav>
      ) : null}
    </section>
  );
}

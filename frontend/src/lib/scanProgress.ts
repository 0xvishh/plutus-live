/**
 * Real per-stage progress for the Signal Scan checklist.
 *
 * A capability whose tool has actually run is genuinely done — that is
 * evidence, not decoration. Two sources feed `seen`, and it took both:
 *
 * - The run's session messages. These only carry a tool trail on the FINAL
 *   assistant reply, so mid-run they are just the user's prompt. Relying on
 *   them alone is what left the checklist at 0/6 for nine minutes and then
 *   jumped it to 6/6 — the exact behaviour this module was meant to fix.
 * - The session's live SSE `tool_call` / `tool_result` events, which SignalScan
 *   subscribes to while a run is in flight. That is where mid-run progress
 *   actually lives.
 *
 * Matching is on the capability's own text rather than its position, so
 * reordering or rewording the playbook's `data_capabilities` cannot silently
 * shift a tick onto the wrong row; an unmatched capability simply reports no
 * stage tool, and stays pending until the report lands.
 */

/**
 * Capability text -> the tool whose execution proves that stage ran.
 *
 * `vish_scan` sits alongside `vish_signal` because the scan moved to it: one
 * call scores the whole index instead of the model driving `vish_signal` per
 * name. Left off this list the FIRST row could never tick -- and being first,
 * it is the leader row, so the checklist spun on "an ATR trailing-stop trend
 * signal..." for the entire run and reported 0/6 under a finished scan.
 */
const STAGE_TOOLS: ReadonlyArray<{ keywords: readonly string[]; tools: readonly string[] }> = [
  { keywords: ["trailing-stop", "trailing stop", "heikin"], tools: ["vish_scan", "vish_signal"] },
  { keywords: ["sector"], tools: ["sector_exposure", "get_sector_info"] },
  { keywords: ["portfolio", "holdings", "cost basis"], tools: ["portfolio_context"] },
  { keywords: ["hit rate", "calibration"], tools: ["vish_journal"] },
  { keywords: ["journal"], tools: ["vish_journal"] },
  { keywords: ["psychology", "bias", "fomo"], tools: ["trading_bias_check"] },
];

export type StageStatus = "completed" | "in-progress" | "pending";

/**
 * Tool names observed in a run's transcript so far.
 *
 * Deliberately a substring scan over the serialized messages rather than a
 * walk of a specific tool-call field: the transcript shape differs between
 * providers and between streamed and replayed messages, and a name that
 * appears anywhere in the payload did run. Over-matching costs a premature
 * tick; parsing one provider's shape and missing another costs the feature.
 */
export function toolsSeen(messages: readonly unknown[]): Set<string> {
  const blob = JSON.stringify(messages ?? []);
  const seen = new Set<string>();
  for (const stage of STAGE_TOOLS) {
    for (const tool of stage.tools) {
      if (blob.includes(tool)) seen.add(tool);
    }
  }
  return seen;
}

/**
 * Status for each capability row.
 *
 * `reportLanded` collapses everything to complete: once the scan has written
 * its report every stage it was going to run has run, and a row still showing
 * "pending" under a finished report reads as a failure that did not happen.
 */
export function stageStatuses(
  capabilities: readonly string[],
  seen: ReadonlySet<string>,
  reportLanded: boolean,
): StageStatus[] {
  if (reportLanded) return capabilities.map(() => "completed");

  const done = capabilities.map((capability) => {
    const text = capability.toLowerCase();
    const stage = STAGE_TOOLS.find((candidate) =>
      candidate.keywords.some((keyword) => text.includes(keyword)),
    );
    // No mapped tool means this row has no evidence to offer either way; it
    // must not claim completion, so it counts as not done.
    if (!stage) return false;
    return stage.tools.some((tool) => seen.has(tool));
  });

  // Exactly one row leads at a time: the first not-yet-done row. Marking every
  // remaining row "in-progress" would overstate what is actually running.
  const leader = done.indexOf(false);
  return done.map((isDone, index) => {
    if (isDone) return "completed";
    return index === leader ? "in-progress" : "pending";
  });
}

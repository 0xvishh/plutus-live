import { describe, expect, it } from "vitest";
import { stageStatuses, toolsSeen } from "../scanProgress";

// The playbook's data_capabilities, in the order the page renders them.
const CAPABILITIES = [
  "An ATR trailing-stop trend signal (also known as Vish's strategy) computed on Heikin-Ashi-smoothed daily candles",
  "GICS (or equivalent) sector classification for every candidate symbol",
  "Current portfolio positions, cost basis, and unrealized P&L from the connected broker",
  "Historical hit rate and calibration data for this setup type",
  "A forward-performance journal that this scan both reads from and writes to",
  "A check against classic trading-psychology biases (FOMO, revenge trading)",
];

const message = (text: string) => [{ role: "assistant", content: text }];

describe("toolsSeen", () => {
  it("finds a tool named anywhere in the transcript payload", () => {
    expect(toolsSeen(message('{"tool_calls":[{"name":"vish_signal"}]}'))).toContain("vish_signal");
  });

  it("reports nothing for an empty transcript", () => {
    expect(toolsSeen([]).size).toBe(0);
  });
});

describe("stageStatuses", () => {
  it("shows the first stage running and the rest pending before any tool has run", () => {
    expect(stageStatuses(CAPABILITIES, new Set(), false)).toEqual([
      "in-progress", "pending", "pending", "pending", "pending", "pending",
    ]);
  });

  it("completes a stage once its tool has actually run", () => {
    const statuses = stageStatuses(CAPABILITIES, new Set(["vish_signal"]), false);
    expect(statuses[0]).toBe("completed");
    expect(statuses[1]).toBe("in-progress");
  });

  it("advances only one stage at a time", () => {
    const statuses = stageStatuses(CAPABILITIES, new Set(["vish_signal", "sector_exposure"]), false);
    // Marking every unfinished row in-progress would overstate what is running.
    expect(statuses.filter((s) => s === "in-progress")).toHaveLength(1);
  });

  it("completes stages out of order when the scan runs them out of order", () => {
    const statuses = stageStatuses(CAPABILITIES, new Set(["trading_bias_check"]), false);
    expect(statuses[5]).toBe("completed");
    expect(statuses[0]).toBe("in-progress");
  });

  it("marks everything complete once the report has landed", () => {
    // A row still reading 'pending' under a finished report describes a
    // failure that did not happen.
    expect(stageStatuses(CAPABILITIES, new Set(), true).every((s) => s === "completed")).toBe(true);
  });

  it("never completes a capability it cannot map to a tool", () => {
    // Silence must not read as success.
    expect(stageStatuses(["Something the page has no tool for"], new Set(["vish_signal"]), false))
      .toEqual(["in-progress"]);
  });
});

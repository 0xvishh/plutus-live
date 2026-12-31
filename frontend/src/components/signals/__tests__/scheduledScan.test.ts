import { describe, expect, it } from "vitest";
import type { ScheduledRun, SessionItem } from "@/lib/api";
import { latestScanSession, nextDueJob, selectPlaybookJobs } from "../scheduledScan";

function job(overrides: Partial<ScheduledRun> = {}): ScheduledRun {
  return {
    id: "signal-scan-close",
    prompt: "# Signal scan",
    schedule: "30 16 * * 1-5",
    next_run_at: 2_000,
    status: "pending",
    created_at: 1_000,
    last_run_at: null,
    consecutive_failures: 0,
    last_error: null,
    failure_kind: null,
    config: { playbook: "signal-scan" },
    timezone: "America/New_York",
    ...overrides,
  };
}

function session(overrides: Partial<SessionItem> = {}): SessionItem {
  return { session_id: "s1", title: "scheduled-research:signal-scan-close", created_at: "2026-08-20T20:30:00Z", ...overrides };
}

describe("selectPlaybookJobs", () => {
  it("matches on the config.playbook stamp the playbook route writes", () => {
    const jobs = selectPlaybookJobs([job({ id: "whatever", config: { playbook: "signal-scan" } })], "signal-scan");
    expect(jobs).toHaveLength(1);
  });

  it("falls back to the slug id prefix for hand-registered jobs", () => {
    const jobs = selectPlaybookJobs([job({ id: "signal-scan-open", config: {} })], "signal-scan");
    expect(jobs).toHaveLength(1);
  });

  it("does not match another playbook that merely starts with the same word", () => {
    const jobs = selectPlaybookJobs([job({ id: "signalscanner", config: { playbook: "premarket-brief" } })], "signal-scan");
    expect(jobs).toHaveLength(0);
  });
});

describe("latestScanSession", () => {
  it("returns the newest session belonging to any of the jobs", () => {
    const found = latestScanSession(
      [
        session({ session_id: "old", title: "scheduled-research:signal-scan-open", created_at: "2026-08-20T13:00:00Z" }),
        session({ session_id: "new", created_at: "2026-08-20T20:30:00Z" }),
      ],
      ["signal-scan-open", "signal-scan-close"],
    );
    expect(found?.session_id).toBe("new");
  });

  it("ignores sessions that belong to other jobs or to a plain chat", () => {
    const found = latestScanSession(
      [
        session({ session_id: "chat", title: "AAPL — Signal Scan", created_at: "2026-08-21T00:00:00Z" }),
        session({ session_id: "other", title: "scheduled-research:premarket-brief", created_at: "2026-08-21T00:00:00Z" }),
      ],
      ["signal-scan-close"],
    );
    expect(found).toBeNull();
  });
});

describe("nextDueJob", () => {
  it("picks the soonest fire and skips cancelled jobs", () => {
    const soonest = nextDueJob([
      job({ id: "late", next_run_at: 9_000 }),
      job({ id: "cancelled-soon", next_run_at: 1, status: "cancelled" }),
      job({ id: "soon", next_run_at: 5_000 }),
    ]);
    expect(soonest?.id).toBe("soon");
  });

  it("returns null when there is nothing to run", () => {
    expect(nextDueJob([])).toBeNull();
  });
});

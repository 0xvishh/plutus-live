import type { ScheduledRun, SessionItem } from "@/lib/api";

/**
 * Where a scheduled run's output actually lands.
 *
 * `_dispatch_scheduled_research_job` in agent/src/api/scheduled_routes.py
 * creates one session per dispatch, titled `scheduled-research:{job.id}`, and
 * sends the job's prompt into it. The assistant reply in that session IS the
 * run's report — there is no separate run-output store. Verified live: a probe
 * job dispatched within seconds and its reply was readable from
 * `GET /sessions/{id}/messages`.
 */
export const SCHEDULED_SESSION_PREFIX = "scheduled-research:";

export function sessionTitleForJob(jobId: string): string {
  return `${SCHEDULED_SESSION_PREFIX}${jobId}`;
}

/**
 * The scheduled jobs that run one playbook.
 *
 * `POST /scheduled-runs/playbooks/{slug}` stamps `config.playbook`, which is
 * the reliable marker. The id-prefix fallback catches jobs registered by hand
 * (the shipped `signal-scan-open` / `signal-scan-close` pair carries both).
 * Prompt-text matching is deliberately not used: the stored prompt is the
 * template body with variables already substituted, so it drifts from anything
 * the page could re-derive.
 */
export function selectPlaybookJobs(runs: ScheduledRun[], slug: string): ScheduledRun[] {
  return runs.filter(
    (run) => run.config?.playbook === slug || run.id === slug || run.id.startsWith(`${slug}-`),
  );
}

function createdMs(session: SessionItem): number {
  const parsed = Date.parse(session.created_at ?? "");
  return Number.isFinite(parsed) ? parsed : 0;
}

/**
 * The newest dispatch session belonging to any of *jobIds*, or null.
 *
 * Every dispatch makes a fresh session, so "the latest scan" is simply the
 * most recently created one across the playbook's jobs (open and close are two
 * jobs producing one stream of scans).
 */
export function latestScanSession(
  sessions: SessionItem[],
  jobIds: readonly string[],
): SessionItem | null {
  const titles = new Set(jobIds.map(sessionTitleForJob));
  let newest: SessionItem | null = null;
  for (const session of sessions) {
    if (!titles.has(session.title ?? "")) continue;
    if (!newest || createdMs(session) > createdMs(newest)) newest = session;
  }
  return newest;
}

/** The job whose next fire is soonest — the one "Next run" refers to. */
export function nextDueJob(jobs: ScheduledRun[]): ScheduledRun | null {
  let soonest: ScheduledRun | null = null;
  for (const job of jobs) {
    if (job.status === "cancelled") continue;
    if (!soonest || job.next_run_at < soonest.next_run_at) soonest = job;
  }
  return soonest;
}

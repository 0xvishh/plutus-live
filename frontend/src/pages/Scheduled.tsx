import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { CalendarClock, Check, Loader2, Plus, Trash2 } from "@/lib/icons";
import { cn } from "@/lib/utils";
import { api, ApiError, type PlaybookDetail, type ScheduledRun } from "@/lib/api";
import { PageHeader, PageShell } from "@/components/common/PageHeader";
import {
  describeCadence,
  formatIntervalMs,
  formatWallTime,
  formatWeekdays,
} from "@/lib/cadence";

/**
 * Compact, borderless controls. The composer is the only raised surface on the
 * page (DESIGN.md "Raised": soft multi-layer shadow, no border) and everything
 * inside it sits on a neutral wash rather than in its own box — a form made of
 * bordered fields reads as a settings dialog, not as one thing you fill in.
 */
const fieldClass =
  "h-10 rounded-full bg-black/[0.04] px-3.5 text-[13px] text-foreground outline-none transition-colors hover:bg-black/[0.06] focus:bg-black/[0.06] focus:ring-2 focus:ring-foreground/15 disabled:cursor-not-allowed disabled:opacity-60 sm:h-9";
const labelClass = "text-[11px] font-semibold uppercase tracking-[0.088em] text-muted-foreground";
const hintClass = "text-xs text-muted-foreground";
const rowButtonClass =
  "inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-black/[0.05] hover:text-foreground active:scale-[0.97] disabled:cursor-not-allowed sm:h-9 sm:w-9";

const POLL_MS = 15_000;

/**
 * A glyph per template, the one decorative element the reference screen keeps.
 * Playbook files carry no icon field, so the mapping lives here; an unknown
 * slug (a user-authored template) falls back rather than rendering blank.
 */
const TEMPLATE_EMOJI: Record<string, string> = {
  "signal-scan": "📡",
  "premarket-brief": "🌅",
  "portfolio-checkup": "🩺",
  "earnings-season-tracker": "📅",
  "institutional-holdings-diff": "🏛️",
  "a-share-money-flow": "💧",
};
const TEMPLATE_EMOJI_FALLBACK = "🔁";

type DaysChoice = "every" | "weekdays";
type ComposerMode = "time" | "advanced";

function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

function timezoneOptions(): string[] {
  // Not yet in the project's TS lib target, hence the local type.
  const supported = (Intl as { supportedValuesOf?: (key: "timeZone") => string[] })
    .supportedValuesOf;
  const zones = typeof supported === "function" ? supported("timeZone") : [browserTimezone()];
  return zones.includes("UTC") ? zones : ["UTC", ...zones];
}

// Jobs created before timezone support have timezone=null and keep their
// original UTC semantics; render them as UTC without converting anything.
function displayZone(run: ScheduledRun): string {
  return run.timezone ?? "UTC";
}

/**
 * A one-line summary of a job's prompt.
 *
 * Template-created jobs store the whole playbook body — a ~100-line markdown
 * document — so the raw first lines read as `# Signal scan … **S&P 500**`.
 * Strip the syntax rather than render half a heading; this row identifies the
 * job, it is not a place to display the instruction.
 */
function promptPreview(prompt: string): string {
  return prompt
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/^[#>\s|-]+/gm, " ")
    .replace(/[*`_]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function formatInZone(epochMs: number, zone: string, locale: string): string {
  const date = new Date(epochMs);
  if (Number.isNaN(date.getTime())) return "—";
  try {
    return new Intl.DateTimeFormat(locale, {
      timeZone: zone,
      dateStyle: "medium",
      timeStyle: "short",
    }).format(date);
  } catch {
    return date.toISOString();
  }
}

function StatusPill({ label, tone }: { label: string; tone: "success" | "danger" | "warning" | "neutral" }) {
  // Neutral is the resting state and gets no pill at all — a badge on every
  // row is chrome competing with the row's own content.
  if (tone === "neutral") return <span className={hintClass}>{label}</span>;
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold uppercase tracking-[0.088em]",
        tone === "success" && "bg-success/10 text-success",
        tone === "danger" && "bg-danger/10 text-danger",
        tone === "warning" && "bg-warning/10 text-warning",
      )}
    >
      {label}
    </span>
  );
}

export function Scheduled() {
  const { t, i18n } = useTranslation();
  const locale = i18n.language;

  const [runs, setRuns] = useState<ScheduledRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);

  const [templates, setTemplates] = useState<PlaybookDetail[] | null>(null);
  const [templatesError, setTemplatesError] = useState<string | null>(null);
  const [addingSlug, setAddingSlug] = useState<string | null>(null);

  const [prompt, setPrompt] = useState("");
  const [mode, setMode] = useState<ComposerMode>("time");
  const [time, setTime] = useState("09:00");
  const [days, setDays] = useState<DaysChoice>("weekdays");
  const [advanced, setAdvanced] = useState("");
  const [timezone, setTimezone] = useState(() => browserTimezone());
  const [saving, setSaving] = useState(false);
  const [composerError, setComposerError] = useState<string | null>(null);

  const zonesRef = useRef<string[] | null>(null);
  if (zonesRef.current === null) zonesRef.current = timezoneOptions();

  // Stale-response guard: each refresh aborts the previous request and only
  // the newest sequence number may write state, so a slow 15s poll can never
  // overwrite the list a create/delete just updated.
  const refreshSeq = useRef(0);
  const refreshController = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    refreshController.current?.abort();
    const controller = new AbortController();
    refreshController.current = controller;
    const seq = ++refreshSeq.current;
    try {
      const rows = await api.listScheduledRuns(controller.signal);
      if (seq !== refreshSeq.current) return;
      setRuns(rows);
      setListError(null);
    } catch (error) {
      if (seq !== refreshSeq.current || controller.signal.aborted) return;
      setListError(error instanceof ApiError ? error.message : String(error));
    } finally {
      if (seq === refreshSeq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), POLL_MS);
    return () => {
      refreshSeq.current++; // invalidate any in-flight response
      refreshController.current?.abort();
      clearInterval(timer);
    };
  }, [refresh]);

  // The catalogue is static per deploy — fetched once, never polled.
  useEffect(() => {
    let cancelled = false;
    api.listScheduledPlaybooks()
      .then((rows) => { if (!cancelled) setTemplates(rows); })
      .catch((error) => {
        if (cancelled) return;
        setTemplates([]);
        setTemplatesError(error instanceof ApiError ? error.message : String(error));
      });
    return () => { cancelled = true; };
  }, []);

  // Auto-disarm an armed delete after a few seconds (blur is unreliable on
  // Safari/iOS, where buttons do not take focus on click).
  useEffect(() => {
    if (pendingDelete === null) return;
    const timer = setTimeout(() => setPendingDelete(null), 5_000);
    return () => clearTimeout(timer);
  }, [pendingDelete]);

  /** Slugs already on the schedule, so a template cannot be added twice. */
  const scheduledSlugs = useMemo(() => {
    const slugs = new Set<string>();
    for (const run of runs) {
      const slug = run.config?.playbook;
      if (typeof slug === "string") slugs.add(slug);
    }
    return slugs;
  }, [runs]);

  function composedSchedule(): string | null {
    if (mode === "advanced") {
      const spec = advanced.trim();
      return spec ? spec : null;
    }
    const match = /^(\d{1,2}):(\d{2})$/.exec(time);
    if (!match) return null;
    return `${Number(match[2])} ${Number(match[1])} * * ${days === "every" ? "*" : "1-5"}`;
  }

  async function handleCreate(event: React.FormEvent) {
    event.preventDefault();
    setComposerError(null);
    if (!prompt.trim()) {
      setComposerError(t("scheduled.promptRequired"));
      return;
    }
    const schedule = composedSchedule();
    if (schedule === null) {
      setComposerError(t("scheduled.invalidTime"));
      return;
    }
    setSaving(true);
    try {
      await api.createScheduledRun({ prompt: prompt.trim(), schedule, timezone });
      setPrompt("");
      await refresh();
    } catch (error) {
      setComposerError(error instanceof ApiError ? error.message : String(error));
    } finally {
      setSaving(false);
    }
  }

  /**
   * One click schedules the template as authored: posting `{}` keeps its
   * suggested cadence, timezone, and variable defaults, and the backend stamps
   * `config.playbook` so the row can be traced back here.
   */
  async function handleAddTemplate(slug: string) {
    setAddingSlug(slug);
    setListError(null);
    try {
      await api.createScheduledRunFromPlaybook(slug);
      await refresh();
    } catch (error) {
      setListError(error instanceof ApiError ? error.message : String(error));
    } finally {
      setAddingSlug(null);
    }
  }

  async function handleConfirmedDelete(id: string) {
    setPendingDelete(null);
    try {
      await api.deleteScheduledRun(id);
      await refresh();
    } catch (error) {
      setListError(error instanceof ApiError ? error.message : String(error));
    }
  }

  function cadenceLabel(run: ScheduledRun): string {
    const cadence = describeCadence(run.schedule);
    switch (cadence.kind) {
      case "interval":
        return t("scheduled.cadenceEvery", { interval: formatIntervalMs(cadence.ms) });
      case "daily":
        return t("scheduled.cadenceDaily", { time: formatWallTime(cadence.hour, cadence.minute) });
      case "weekly":
        return t("scheduled.cadenceWeekly", {
          days: formatWeekdays(cadence.weekdays, locale),
          time: formatWallTime(cadence.hour, cadence.minute),
        });
      default:
        return cadence.expression;
    }
  }

  function statusLabel(run: ScheduledRun): { label: string; tone: "success" | "danger" | "warning" | "neutral" } {
    switch (run.status) {
      case "completed":
        return { label: t("scheduled.statusCompleted"), tone: "success" };
      case "failed":
        return { label: t("scheduled.statusFailed"), tone: "danger" };
      case "running":
        return { label: t("scheduled.statusRunning"), tone: "warning" };
      case "cancelled":
        return { label: t("scheduled.statusCancelled"), tone: "neutral" };
      default:
        return { label: t("scheduled.statusPending"), tone: "neutral" };
    }
  }

  return (
    <PageShell>
      <PageHeader title={t("scheduled.title")} description={t("scheduled.subtitle")} />

      {/* The one raised surface on the page: describe a run, set when, done. */}
      <form onSubmit={handleCreate}>
        <div className="rounded-[24px] bg-background px-4 pb-3 pt-3 shadow-[0_0_0_1px_rgba(0,0,0,0.05),0_2px_6px_rgba(0,0,0,0.04),0_12px_32px_-12px_rgba(0,0,0,0.10)] transition-shadow duration-200 focus-within:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_4px_10px_rgba(0,0,0,0.05),0_16px_40px_-12px_rgba(0,0,0,0.14)]">
          <label htmlFor="scheduled-prompt" className="sr-only">
            {t("scheduled.promptLabel")}
          </label>
          <textarea
            id="scheduled-prompt"
            required
            rows={2}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder={t("scheduled.promptPlaceholder")}
            className="w-full resize-none bg-transparent text-[15px] leading-[1.6] text-foreground outline-none placeholder:text-muted-foreground"
          />

          <div className="grid grid-cols-2 gap-2 pt-2 sm:flex sm:flex-wrap sm:items-center">
            <label htmlFor="scheduled-mode" className="sr-only">
              {t("scheduled.modeLabel")}
            </label>
            <select
              id="scheduled-mode"
              value={mode}
              onChange={(e) => setMode(e.target.value as ComposerMode)}
              className={cn(fieldClass, "col-span-2 sm:col-auto")}
            >
              <option value="time">{t("scheduled.modeTime")}</option>
              <option value="advanced">{t("scheduled.modeAdvanced")}</option>
            </select>

            {mode === "time" ? (
              <>
                <label htmlFor="scheduled-time" className="sr-only">
                  {t("scheduled.timeLabel")}
                </label>
                <input
                  id="scheduled-time"
                  type="time"
                  required
                  value={time}
                  onChange={(e) => setTime(e.target.value)}
                  className={fieldClass}
                />
                <label htmlFor="scheduled-days" className="sr-only">
                  {t("scheduled.daysLabel")}
                </label>
                <select
                  id="scheduled-days"
                  value={days}
                  onChange={(e) => setDays(e.target.value as DaysChoice)}
                  className={fieldClass}
                >
                  <option value="weekdays">{t("scheduled.daysWeekdays")}</option>
                  <option value="every">{t("scheduled.daysEveryDay")}</option>
                </select>
              </>
            ) : (
              <>
                <label htmlFor="scheduled-advanced" className="sr-only">
                  {t("scheduled.scheduleLabel")}
                </label>
                <input
                  id="scheduled-advanced"
                  required
                  value={advanced}
                  onChange={(e) => setAdvanced(e.target.value)}
                  placeholder="30 23 * * 1-5"
                  className={cn(fieldClass, "col-span-2 font-mono sm:col-auto sm:min-w-[9rem] sm:flex-1")}
                />
              </>
            )}

            <label htmlFor="scheduled-timezone" className="sr-only">
              {t("scheduled.timezoneLabel")}
            </label>
            <select
              id="scheduled-timezone"
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              className={cn(fieldClass, "col-span-2 sm:col-auto sm:max-w-[12rem]")}
            >
              {zonesRef.current.map((zone) => (
                <option key={zone} value={zone}>
                  {zone}
                </option>
              ))}
            </select>

            <button
              type="submit"
              disabled={saving}
              className="col-span-2 inline-flex h-10 items-center justify-center gap-2 rounded-full bg-foreground px-4 text-[13px] font-medium text-background transition-opacity hover:opacity-90 active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-40 sm:col-auto sm:ms-auto sm:h-9"
            >
              {saving ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : <Plus className="h-4 w-4" aria-hidden />}
              {t("scheduled.create")}
            </button>
          </div>

          {mode === "advanced" ? <p className={cn(hintClass, "pt-2")}>{t("scheduled.advancedHint")}</p> : null}
        </div>

        {composerError && (
          <p role="alert" className="pt-2 text-sm text-danger">
            {composerError}
          </p>
        )}
      </form>

      <section aria-label={t("scheduled.listTitle")} className="space-y-1">
        <h2 className={cn(labelClass, "pb-2")}>{t("scheduled.listTitle")}</h2>

        {loading ? (
          <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
            {t("scheduled.loading")}
          </div>
        ) : listError && runs.length === 0 ? (
          <div className="space-y-2 py-6 text-sm">
            <p className="text-danger">{listError}</p>
            <button
              type="button"
              onClick={() => void refresh()}
              className="inline-flex min-h-11 items-center rounded-full bg-black/[0.04] px-3.5 text-sm transition-colors hover:bg-black/[0.07] sm:min-h-9"
            >
              {t("scheduled.retry")}
            </button>
          </div>
        ) : runs.length === 0 ? (
          <p className="max-w-lg py-4 text-sm text-muted-foreground">{t("scheduled.empty")}</p>
        ) : (
          <>
            {listError && (
              <p role="alert" className="pb-2 text-xs text-danger">
                {listError}
              </p>
            )}
            <ul>
              {runs.map((run) => {
                const status = statusLabel(run);
                const zone = displayZone(run);
                return (
                  <li key={run.id} className="flex items-start gap-3 py-4">
                    <CalendarClock className="mt-1 h-5 w-5 shrink-0 text-muted-foreground" aria-hidden />
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span className="text-[15px] font-semibold text-foreground">{cadenceLabel(run)}</span>
                        <span className={hintClass}>{zone}</span>
                        <StatusPill label={status.label} tone={status.tone} />
                      </div>
                      <p className="line-clamp-2 text-sm text-muted-foreground">{promptPreview(run.prompt)}</p>
                      <p className={hintClass}>
                        {t("scheduled.nextRun", {
                          when: formatInZone(run.next_run_at, zone, locale),
                        })}
                      </p>
                      {run.last_error && (
                        <p className="break-words text-xs text-danger">
                          {t("scheduled.lastError", { error: run.last_error })}
                        </p>
                      )}
                    </div>
                    {pendingDelete === run.id ? (
                      <div className="flex shrink-0 items-center gap-1.5">
                        {/* Cancel first so it inherits the Delete button's spot —
                            an accidental double-click disarms instead of destroying. */}
                        <button
                          type="button"
                          onClick={() => setPendingDelete(null)}
                          className="inline-flex min-h-11 items-center rounded-full px-3 text-xs text-muted-foreground transition-colors hover:bg-black/[0.05] sm:min-h-9"
                        >
                          {t("layout.cancel")}
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleConfirmedDelete(run.id)}
                          aria-label={t("scheduled.confirmDeleteAria", { prompt: promptPreview(run.prompt).slice(0, 80) })}
                          className="inline-flex min-h-11 items-center gap-1.5 rounded-full bg-danger/10 px-3 text-xs font-medium text-danger transition-colors hover:bg-danger/15 sm:min-h-9"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden />
                          {t("scheduled.confirmDelete")}
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setPendingDelete(run.id)}
                        aria-label={t("scheduled.deleteAria", { prompt: promptPreview(run.prompt).slice(0, 80) })}
                        className={rowButtonClass}
                      >
                        <Trash2 className="h-4 w-4" aria-hidden />
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </section>

      <section aria-label={t("scheduled.templatesTitle")} className="space-y-1">
        <h2 className={cn(labelClass, "pb-1")}>{t("scheduled.templatesTitle")}</h2>
        <p className="pb-2 text-sm text-muted-foreground">{t("scheduled.templatesSubtitle")}</p>

        {templates === null ? (
          <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
            {t("scheduled.templatesLoading")}
          </div>
        ) : templatesError ? (
          <p className="py-4 text-sm text-danger">
            {t("scheduled.templatesError", { error: templatesError })}
          </p>
        ) : templates.length === 0 ? (
          <p className="py-4 text-sm text-muted-foreground">{t("scheduled.templatesEmpty")}</p>
        ) : (
          <ul>
            {templates.map((template) => {
              const added = scheduledSlugs.has(template.slug);
              const busy = addingSlug === template.slug;
              return (
                <li key={template.slug} className="flex items-start gap-3 py-3.5">
                  <button
                    type="button"
                    onClick={() => void handleAddTemplate(template.slug)}
                    disabled={added || busy}
                    aria-label={
                      added
                        ? t("scheduled.addedAria", { name: template.name })
                        : t("scheduled.addAria", { name: template.name })
                    }
                    className={cn(rowButtonClass, added && "text-success hover:bg-transparent hover:text-success")}
                  >
                    {busy ? (
                      <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                    ) : added ? (
                      <Check className="h-4 w-4" aria-hidden />
                    ) : (
                      <Plus className="h-4 w-4" aria-hidden />
                    )}
                  </button>
                  <div className="min-w-0 flex-1 pt-2 sm:pt-1">
                    <p className="text-[15px] font-semibold text-foreground">
                      <span aria-hidden className="me-1.5">
                        {TEMPLATE_EMOJI[template.slug] ?? TEMPLATE_EMOJI_FALLBACK}
                      </span>
                      {template.name}
                      {added ? (
                        <span className={cn(hintClass, "ms-2 font-normal")}>{t("scheduled.added")}</span>
                      ) : null}
                    </p>
                    <p className="line-clamp-2 text-sm text-muted-foreground">{template.description}</p>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </PageShell>
  );
}

import {
  memo,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type JSX,
} from "react";
import { useTranslation } from "react-i18next";
import { Check, ChevronDown, ChevronRight } from "@/lib/icons";
import { cn } from "@/lib/utils";
import { localizeToolName } from "@/lib/tools";
import { ToolProgressIndicator } from "@/components/chat/ToolProgressIndicator";
import { ThinkingShimmer } from "@/components/agents/loading-states/thinking-shimmer";
import { AgentDisclosure } from "@/components/agents/agent-disclosure";
import type { AgentActivity } from "@/stores/agent";

interface ActivityLineProps {
  activity: AgentActivity;
  /** Live rolling reasoning excerpt — only supplied for the in-flight attempt. */
  reasoningTail?: string;
  onContinue?: () => void;
  onReattach?: () => void;
}

const ACTIVE_STATES = new Set<AgentActivity["state"]>([
  "thinking",
  "working",
  "responding",
]);

export function formatActivityElapsed(milliseconds: number): string {
  const totalSeconds = Math.max(0, Math.floor(milliseconds / 1000));
  if (totalSeconds < 60) return `${totalSeconds}s`;
  return `${Math.floor(totalSeconds / 60)}m ${totalSeconds % 60}s`;
}

/**
 * The binding stage mapping (DESIGN.md `### Color strategy` table):
 * ActivityState/ActivityVerb -> a timeline pastel token + its uppercase pill
 * label. Terminal failure states (stopped/timeout/failed) are deliberately
 * excluded from the pastel channel — a failure must never look like just
 * another pretty stage, so they only ever get a plain semantic-colored dot.
 */
interface StageVisual {
  /** Pastel pill classes, or null when the state has no pill (neutral/semantic). */
  dotClassName: string;
  label: string;
}

const STAGE_BY_VERB: Record<AgentActivity["verb"], StageVisual> = {
  readingMarketData: {
    dotClassName: "bg-stage-reading",
    label: "READING",
  },
  runningBacktest: {
    dotClassName: "bg-stage-scanning",
    label: "BACKTESTING",
  },
  validatingNumbers: {
    dotClassName: "bg-stage-thinking",
    label: "VALIDATING",
  },
  writingStrategy: {
    dotClassName: "bg-stage-writing",
    label: "WRITING",
  },
  working: {
    // Blue, not --primary. --primary is near-black ink reserved for buttons, so
    // the generic working dot read as a stray bullet rather than a live state.
    dotClassName: "bg-info",
    label: "WORKING",
  },
};

function getStageVisual(activity: AgentActivity): StageVisual {
  if (activity.state === "failed") {
    return { dotClassName: "bg-danger", label: "" };
  }
  if (activity.state === "timeout") {
    return { dotClassName: "bg-warning", label: "" };
  }
  if (activity.state === "stopped") {
    return { dotClassName: "bg-muted-foreground", label: "" };
  }
  if (activity.state === "done") {
    return {
      dotClassName: "bg-stage-done",
      label: "",
    };
  }
  if (activity.state === "thinking") {
    return {
      dotClassName: "bg-stage-thinking",
      label: "THINKING",
    };
  }
  return STAGE_BY_VERB[activity.verb];
}

/** Dot + pastel pill — the app's one authored piece of live-state vocabulary. */
function StageIndicator({
  activity,
  isActive,
}: {
  activity: AgentActivity;
  isActive: boolean;
}): JSX.Element {
  const visual = getStageVisual(activity);
  const isDone = activity.state === "done";
  return (
    <span className="flex shrink-0 items-center gap-1.5">
      <span className="flex h-4 w-4 shrink-0 items-center justify-center">
        {isDone ? (
          <Check className="h-3.5 w-3.5 text-muted-foreground/45" aria-hidden="true" />
        ) : (
          <span
            aria-hidden="true"
            className={cn(
              "h-1.5 w-1.5 rounded-full",
              visual.dotClassName,
              isActive && "trace-breathe",
            )}
          />
        )}
      </span>
      {visual.label && (
        <span className="shrink-0 text-[11px] font-medium uppercase tracking-[0.06em] text-muted-foreground/70">
          {visual.label}
        </span>
      )}
    </span>
  );
}

/**
 * The live reasoning stream.
 *
 * Newest text sits crisp on the bottom edge of a ~4.5-line window; everything
 * older slides up and dissolves into a top fade. The slide is one CSS
 * transform on the text block, recomputed from a ResizeObserver when the
 * content reflows — deliberately NOT `scrollTop = scrollHeight` on every
 * token, which is what made the previous version stutter (each assignment is
 * an instant jump, and there were dozens per second).
 */
function ReasoningStream({ text }: { text: string }): JSX.Element {
  const viewportRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLParagraphElement>(null);
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    const viewport = viewportRef.current;
    const content = contentRef.current;
    if (!viewport || !content) return;
    const sync = () => {
      setOffset(Math.max(0, content.scrollHeight - viewport.clientHeight));
    };
    sync();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(sync);
    observer.observe(content);
    return () => observer.disconnect();
  }, [text]);

  return (
    <div
      ref={viewportRef}
      aria-hidden="true"
      className={cn(
        "relative h-[7.2em] overflow-hidden",
        "[mask-image:linear-gradient(to_bottom,transparent_0%,#000_38%)]",
        "[-webkit-mask-image:linear-gradient(to_bottom,transparent_0%,#000_38%)]",
      )}
    >
      <p
        ref={contentRef}
        style={{ transform: `translateY(-${offset}px)` }}
        className="text-caption leading-[1.6] text-muted-foreground motion-safe:transition-transform motion-safe:duration-300 motion-safe:ease-out"
      >
        {text}
      </p>
    </div>
  );
}

function truncateErrorDetail(value: string, max = 140): string {
  const trimmed = value.trim();
  return trimmed.length > max ? `${trimmed.slice(0, max - 1)}…` : trimmed;
}

/** The single live and historical status surface for one agent attempt. */
export const ActivityLine = memo(function ActivityLine({
  activity,
  reasoningTail,
  onContinue,
  onReattach,
}: ActivityLineProps): JSX.Element {
  const { t } = useTranslation();
  const detailsId = useId();
  const isActive = ACTIVE_STATES.has(activity.state);
  const [userOpen, setUserOpen] = useState<boolean | null>(null);
  const [autoOpen, setAutoOpen] = useState(true);
  const [now, setNow] = useState(() => Date.now());
  const intervalRef = useRef(0);
  const stepsViewportRef = useRef<HTMLDivElement>(null);
  const expanded = userOpen ?? autoOpen;

  useEffect(() => {
    if (isActive) {
      setAutoOpen(true);
      return;
    }
    const timer = window.setTimeout(() => setAutoOpen(false), 900);
    return () => window.clearTimeout(timer);
  }, [isActive]);

  useEffect(() => {
    const stopTimer = () => {
      window.clearInterval(intervalRef.current);
      intervalRef.current = 0;
    };
    if (!isActive) {
      stopTimer();
      setNow(activity.endedAt ?? Date.now());
      return stopTimer;
    }

    const syncTimer = () => {
      stopTimer();
      if (document.hidden) return;
      setNow(Date.now());
      intervalRef.current = window.setInterval(() => setNow(Date.now()), 1000);
    };
    syncTimer();
    document.addEventListener("visibilitychange", syncTimer);
    return () => {
      document.removeEventListener("visibilitychange", syncTimer);
      stopTimer();
    };
  }, [activity.endedAt, isActive]);

  // Bounded, gliding viewport (DESIGN.md ### Working-trace interaction): while
  // the run is active, pin the scroll to the newest step as new ones stream in.
  useEffect(() => {
    if (!isActive) return;
    const node = stepsViewportRef.current;
    if (!node) return;
    // Glide rather than snap. Feature-detected: jsdom (and older Safari) has
    // no Element.scrollTo, and a bare assignment is the correct fallback.
    if (typeof node.scrollTo === "function") {
      node.scrollTo({ top: node.scrollHeight, behavior: "smooth" });
    } else {
      node.scrollTop = node.scrollHeight;
    }
  }, [isActive, activity.steps.length]);

  const elapsed = formatActivityElapsed(
    Math.max(0, (activity.endedAt ?? now) - activity.startedAt),
  );
  const stepCount = activity.steps.length;
  const stepsLabel = t("agent.activity.steps" as never, { count: stepCount });
  const verb = t(`agent.activity.verbs.${activity.verb}` as never);
  const newestStep = activity.steps[activity.steps.length - 1];

  const summary = useMemo(() => {
    if (activity.state === "stopped") {
      return `${t("agent.activity.stopped" as never)} · ${stepsLabel} · ${elapsed}`;
    }
    if (activity.state === "timeout") {
      return `${t("agent.activity.timeout" as never, { elapsed })} · ${stepsLabel}`;
    }
    if (activity.state === "failed") {
      const base = `${t("agent.activity.failed" as never)} · ${stepsLabel} · ${elapsed}`;
      const failedStep = [...activity.steps].reverse().find((step) => step.status === "error");
      const detail = failedStep?.preview ? truncateErrorDetail(failedStep.preview) : "";
      return detail ? `${base} — ${detail}` : base;
    }
    if (activity.state === "done") {
      // No "Done" word: the check glyph says it, and the DONE pill said it
      // a third time. Just the facts worth reading — how much, how long.
      return `${stepsLabel} · ${elapsed}`;
    }
    const latest = newestStep ? localizeToolName(newestStep.tool) : "";
    return [verb, latest, elapsed, stepsLabel].filter(Boolean).join(" · ");
  }, [activity.state, activity.steps, elapsed, newestStep, stepsLabel, t, verb]);

  return (
    <div
      role="status"
      aria-live="polite"
      aria-atomic="false"
      className={cn(
        "overflow-hidden",
        isActive && "",
      )}
    >
      <button
        type="button"
        aria-controls={detailsId}
        aria-expanded={expanded}
        onClick={() => setUserOpen(!expanded)}
        className="flex min-h-8 w-full min-w-0 items-center gap-2 px-3 py-1.5 text-caption transition-colors hover:bg-muted/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
      >
        <StageIndicator activity={activity} isActive={isActive} />
        {isActive ? (
          <ThinkingShimmer
            className="min-w-0 flex-1 truncate text-start"
            duration={1.8}
          >
            {summary}
          </ThinkingShimmer>
        ) : (
          <span className="min-w-0 flex-1 truncate text-start text-muted-foreground">
            {summary}
          </span>
        )}
        {expanded
          ? <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
          : <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />}
      </button>

      <AgentDisclosure id={detailsId} open={expanded}>
        {/* Live reasoning whisper — DeepTutor-style sub-trace of the current
            thought; disappears once the attempt leaves its active states. */}
        {isActive && reasoningTail && (
          <div className="px-0 pb-2 pt-1">
            <ReasoningStream text={reasoningTail} />
          </div>
        )}
        {activity.steps.length > 0 && (
          <div className="border-t border-border/30 px-3 py-2">
            <div ref={stepsViewportRef} className="max-h-40 overflow-y-auto sm:max-h-52">
              <ToolProgressIndicator toolCalls={activity.steps} />
            </div>
          </div>
        )}
        {(activity.state === "stopped" && onContinue) && (
          <div className="flex justify-end border-t border-border/30 px-3 py-2">
            <button
              type="button"
              onClick={onContinue}
              className="rounded-full border border-border/60 px-3 py-1 text-xs font-medium text-foreground transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {t("agent.activity.continue" as never)}
            </button>
          </div>
        )}
        {(activity.state === "timeout" && onReattach) && (
          <div className="flex justify-end border-t border-border/30 px-3 py-2">
            <button
              type="button"
              onClick={onReattach}
              className="rounded-full border border-border/60 px-3 py-1 text-xs font-medium text-foreground transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {t("agent.activity.reattach" as never)}
            </button>
          </div>
        )}
      </AgentDisclosure>
    </div>
  );
});

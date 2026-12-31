import i18n from '@/i18n';
import { Component, memo, useMemo, useState, useCallback, type ReactNode } from "react";
import { XCircle, RefreshCw, Copy, Check, Paperclip, Users, Target } from "@/lib/icons";
import ReactMarkdown, { type Options as ReactMarkdownOptions } from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeHighlight from "rehype-highlight";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";
import { toast } from "sonner";
import { normalizeMathDelimiters } from "@/lib/markdown";
import { normalizeInlineMath } from "@/lib/inline-math";
import type { AgentMessage } from "@/types/agent";
import type { StoredAgentMessage } from "@/stores/agent";
import { AgentAvatar } from "./AgentAvatar";
import { RunCompleteCard } from "./RunCompleteCard";
import { MarkdownChart } from "@/components/charts/MarkdownChart";
import { CHART_LANGUAGE, parseChartSpec } from "@/lib/chart-spec";

// singleDollarTextMath off: dollar amounts ("$150 to $120") must never parse as
// formulas; LLM \(...\)/\[...\] delimiters are normalized to $$ before render.
const remarkPlugins: ReactMarkdownOptions["remarkPlugins"] = [
  remarkGfm,
  [remarkMath, { singleDollarTextMath: false }],
];
const rehypePlugins: ReactMarkdownOptions["rehypePlugins"] = [rehypeHighlight, rehypeKatex];

interface HastNode {
  type?: string;
  tagName?: string;
  value?: string;
  properties?: { className?: unknown };
  children?: HastNode[];
}

function nodeText(node: HastNode): string {
  if (node.type === "text") return node.value ?? "";
  // rehype-highlight may have wrapped the body in token spans; walk through
  // them rather than assuming a single flat text child.
  return (node.children ?? []).map(nodeText).join("");
}

/** Return the body of a ```chart fence, or null for any other <pre>. */
function chartSource(node: HastNode | undefined): string | null {
  const code = node?.children?.find((child) => child.tagName === "code");
  if (!code) return null;
  const className = code.properties?.className;
  const names = Array.isArray(className) ? className : typeof className === "string" ? className.split(/\s+/) : [];
  if (!names.includes(`language-${CHART_LANGUAGE}`)) return null;
  return nodeText(code);
}

function buildMarkdownComponents(streaming: boolean): ReactMarkdownOptions["components"] {
  return {
    table: ({ node, ...props }) => {
      void node;
      return (
        <div className="overflow-x-auto">
          <table {...props} />
        </div>
      );
    },
    a: ({ node, ...props }) => {
      void node;
      return <a {...props} target="_blank" rel="noopener noreferrer" />;
    },
    img: ({ node, src, alt }) => {
      void node;
      // A chart is a ```chart fence, never an image. On a sibling project a
      // prompt that asked for charts produced three invented chart URLs and
      // zero tool calls, so a remote image in an answer is far more likely to
      // be a hallucinated link than real evidence: show the alt text instead
      // of fetching it. Same-origin artifacts still render.
      const remote = typeof src === "string" && /^(https?:)?\/\//i.test(src);
      if (remote) {
        return <span className="text-muted-foreground">{alt || i18n.t("messageBubble.imageBlocked")}</span>;
      }
      return <img src={src} alt={alt ?? ""} loading="lazy" />;
    },
    pre: ({ node, children, ...props }) => {
      const source = chartSource(node as HastNode | undefined);
      if (source !== null) {
        // Mid-stream the JSON is legitimately half-written, and a truncated
        // spec that happens to parse would flash the wrong data. Hold the
        // placeholder until the answer is complete, then parse once.
        if (streaming) return <ChartPlaceholder />;
        const spec = parseChartSpec(source);
        if (spec) {
          return (
            <ChartErrorBoundary>
              <MarkdownChart spec={spec} />
            </ChartErrorBoundary>
          );
        }
        // Unparseable: fall through to a plain code block. Never a broken chart.
      }
      return <pre {...props}>{children}</pre>;
    },
  };
}

function ChartPlaceholder() {
  return (
    <div
      className="my-4 h-[220px] animate-pulse rounded-xl bg-black/[0.03] sm:h-[280px] not-prose"
      role="status"
      aria-label={i18n.t("messageBubble.chartLoading")}
    />
  );
}
const proseClassName = "prose prose-sm dark:prose-invert max-w-none text-[15px] leading-relaxed prose-p:text-[15px] prose-p:leading-[1.75] prose-li:text-[15px] prose-li:leading-[1.75] prose-headings:font-sans prose-table:font-sans prose-code:font-mono prose-blockquote:font-sans [&_blockquote_p]:font-sans prose-table:border prose-table:border-border/50 prose-th:bg-muted/30 prose-th:px-3 prose-th:py-1.5 prose-td:px-3 prose-td:py-1.5 prose-th:text-left prose-th:text-xs prose-th:font-medium prose-td:text-xs prose-hr:hidden";

interface MarkdownErrorBoundaryProps {
  content: string;
  children: ReactNode;
}

interface MarkdownErrorBoundaryState {
  failed: boolean;
}

/**
 * Contains a chart failure to the chart.
 *
 * `echarts.init` throws when its container cannot be measured — no canvas, or
 * a zero-size box, which is exactly what a chart mounted inside a collapsed
 * panel gets. Without this the throw reached `MarkdownErrorBoundary` and the
 * ENTIRE report fell back to plain text: measured on the real 2026-08-21 scan,
 * one bad chart cost 11 tables, 70 rows and every heading. A report is worth
 * more than a chart, and the numbers are the report.
 */
class ChartErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (this.state.failed) {
      return (
        <p className="text-caption text-muted-foreground">
          {i18n.t("messageBubble.chartUnavailable")}
        </p>
      );
    }
    return this.props.children;
  }
}

class MarkdownErrorBoundary extends Component<MarkdownErrorBoundaryProps, MarkdownErrorBoundaryState> {
  state: MarkdownErrorBoundaryState = { failed: false };

  static getDerivedStateFromError(): MarkdownErrorBoundaryState {
    return { failed: true };
  }

  componentDidUpdate(previous: MarkdownErrorBoundaryProps) {
    if (this.state.failed && previous.content !== this.props.content) {
      this.setState({ failed: false });
    }
  }

  render() {
    if (this.state.failed) {
      return <span className="whitespace-pre-wrap">{this.props.content}</span>;
    }
    return this.props.children;
  }
}

interface MarkdownContentProps {
  content: string;
  streaming?: boolean;
  showCursor?: boolean;
}

export const MarkdownContent = memo(function MarkdownContent({
  content,
  streaming = false,
  showCursor = false,
}: MarkdownContentProps) {
  let normalized = content;
  try {
    // Models write inline math as $N$ / $\bar{r}$. Single-dollar parsing is
    // off (finance prices would become formulas), so those spans are first
    // rewritten to \( … \) — currency left alone — and then the existing
    // normalizer turns them into the $$ form remark-math accepts.
    normalized = normalizeMathDelimiters(normalizeInlineMath(content));
  } catch {
    normalized = content;
  }

  const components = useMemo(() => buildMarkdownComponents(streaming), [streaming]);

  return (
    <div className={proseClassName}>
      <MarkdownErrorBoundary content={content}>
        <ReactMarkdown
          remarkPlugins={remarkPlugins}
          rehypePlugins={streaming ? [] : rehypePlugins}
          components={components}
        >
          {normalized}
        </ReactMarkdown>
      </MarkdownErrorBoundary>
      {showCursor && (
        <span className="inline-block w-0.5 h-4 bg-primary ml-0.5 animate-pulse align-middle" />
      )}
    </div>
  );
});

async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fall through to the selection-based compatibility path.
  }

  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  let copied = false;
  try {
    copied = document.execCommand("copy");
  } catch {
    copied = false;
  } finally {
    textarea.remove();
  }
  return copied;
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const handleCopy = useCallback(async () => {
    if (await copyText(text)) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
      return;
    }
    toast.error(i18n.t("messageBubble.copyFailed"));
  }, [text]);
  const label = copied ? i18n.t("messageBubble.copied") : i18n.t("messageBubble.copy");

  // Sits in the answer's action row rather than floating over the text.
  // The old absolute top-right placement overlapped the first line of long
  // answers and only appeared on hover, so on touch it was unreachable.
  return (
    <button
      onClick={handleCopy}
      className="inline-flex h-7 items-center gap-1.5 rounded-md px-2 text-[12px] text-muted-foreground transition-colors hover:bg-black/[0.05] hover:text-foreground"
      aria-label={label}
      title={label}
    >
      {copied ? <Check className="h-3.5 w-3.5 text-success" /> : <Copy className="h-3.5 w-3.5" />}
      <span>{label}</span>
      {copied && (
        <span className="sr-only" role="status">
          {i18n.t("messageBubble.copied")}
        </span>
      )}
    </button>
  );
}

function getRetryHint(content: string): string {
  const lower = content.toLowerCase();
  if (lower.includes("timeout") || lower.includes("timed out")) {
    return i18n.t("messageBubble.timeoutHint");
  }
  if (lower.includes("api") || lower.includes("rate limit") || lower.includes("429") || lower.includes("500") || lower.includes("502") || lower.includes("503")) {
    return i18n.t("messageBubble.apiFailedHint");
  }
  return i18n.t("messageBubble.executionFailedHint");
}

interface Props {
  msg: StoredAgentMessage;
  onRetry?: (msg: AgentMessage) => void;
}

export const MessageBubble = memo(function MessageBubble({ msg, onRetry }: Props) {
  if (msg.type === "user") {
    const meta = msg.meta;
    return (
      <div className="flex justify-end group">
        <div className="max-w-[72%] max-h-[40vh] overflow-y-auto break-words rounded-[18px] bg-muted px-4 py-3 text-[15px] text-foreground leading-relaxed whitespace-pre-wrap">
          {meta && (meta.attachment || meta.swarmMode || meta.goalMode) && (
            <div className="mb-1.5 flex flex-wrap justify-end gap-1.5 text-[10px] leading-none text-muted-foreground">
              {meta.attachment && (
                <span
                  className="inline-flex max-w-full items-center gap-1 rounded-full bg-background/60 px-2 py-1 text-muted-foreground"
                  title={i18n.t("agent.attachmentChip" as never)}
                >
                  <Paperclip className="h-3 w-3 shrink-0" />
                  <span className="sr-only">{i18n.t("agent.attachmentChip" as never)}: </span>
                  <span className="truncate">{meta.attachment.filename}</span>
                </span>
              )}
              {meta.swarmMode && (
                <span className="inline-flex items-center gap-1 rounded-full bg-background/60 px-2 py-1 text-muted-foreground">
                  <Users className="h-3 w-3" />
                  {i18n.t("agent.swarmModeChip" as never)}
                </span>
              )}
              {meta.goalMode && (
                <span className="inline-flex items-center gap-1 rounded-full bg-background/60 px-2 py-1 text-muted-foreground">
                  <Target className="h-3 w-3" />
                  {i18n.t("agent.goalModeChip" as never)}
                </span>
              )}
            </div>
          )}
          {msg.content}
        </div>
      </div>
    );
  }

  if (msg.type === "answer") {
    return (
      <div className="flex gap-3 group relative">
        <AgentAvatar />
        <div className="flex-1 min-w-0 space-y-1.5">
          <MarkdownContent content={msg.content} />
          {/* Action row. The elapsed-time stamp that used to live here was
              removed: it reported how long the agent took, which is a fact
              about the machine, not about the answer — and it sat under
              every reply as permanent noise. */}
          <div className="-ms-2 flex items-center gap-1 pt-0.5 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 max-lg:opacity-100">
            <CopyButton text={msg.content} />
          </div>
        </div>
      </div>
    );
  }

  if (msg.type === "run_complete" && msg.runId) {
    return <RunCompleteCard msg={msg} />;
  }

  if (msg.type === "error") {
    const hint = getRetryHint(msg.content);
    return (
      <div className="flex gap-3">
        <AgentAvatar />
        <div className="space-y-2">
          <div className="flex items-start gap-2 rounded-xl border border-danger/30 bg-danger/5 px-4 py-3">
            <XCircle className="h-4 w-4 text-danger shrink-0 mt-0.5" />
            <p className="text-sm text-danger leading-relaxed">{msg.content}</p>
          </div>
          {onRetry && (
            <div className="space-y-1.5">
              <p className="text-xs leading-relaxed text-muted-foreground">{hint}</p>
              <button
                onClick={() => onRetry(msg)}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs text-muted-foreground hover:text-foreground hover:bg-muted/80 border border-transparent hover:border-border transition-all"
                title={i18n.t("messageBubble.retry" as never)}
              >
                <RefreshCw className="h-3 w-3" />
                <span>{i18n.t("messageBubble.retry" as never)}</span>
              </button>
            </div>
          )}
        </div>
      </div>
    );
  }

  // Fallback: show content for any unhandled message type
  if (msg.content) {
    return (
      <div className="flex gap-3">
        <AgentAvatar />
        <p className="text-sm text-muted-foreground leading-relaxed">{msg.content}</p>
      </div>
    );
  }

  return null;
});

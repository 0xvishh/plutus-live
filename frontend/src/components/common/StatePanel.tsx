import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

interface StatePanelProps {
  /** Short, concrete. What state this is — not "Oops" and not a sentence. */
  title: ReactNode;
  /** One or two lines. Teach the next action; never restate the title. */
  body?: ReactNode;
  /** The action that resolves this state, when one exists. */
  action?: ReactNode;
  tone?: "empty" | "error";
  className?: string;
}

/**
 * The shared empty / error panel.
 *
 * Pages were each rolling their own, and the results wasted the room they sat
 * in: a full-width box with an icon, a heading, and a paragraph all pinned to
 * the left edge inside `max-w-md`, so roughly 60% of the panel was blank while
 * the copy wrapped into a narrow column.
 *
 * This centres its content and lets the prose breathe to a real measure, so a
 * wide panel reads as deliberate space rather than as a layout that ran out of
 * text. No icon: a decorative glyph above every empty state is the template
 * tell, and it pushed the actual message further down the box.
 */
export function StatePanel({ title, body, action, tone = "empty", className }: StatePanelProps) {
  const isError = tone === "error";
  return (
    <div
      role={isError ? "alert" : undefined}
      className={cn(
        "flex flex-col items-center justify-center rounded-2xl px-6 py-14 text-center",
        isError ? "bg-danger/[0.04]" : "bg-black/[0.02]",
        className,
      )}
    >
      <p className={cn("text-[15px] font-medium", isError ? "text-danger" : "text-foreground")}>
        {title}
      </p>
      {body ? (
        <p
          className={cn(
            "mt-2 max-w-[58ch] text-[14px] leading-[1.6]",
            isError ? "text-danger/80" : "text-muted-foreground",
          )}
        >
          {body}
        </p>
      ) : null}
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  );
}

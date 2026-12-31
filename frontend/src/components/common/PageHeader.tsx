import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

interface PageHeaderProps {
  title: ReactNode;
  /** One quiet paragraph under the title. Omit rather than pad with filler. */
  description?: ReactNode;
  /** Right-aligned controls that act on the whole page (run, refresh, filter). */
  actions?: ReactNode;
  /**
   * Standing facts about the page — universe, schedule, counts. Rendered as a
   * quiet row under the description, NOT crammed beside the buttons.
   */
  meta?: ReactNode;
  className?: string;
}

/**
 * The single page header for every route.
 *
 * Every page used to hand-roll its own: twelve routes carried nine different
 * combinations of size, weight, tracking, and vertical position, and one grew
 * a decorative icon nothing else had. Consistency written by hand in twelve
 * files drifts on the thirteenth, so it lives here instead.
 *
 * Layout note — the description spans the FULL width on its own row rather
 * than sharing one with the actions. When they were columns of a flex row,
 * the description wrapped at roughly 40% while the right half of the header
 * sat empty, which made every page with a button look cramped and every page
 * without one look fine. Title and actions share the top row; prose gets the
 * whole measure beneath them.
 *
 * Deliberately excluded:
 *   - No icon slot. A glyph beside a page title is decoration — the sidebar
 *     already says which page you are on, and only one page ever had one.
 *   - No eyebrow/kicker line above the title.
 *   - No bottom border. Space separates the header from the content.
 */
export function PageHeader({ title, description, actions, meta, className }: PageHeaderProps) {
  return (
    <header className={cn("space-y-3", className)}>
      <div className="flex items-center justify-between gap-4">
        {/* 400 weight with tight negative tracking: size carries the
            hierarchy, not weight. This was fixed at 26px on the reasoning
            that product UI is viewed at a consistent DPI — which held while
            the only viewport was a desktop. On a phone 26px of title above a
            wrapped subhead pushed the actual content below the fold, so it
            is fluid now: 21px at 375px, the original 26px from ~700px up. */}
        <h1 className="min-w-0 [overflow-wrap:anywhere] line-clamp-2 text-[clamp(21px,4.2vw,26px)] sm:truncate font-normal leading-[1.2] tracking-[-0.024em] text-foreground">
          {title}
        </h1>
        {actions ? <div className="flex shrink-0 items-center gap-2">{actions}</div> : null}
      </div>
      {description ? (
        // No measure cap. The classic 65-75ch ceiling is for running body
        // prose; this is a single orienting paragraph inside an already
        // constrained 1024px shell, and capping it there left the line
        // wrapping at ~60% with dead space beside it — which read as a
        // layout bug rather than as careful typography. The shell is the
        // measure.
        <p className="text-[13.5px] leading-[1.6] text-muted-foreground sm:text-[14.5px] sm:leading-[1.65]">
          {description}
        </p>
      ) : null}
      {meta ? (
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 text-[13px] text-muted-foreground">
          {meta}
        </div>
      ) : null}
    </header>
  );
}

/**
 * The page frame: one max-width, one gutter, one vertical rhythm.
 *
 * Pages previously ranged from max-w-5xl to full-bleed with px-4/px-6/p-6 and
 * py-6/py-8 in no particular pattern, so switching routes shifted the title's
 * position on screen every time.
 */
export function PageShell({ children, className }: { children: ReactNode; className?: string }) {
  return (
    // Tighter gutter and rhythm on a phone: px-6/py-8 spent ~15% of a 375px
    // screen on margin before anything was readable.
    <div className={cn("mx-auto max-w-5xl space-y-6 px-4 py-5 sm:space-y-8 sm:px-6 sm:py-8", className)}>{children}</div>
  );
}

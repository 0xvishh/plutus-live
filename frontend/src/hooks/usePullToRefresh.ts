import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Pull-to-refresh for the installed home-screen webapp.
 *
 * In a browser tab this gesture already exists and this hook stays out of the
 * way. Installed (`display-mode: standalone`) there is no browser chrome at
 * all: no pull-to-refresh, and no reload button either, so the app had no way
 * to re-fetch short of force-quitting it. index.css additionally pins
 * `overscroll-behavior-y: none` there to stop the rubber-band dragging the
 * whole app off the top, which removes the last hint of the gesture.
 */

/** Pull needed before the gesture commits. Matches the platform feel. */
const THRESHOLD_PX = 72;
/** The indicator stops travelling here however far the finger goes. */
const MAX_PULL_PX = 110;
/** Drag is weighted, so the finger outruns the indicator. */
const RESISTANCE = 0.5;
/** Below this a drag is treated as horizontal -- tables scroll sideways. */
const DIRECTION_LOCK_PX = 8;

function isStandalone(): boolean {
  if (typeof window === "undefined") return false;
  if (window.matchMedia?.("(display-mode: standalone)").matches) return true;
  // iOS Safari predates display-mode and reports this instead.
  return (window.navigator as { standalone?: boolean }).standalone === true;
}

/**
 * True when anything between the touch and the scroll container is itself
 * scrolled down. Without this, pulling at the top of the page while the chat
 * transcript sits mid-scroll would refresh the app under the reader.
 */
function hasScrolledAncestor(target: EventTarget | null, container: HTMLElement): boolean {
  let node = target instanceof HTMLElement ? target : null;
  while (node) {
    if (node.scrollTop > 0) return true;
    if (node === container) return false;
    node = node.parentElement;
  }
  return false;
}

export interface PullToRefreshState {
  /** Current travel of the indicator, in px. 0 when idle. */
  pull: number;
  /** The gesture committed and `onRefresh` has been called. */
  refreshing: boolean;
  /** Past the commit threshold, so the affordance can flip to "release". */
  armed: boolean;
}

export function usePullToRefresh(
  ref: React.RefObject<HTMLElement | null>,
  onRefresh: () => void,
): PullToRefreshState {
  const [pull, setPull] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const start = useRef<{ x: number; y: number } | null>(null);
  const axis = useRef<"none" | "vertical" | "horizontal">("none");

  // Kept in a ref so a caller passing an inline arrow does not re-bind the
  // listeners on every render.
  const refresh = useRef(onRefresh);
  refresh.current = onRefresh;

  const reset = useCallback(() => {
    start.current = null;
    axis.current = "none";
    setPull(0);
  }, []);

  useEffect(() => {
    const el = ref.current;
    if (!el || !isStandalone()) return;

    const onTouchStart = (e: TouchEvent) => {
      if (refreshing || e.touches.length !== 1) return;
      // Only arm at the very top; mid-scroll the gesture is just scrolling.
      if (el.scrollTop > 0) return;
      const t = e.touches[0];
      start.current = { x: t.clientX, y: t.clientY };
      axis.current = "none";
    };

    const onTouchMove = (e: TouchEvent) => {
      const from = start.current;
      if (!from || refreshing) return;

      const t = e.touches[0];
      const dy = t.clientY - from.y;
      const dx = t.clientX - from.x;

      if (axis.current === "none") {
        if (Math.abs(dy) < DIRECTION_LOCK_PX && Math.abs(dx) < DIRECTION_LOCK_PX) return;
        axis.current = Math.abs(dy) > Math.abs(dx) ? "vertical" : "horizontal";
        if (axis.current === "vertical" && hasScrolledAncestor(e.target, el)) {
          start.current = null;
          return;
        }
      }
      if (axis.current !== "vertical" || dy <= 0) {
        if (dy < 0) reset();
        return;
      }

      // Owning the gesture: without this the container scrolls instead.
      if (e.cancelable) e.preventDefault();
      setPull(Math.min(dy * RESISTANCE, MAX_PULL_PX));
    };

    const onTouchEnd = () => {
      if (!start.current || refreshing) return reset();
      const committed = pull >= THRESHOLD_PX;
      start.current = null;
      axis.current = "none";
      if (!committed) return setPull(0);
      setRefreshing(true);
      setPull(THRESHOLD_PX);
      refresh.current();
    };

    // preventDefault only works on a non-passive move listener, and browsers
    // default touchmove to passive.
    el.addEventListener("touchstart", onTouchStart, { passive: true });
    el.addEventListener("touchmove", onTouchMove, { passive: false });
    el.addEventListener("touchend", onTouchEnd, { passive: true });
    el.addEventListener("touchcancel", reset, { passive: true });
    return () => {
      el.removeEventListener("touchstart", onTouchStart);
      el.removeEventListener("touchmove", onTouchMove);
      el.removeEventListener("touchend", onTouchEnd);
      el.removeEventListener("touchcancel", reset);
    };
  }, [ref, pull, refreshing, reset]);

  return { pull, refreshing, armed: pull >= THRESHOLD_PX };
}

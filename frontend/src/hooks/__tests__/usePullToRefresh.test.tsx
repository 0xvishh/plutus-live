import { fireEvent, render, screen } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { usePullToRefresh } from "../usePullToRefresh";

/** The hook only arms in the installed webapp, so every test opts in. */
function stubDisplayMode(standalone: boolean) {
  vi.stubGlobal(
    "matchMedia",
    vi.fn((q: string) => ({
      matches: standalone && q.includes("standalone"),
      media: q,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      onchange: null,
      dispatchEvent: vi.fn(),
    })),
  );
}

function Harness({ onRefresh, tall = false }: { onRefresh: () => void; tall?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const { pull, refreshing, armed } = usePullToRefresh(ref, onRefresh);
  return (
    <div ref={ref} data-testid="scroller">
      <div data-testid="inner">content</div>
      <output data-testid="state">{`${Math.round(pull)}|${refreshing}|${armed}`}</output>
      {tall ? <div style={{ height: 2000 }} /> : null}
    </div>
  );
}

const state = () => screen.getByTestId("state").textContent;

function touch(el: HTMLElement, type: "touchStart" | "touchMove" | "touchEnd", y: number, x = 0) {
  const list = type === "touchEnd" ? [] : [{ clientX: x, clientY: y }];
  fireEvent[type](el, { touches: list, targetTouches: list, changedTouches: list });
}

describe("usePullToRefresh", () => {
  beforeEach(() => stubDisplayMode(true));
  afterEach(() => vi.unstubAllGlobals());

  it("refreshes once the pull passes the threshold", () => {
    const onRefresh = vi.fn();
    render(<Harness onRefresh={onRefresh} />);
    const el = screen.getByTestId("scroller");

    touch(el, "touchStart", 0);
    touch(el, "touchMove", 200); // 200 * 0.5 resistance = 100, past the 72 commit
    expect(state()).toBe("100|false|true");

    touch(el, "touchEnd", 200);
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });

  it("does not refresh on a pull that stops short", () => {
    const onRefresh = vi.fn();
    render(<Harness onRefresh={onRefresh} />);
    const el = screen.getByTestId("scroller");

    touch(el, "touchStart", 0);
    touch(el, "touchMove", 80); // 40px of travel -- under the threshold
    expect(state()).toBe("40|false|false");

    touch(el, "touchEnd", 80);
    expect(onRefresh).not.toHaveBeenCalled();
    expect(state()).toBe("0|false|false"); // springs back
  });

  it("ignores a sideways drag so tables can still scroll horizontally", () => {
    const onRefresh = vi.fn();
    render(<Harness onRefresh={onRefresh} />);
    const el = screen.getByTestId("scroller");

    touch(el, "touchStart", 0, 0);
    touch(el, "touchMove", 30, 200); // dx dominates
    touch(el, "touchEnd", 30, 200);

    expect(onRefresh).not.toHaveBeenCalled();
    expect(state()).toBe("0|false|false");
  });

  it("stays out of the way mid-scroll rather than refreshing under the reader", () => {
    const onRefresh = vi.fn();
    render(<Harness onRefresh={onRefresh} tall />);
    const el = screen.getByTestId("scroller");
    Object.defineProperty(el, "scrollTop", { value: 400, configurable: true });

    touch(el, "touchStart", 0);
    touch(el, "touchMove", 300);
    touch(el, "touchEnd", 300);

    expect(onRefresh).not.toHaveBeenCalled();
  });

  it("does nothing in a browser tab, which has the gesture already", () => {
    stubDisplayMode(false);
    const onRefresh = vi.fn();
    render(<Harness onRefresh={onRefresh} />);
    const el = screen.getByTestId("scroller");

    touch(el, "touchStart", 0);
    touch(el, "touchMove", 300);
    touch(el, "touchEnd", 300);

    expect(onRefresh).not.toHaveBeenCalled();
    expect(state()).toBe("0|false|false");
  });
});

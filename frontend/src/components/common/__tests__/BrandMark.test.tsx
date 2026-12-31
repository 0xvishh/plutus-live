import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import { BrandMark } from "../BrandMark";

describe("BrandMark", () => {
  it("inherits text color rather than baking in a palette", () => {
    const { container } = render(<BrandMark />);
    const svg = container.querySelector("svg");
    expect(svg?.innerHTML).toContain("currentColor");
    // The outgoing mark hardcoded an orange gradient; the Plutus mark must not.
    expect(svg?.innerHTML).not.toContain("linearGradient");
  });

  it("forwards className", () => {
    const { container } = render(<BrandMark className="h-8 w-8" />);
    expect(container.querySelector("svg")?.getAttribute("class")).toContain("h-8 w-8");
  });

  it("is hidden from the a11y tree (the wordmark beside it carries the name)", () => {
    const { container } = render(<BrandMark />);
    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });
});

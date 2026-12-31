import { describe, expect, it } from "vitest";
import { normalizeInlineMath, looksLikeMath } from "../inline-math";

describe("looksLikeMath", () => {
  it.each(["N", "r_i", "s_{daily}^2", "\\bar{r}", "\\ln(P_i / P_{i-1})", "\\sqrt{252}"])(
    "treats %s as math",
    (span) => expect(looksLikeMath(span)).toBe(true),
  );

  // The reason single-dollar math is off in the first place.
  it.each(["317.30", "150 to 120", "8.71", "1,250.00"])(
    "treats %s as money, not math",
    (span) => expect(looksLikeMath(span)).toBe(false),
  );
});

describe("normalizeInlineMath", () => {
  it("rewrites the shape that shipped raw to the user", () => {
    const input = "Number of return observations ($N$): $20$";
    // $N$ is math; $20$ is a bare number and stays put.
    expect(normalizeInlineMath(input)).toBe(
      "Number of return observations (\\(N\\)): $20$",
    );
  });

  it("rewrites a control sequence", () => {
    expect(normalizeInlineMath("mean $\\bar{r}$ is small")).toBe(
      "mean \\(\\bar{r}\\) is small",
    );
  });

  it("never touches a price range", () => {
    const money = "AAPL moved from $317.30 to $321.66 today.";
    expect(normalizeInlineMath(money)).toBe(money);
  });

  it("leaves fenced code alone", () => {
    const fenced = ["```bash", "echo $HOME and $USER", "```"].join("\n");
    expect(normalizeInlineMath(fenced)).toBe(fenced);
  });

  it("leaves display math alone", () => {
    const display = "$$\\frac{a}{b}$$";
    expect(normalizeInlineMath(display)).toBe(display);
  });

  it("is a no-op when there is no dollar sign at all", () => {
    expect(normalizeInlineMath("plain text")).toBe("plain text");
  });
});

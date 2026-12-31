/**
 * Convert single-dollar LaTeX to `\( … \)` without touching money.
 *
 * `remark-math` runs with `singleDollarTextMath: false` on purpose: this is a
 * finance app, and "$150 to $120" must never be parsed as math. But models
 * write inline math the common way — `$N$`, `$\bar{r}$`, `$\ln(P_i/P_{i-1})$`
 * — and with single-dollar parsing off those render as literal text, dollar
 * signs and all. That is exactly what shipped in a realized-volatility answer.
 *
 * Enabling single-dollar math would fix the LaTeX and break every price. So
 * instead the genuinely-mathy spans are rewritten to the unambiguous
 * `\( … \)` delimiters, which remark-math always parses, and everything that
 * looks like currency is left alone.
 *
 * A span is treated as math when it contains a LaTeX control sequence
 * (`\frac`, `\bar`, …) or reads as a bare symbol (`N`, `r_i`, `s^2`).
 * Currency never contains a backslash and always leads with a digit, so the
 * two sets do not overlap.
 */

// Spans between two single dollars, on one line, non-greedy. A span may not
// start or end with whitespace — "$5 and $7" would otherwise match as one.
const SINGLE_DOLLAR = /\$(?!\s)((?:[^$\n\\]|\\.)+?)(?<!\s)\$/g;

// A LaTeX control sequence: a backslash followed by letters, or by one of the
// common single-character escapes used in math.
const HAS_CONTROL_SEQUENCE = /\\(?:[A-Za-z]+|[{}_^%$&#])/;

// A bare mathematical symbol: letters with optional sub/superscripts and
// braces, no spaces. Matches `N`, `r_i`, `s_{daily}^2`; rejects `150`, `1.5m`.
const BARE_SYMBOL = /^[A-Za-z][A-Za-z0-9_^{}\\,'-]*$/;

/** True when the span between two dollars is math rather than an amount. */
export function looksLikeMath(span: string): boolean {
  if (!span) return false;
  if (HAS_CONTROL_SEQUENCE.test(span)) return true;
  // Anything starting with a digit is money or a plain number: "$317.30",
  // "150 to 120". A lone number is never worth rendering as math.
  if (/^[\d.,]/.test(span)) return false;
  return BARE_SYMBOL.test(span);
}

/**
 * Rewrite math-looking `$…$` spans to `\(…\)`, leaving currency untouched.
 *
 * Fenced code blocks are skipped entirely — a `$` inside a shell snippet or a
 * chart spec is not math and must survive verbatim.
 */
export function normalizeInlineMath(markdown: string): string {
  if (!markdown.includes("$")) return markdown;

  const lines = markdown.split("\n");
  let inFence = false;

  return lines
    .map((line) => {
      if (line.trimStart().startsWith("```")) {
        inFence = !inFence;
        return line;
      }
      if (inFence) return line;
      // Display math ($$…$$) already parses; leave those lines alone.
      if (line.includes("$$")) return line;

      return line.replace(SINGLE_DOLLAR, (whole, span: string) =>
        looksLikeMath(span) ? `\\(${span}\\)` : whole,
      );
    })
    .join("\n");
}

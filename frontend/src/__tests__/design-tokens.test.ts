import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const CSS = readFileSync(resolve(__dirname, "../index.css"), "utf8");

// Grab the body of the first `:root { ... }` block and the first `.dark { ... }`
// block. Both live inside `@layer base { ... }` with plain single-level braces,
// so a non-greedy match up to the first closing brace is enough.
function extractBlock(selector: string): string {
  const re = new RegExp(`${selector}\\s*\\{([^}]*)\\}`, "m");
  const match = CSS.match(re);
  if (!match) throw new Error(`Could not find ${selector} block in index.css`);
  return match[1];
}

const rootBlock = extractBlock(":root");
const darkBlock = extractBlock("\\.dark");

function tokenValue(block: string, name: string): string | null {
  const m = block.match(new RegExp(`--${name}:\\s*([^;]+);`));
  return m ? m[1].trim() : null;
}

// Every token DESIGN.md's "Tokens (HSL, light first)" table names.
const CORE_TOKENS = [
  "background",
  "foreground",
  "card",
  "card-foreground",
  "popover",
  "popover-foreground",
  "muted",
  "muted-foreground",
  "body",
  "border",
  "border-soft",
  "border-strong",
  "primary",
  "primary-active",
  "primary-foreground",
  "destructive",
  "success",
  "danger",
  "warning",
  "info",
  "radius",
  "radius-card",
];

// Every token DESIGN.md's "Timeline palette" table names.
const STAGE_TOKENS = [
  "stage-thinking",
  "stage-scanning",
  "stage-reading",
  "stage-writing",
  "stage-done",
];

describe("design tokens", () => {
  it.each([...CORE_TOKENS, ...STAGE_TOKENS])(
    "defines --%s in :root",
    (name) => {
      expect(tokenValue(rootBlock, name)).not.toBeNull();
    },
  );

  it.each([...CORE_TOKENS, ...STAGE_TOKENS])(
    "defines --%s in .dark",
    (name) => {
      expect(tokenValue(darkBlock, name)).not.toBeNull();
    },
  );

  // The drop-shadow ban that used to be asserted here is GONE, deliberately.
  // It belonged to the hairline-only Cursor direction; the app now follows
  // beUI's elevation and the composer is a soft raised slab. Re-adding a ban
  // here would quietly revert a design decision, so it is recorded as removed
  // rather than left as a passing-but-meaningless assertion.

  it("uses a pure white ground in light mode", () => {
    // Inverted from the original assertion, which required an off-white cream.
    // The cream belonged to the editorial direction that was rejected; the
    // reference standard is a pure white app whose hierarchy comes from
    // spacing and a two-step neutral grey, not from a tinted ground.
    const bg = tokenValue(rootBlock, "background");
    expect(bg).not.toBeNull();
    // HSL lightness is the third space-separated component, e.g. "0 0% 100%".
    const lightness = Number(bg!.split(/\s+/)[2].replace("%", ""));
    expect(lightness).toBe(100);
  });

  it("keeps the chrome free of any brand hue", () => {
    // Saturation is the second component. A tinted ground or ink is what made
    // earlier passes read as "designed at" rather than clean; the shell is
    // strictly neutral now and only data carries colour.
    for (const token of ["background", "foreground", "sidebar", "muted", "border"]) {
      const value = tokenValue(rootBlock, token);
      expect(value, `--${token} is missing`).not.toBeNull();
      const saturation = Number(value!.split(/\s+/)[1].replace("%", ""));
      expect(saturation, `--${token} should be neutral, got "${value}"`).toBe(0);
    }
  });

  it("keeps --foreground off pure black in light mode", () => {
    const fg = tokenValue(rootBlock, "foreground");
    expect(fg).not.toBeNull();
    const lightness = Number(fg!.split(/\s+/)[2].replace("%", ""));
    expect(lightness).toBeGreaterThan(0);
  });
});

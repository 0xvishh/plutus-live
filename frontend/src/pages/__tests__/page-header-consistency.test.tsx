import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

// Guards the header-consistency pass in PageHeader.tsx: every page under
// src/pages/ must render its <h1> through <PageHeader>, not hand-roll one.
// Twelve routes used to hand-roll their own — nine different class
// combinations and a decorative icon on one of them — which is exactly how
// this drifts again on the thirteenth page if nothing catches it.

const PAGES_DIR = join(dirname(fileURLToPath(import.meta.url)), "..");

// Pages deliberately left out of the PageHeader/PageShell pass:
const EXEMPT = new Set([
  // Full-height chat surface with its own scroll container and pinned
  // composer (flex flex-col h-full overflow-hidden). It has no page title
  // at all, so there is nothing for PageHeader to replace.
  "Agent.tsx",
  // Marketing/landing hero (centered h1, big CTA, "how it works" steps,
  // feature grid) — not a product work surface, so it keeps its own
  // typography rather than the dashboard-style PageHeader.
  "Home.tsx",
]);

const RAW_H1_PATTERN = /<h1[^>]*\bclassName=/;

function pageFiles(): string[] {
  return readdirSync(PAGES_DIR).filter((f) => f.endsWith(".tsx") && !f.includes(".test."));
}

describe("page header consistency", () => {
  const files = pageFiles();

  it("found the page files it expects to check", () => {
    // Sanity check on the harness itself: if this drops to zero, the glob
    // above is broken and every other assertion here is vacuously true.
    expect(files.length).toBeGreaterThan(5);
  });

  for (const file of files) {
    const skip = EXEMPT.has(file);
    (skip ? it.skip : it)(`${file} uses <PageHeader> instead of a hand-rolled <h1 className>`, () => {
      const source = readFileSync(join(PAGES_DIR, file), "utf8");
      expect(RAW_H1_PATTERN.test(source)).toBe(false);
      expect(source).toContain("PageHeader");
    });
  }
});

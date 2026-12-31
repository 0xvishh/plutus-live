import { describe, expect, it } from "vitest";
import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

const DIR = resolve(__dirname, "../locales");
// A stray (tracked, unreferenced) tsconfig.json lives in this directory —
// it is not a locale file and carries no branding strings, so it is
// excluded rather than treated as a seventh "locale".
const LOCALES = readdirSync(DIR).filter((f) => f.endsWith(".json") && f !== "tsconfig.json");

// Infrastructure identifiers that legitimately keep the old name: the CLI
// binary, the runtime directory, and env vars are contracts with the backend
// and the user's filesystem, not branding.
const INFRA = /~\/\.vibe-trading|vibe-trading [a-z]|`vibe-trading|VIBE_TRADING_/;

describe("branding", () => {
  it("ships at least the six known locales", () => {
    expect(LOCALES.length).toBeGreaterThanOrEqual(6);
  });

  it.each(LOCALES)("%s has no user-facing Vibe-Trading string", (file) => {
    const raw = readFileSync(resolve(DIR, file), "utf8");
    const offenders = raw
      .split("\n")
      .filter((line) => /Vibe-?Trading/i.test(line))
      .filter((line) => !INFRA.test(line));
    expect(offenders).toEqual([]);
  });

  it.each(LOCALES)("%s has no user-facing Plutus string", (file) => {
    const raw = readFileSync(resolve(DIR, file), "utf8");
    const offenders = raw.split("\n").filter((line) => /Plutus/i.test(line));
    expect(offenders).toEqual([]);
  });

  it.each(LOCALES)("%s names the product Vish somewhere", (file) => {
    expect(readFileSync(resolve(DIR, file), "utf8")).toMatch(/Vish/);
  });
});

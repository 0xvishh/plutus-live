import { describe, expect, it, beforeEach } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const BOOT = readFileSync(resolve(__dirname, "../../public/theme-boot.js"), "utf8");

function runBoot(saved: string | null, prefersDark: boolean) {
  document.documentElement.className = "";
  const store: Record<string, string> = {};
  if (saved !== null) store["qa-theme"] = saved;
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: { getItem: (k: string) => store[k] ?? null },
  });
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    value: () => ({ matches: prefersDark }),
  });
  new Function(BOOT)();
  return document.documentElement.classList.contains("dark");
}

describe("theme boot", () => {
  beforeEach(() => { document.documentElement.className = ""; });

  it("defaults to light when nothing is saved, even if the OS prefers dark", () => {
    expect(runBoot(null, true)).toBe(false);
  });

  it("honours an explicit saved dark choice", () => {
    expect(runBoot("dark", false)).toBe(true);
  });

  it("honours an explicit saved light choice", () => {
    expect(runBoot("light", true)).toBe(false);
  });
});

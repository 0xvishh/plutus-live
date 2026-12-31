# Plutus Rebrand + UI Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rename the app to Plutus, replace the entire frontend visual language with a premium "living quant trader" design, migrate all icons to Hugeicons, make light mode the default, add Portfolio and Signal Scan surfaces, and connect Google Gemini (via the existing GCP service account) as an LLM provider.

**Architecture:** Frontend is a Vite + React 19 + TypeScript SPA with Tailwind 3, ECharts, i18next (6 locales), zustand. There is **no existing design-system layer** — every component uses bespoke inline Tailwind. This plan builds a small primitive layer first, then migrates surfaces onto it. Backend is FastAPI (Python) with an OpenAI-compatible provider registry; Gemini arrives as a new `vertex` provider that mints service-account tokens against Vertex AI's OpenAI-compatible endpoint.

**Tech Stack:** React 19, TypeScript, Tailwind 3, ECharts 6, i18next, zustand, `@hugeicons/react` + `@hugeicons/core-free-icons`, Python/FastAPI/LangChain.

## Global Constraints

- **Design authority:** `DESIGN.md` at repo root is binding — tokens, motion vocabulary, refused patterns, the think→plan→execute thesis. `PRODUCT.md` is binding for product truth.
- **Trade execution is permanently out of scope.** No order-placing UI, no "Buy"/"Sell" action buttons that submit anything. Signals are research output. Never add an execution affordance anywhere.
- **Never weaken the mandate gate or kill switch.** These are existing safety primitives; UI may display and surface them but must not add bypass paths.
- **Light mode is the default** when the user has expressed no preference. Dark mode stays fully supported.
- **Icons: Hugeicons only.** `lucide-react` is removed from `package.json` at the end of the migration. No mixed icon families.
- **Name:** "Plutus" everywhere the app said "Vibe-Trading" in user-facing strings. Do NOT rename Python package paths, the `vibe-trading` CLI binary, `~/.vibe-trading/` runtime dirs, or `VIBE_TRADING_*` env vars — those are infrastructure contracts, not branding.
- **Preserve all existing functionality.** This is a redesign, not a rewrite. Every route, every feature, every API call keeps working. Tests that exist must keep passing.
- **Numeric data uses `tabular-nums`** and JetBrains Mono only where column alignment matters — never mono as a "technical" costume.
- **Accessibility floor:** keyboard focus visible on every interactive element, body text ≥4.5:1 contrast, `prefers-reduced-motion` collapses all motion to instant state swaps, RTL (Arabic locale) keeps working.
- Run `cd frontend && npm run build` after any task touching frontend code; it must pass. Run `npm run test:run` for tasks touching tested files.

---

### Task 1: Design tokens + Tailwind config

**Files:**
- Modify: `frontend/src/index.css` (`:root` and `.dark` blocks)
- Modify: `frontend/tailwind.config.ts`
- Modify: `frontend/index.html` (the inline `html{background}` / `html.dark{background}` boot styles must match the new tokens or the page flashes the old color on load)
- Modify: `frontend/public/theme-boot.js` (light default)
- Test: `frontend/src/__tests__/theme-boot.test.ts` (create if absent)

**Interfaces:**
- Produces: the CSS custom-property names every later task styles against. Names stay identical to today's (`--background`, `--foreground`, `--card`, `--popover`, `--muted`, `--primary`, `--border`, `--radius`, `--success`, `--danger`, `--warning`, `--info`, chart tokens) — **only the values change**, plus three new ones: `--shadow-sm`, `--shadow-md`, `--ring`.

- [ ] **Step 1: Write the failing test for the light-mode default**

`theme-boot.js` currently falls back to the OS `prefers-color-scheme` when no choice is saved. Per DESIGN.md the no-preference fallback must be **light**. Create `frontend/src/__tests__/theme-boot.test.ts`:

```ts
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
```

- [ ] **Step 2: Run it and watch the first case fail**

Run: `cd frontend && npx vitest run src/__tests__/theme-boot.test.ts`
Expected: FAIL — "defaults to light" gets `true` because the current script consults `prefers-color-scheme`.

- [ ] **Step 3: Make light the default in `theme-boot.js`**

Replace the whole file with:

```js
(() => {
  const root = document.documentElement;
  let savedTheme = null;

  try {
    savedTheme = window.localStorage.getItem("qa-theme");
  } catch {
    // Storage can be unavailable in restricted iframes and WebViews.
  }

  // Light is the product default; the OS preference is deliberately NOT
  // consulted. Dark ships only when the user picks it in-app.
  const dark = savedTheme === "dark";
  root.classList.toggle("dark", dark);
  root.style.colorScheme = dark ? "dark" : "light";
})();
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd frontend && npx vitest run src/__tests__/theme-boot.test.ts`
Expected: PASS (3/3)

- [ ] **Step 5: Replace the token values in `index.css`**

In the `:root` block, replace the existing light values with (keep every comment that still applies, keep the block ordering):

```css
:root {
  /* Light: warm off-white ground, warm ink. Not cold blue-gray. */
  --background: 40 20% 98%;
  --foreground: 30 15% 12%;
  --card: 0 0% 100%;
  --card-foreground: 30 15% 12%;
  --popover: 0 0% 100%;
  --popover-foreground: 30 15% 12%;

  /* Antique bronze-gold — the single accent. Primary actions, current
     selection, and state indicators only; never decoration. */
  --primary: 38 58% 40%;
  --primary-foreground: 0 0% 100%;

  --muted: 35 16% 93%;
  --muted-foreground: 30 10% 45%;
  --destructive: 0 72% 50%;
  --destructive-foreground: 0 0% 100%;
  --border: 32 14% 88%;
  --ring: 38 58% 40%;
  --radius: 0.5rem;

  --success: 142 60% 36%;
  --danger: 0 72% 50%;
  --warning: 38 85% 48%;
  --info: 217 75% 52%;

  --shadow-sm: 0 1px 2px hsl(30 15% 12% / 0.04), 0 1px 1px hsl(30 15% 12% / 0.03);
  --shadow-md: 0 4px 16px hsl(30 15% 12% / 0.08), 0 1px 2px hsl(30 15% 12% / 0.04);

  --chart-grid: 32 14% 90%;
  --chart-text: 30 10% 45%;
  --chart-axis: 32 14% 82%;
  --chart-compare-a: #8a6d2f;
  --chart-compare-b: #3f6ea8;
}
```

And the `.dark` block — same warm hue family, ≥5 lightness points between adjacent surfaces:

```css
.dark {
  --background: 30 12% 7%;
  --foreground: 35 12% 92%;
  --card: 30 11% 12%;
  --card-foreground: 35 12% 92%;
  --popover: 30 11% 15%;
  --popover-foreground: 35 12% 92%;

  --primary: 38 62% 56%;
  --primary-foreground: 30 15% 10%;

  --muted: 30 10% 19%;
  --muted-foreground: 33 10% 62%;
  --destructive: 0 62% 52%;
  --destructive-foreground: 0 0% 100%;
  --border: 30 9% 26%;
  --ring: 38 62% 56%;

  --success: 142 52% 45%;
  --danger: 0 62% 52%;
  --warning: 38 85% 55%;
  --info: 217 75% 62%;

  --shadow-sm: 0 1px 2px hsl(0 0% 0% / 0.30), 0 1px 1px hsl(0 0% 0% / 0.24);
  --shadow-md: 0 4px 16px hsl(0 0% 0% / 0.40), 0 1px 2px hsl(0 0% 0% / 0.28);

  --chart-grid: 30 10% 17%;
  --chart-text: 33 10% 58%;
  --chart-axis: 30 9% 28%;
  --chart-compare-a: #d8ae5c;
  --chart-compare-b: #7aa6d8;
}
```

- [ ] **Step 6: Add the new tokens to `tailwind.config.ts`**

Extend the existing config — add `ring` to colors, `boxShadow`, and a `fontVariantNumeric`-friendly setup. Keep everything already there:

```ts
      colors: {
        border: "hsl(var(--border))",
        ring: "hsl(var(--ring))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        muted: { DEFAULT: "hsl(var(--muted))", foreground: "hsl(var(--muted-foreground))" },
        primary: { DEFAULT: "hsl(var(--primary))", foreground: "hsl(var(--primary-foreground))" },
        destructive: { DEFAULT: "hsl(var(--destructive))", foreground: "hsl(var(--destructive-foreground))" },
        card: { DEFAULT: "hsl(var(--card))", foreground: "hsl(var(--card-foreground))" },
        popover: { DEFAULT: "hsl(var(--popover))", foreground: "hsl(var(--popover-foreground))" },
        success: "hsl(var(--success))",
        danger: "hsl(var(--danger))",
        warning: "hsl(var(--warning))",
        info: "hsl(var(--info))",
      },
      boxShadow: {
        sm: "var(--shadow-sm)",
        md: "var(--shadow-md)",
      },
```

- [ ] **Step 7: Sync the boot background in `index.html`**

The inline `<style>` has `html { background-color: hsl(220 20% 98%); }` and `html.dark { background-color: hsl(220 20% 5%); }`. These exist to prevent a flash before CSS loads, so they must track the new tokens:

```html
      html { background-color: hsl(40 20% 98%); }
      html.dark { background-color: hsl(30 12% 7%); }
```

- [ ] **Step 8: Add the live-state motion vocabulary to `index.css`**

Append after the existing `msg-enter` block (this is the DESIGN.md signature-motion contract that Task 6 consumes):

```css
/* Working-trace motion — the app's one authored moment. Used ONLY where the
   agent is genuinely thinking; never as ambient decoration. */
@keyframes trace-step-enter {
  from { opacity: 0; transform: translateY(6px) scale(0.98); }
}
.trace-step-enter { animation: trace-step-enter 260ms cubic-bezier(0.16, 1, 0.3, 1) both; }

@keyframes trace-breathe {
  0%, 100% { opacity: 0.5; }
  50%      { opacity: 1; }
}
.trace-breathe { animation: trace-breathe 1.6s ease-in-out infinite; }

@keyframes value-settle {
  from { opacity: 0; transform: scale(0.96); }
}
.value-settle { animation: value-settle 200ms cubic-bezier(0.16, 1, 0.3, 1) both; }

@media (prefers-reduced-motion: reduce) {
  .trace-step-enter,
  .trace-breathe,
  .value-settle { animation: none; }
}

/* Digits must not jitter between rows or across live updates. */
.tabular { font-variant-numeric: tabular-nums; }
```

- [ ] **Step 9: Theme the browser surfaces**

DESIGN.md's craft floor calls these out specifically. Replace the existing `::-webkit-scrollbar` block inside `@layer base` and add selection + focus theming:

```css
  ::-webkit-scrollbar { width: 8px; height: 8px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb {
    background: hsl(var(--border));
    border-radius: 4px;
    border: 2px solid transparent;
    background-clip: content-box;
  }
  ::-webkit-scrollbar-thumb:hover { background: hsl(var(--muted-foreground) / 0.5); background-clip: content-box; }

  ::selection { background: hsl(var(--primary) / 0.18); color: hsl(var(--foreground)); }
  :root { accent-color: hsl(var(--primary)); caret-color: hsl(var(--primary)); }

  :focus-visible { outline: 2px solid hsl(var(--ring)); outline-offset: 2px; }
```

- [ ] **Step 10: Verify the build and full test suite**

Run: `cd frontend && npm run build && npm run test:run`
Expected: build succeeds; test suite has no NEW failures versus the pre-task baseline (record the baseline first with `npm run test:run` before Step 5 if you haven't).

- [ ] **Step 11: Commit**

```bash
git add frontend/src/index.css frontend/tailwind.config.ts frontend/index.html frontend/public/theme-boot.js frontend/src/__tests__/theme-boot.test.ts
git commit -m "feat(design): Plutus token system, warm palette, light default"
```

---

### Task 2: Hugeicons migration

**Files:**
- Modify: `frontend/package.json` (add `@hugeicons/react` + `@hugeicons/core-free-icons`, remove `lucide-react`)
- Create: `frontend/src/lib/icons.tsx` (the single icon surface every component imports from)
- Test: `frontend/src/lib/__tests__/icons.test.tsx`
- Modify: every file listed in the icon inventory below

**Interfaces:**
- Produces: `frontend/src/lib/icons.tsx` exporting one React component per icon name, each with the signature `({ className }: { className?: string }) => JSX.Element`. **Export names are the same 58 names the codebase already uses** (`Activity`, `AlertTriangle`, `ArrowDown`, …). This makes every consumer a one-line import-source swap rather than a rename, and it means a future icon-library change touches one file.

**Why a wrapper module:** the audit found icons imported directly from `"lucide-react"` in 47 files with no indirection. Adding the indirection now is what makes this migration (and any future one) a single-file change.

- [ ] **Step 1: Install the packages**

```bash
cd frontend && npm install @hugeicons/react @hugeicons/core-free-icons
```

- [ ] **Step 2: Discover the real export names**

The mapping below is a *proposal*; Hugeicons' free-icon export names must be verified against the installed package, not assumed. Run:

```bash
cd frontend && node -e "const i=require('@hugeicons/core-free-icons'); const n=Object.keys(i); console.log('total', n.length); console.log(n.filter(k=>/Activity|Alert|Arrow|Chart|Bot|Calendar|Check|Chevron|Clock|Copy|Database|Download|File|Search|Send|Setting|Shield|Play|Plus|Trash|User|Wifi|Cancel|Loading|Sun|Moon/i.test(k)).join('\n'))"
```

Use the real names. Where a proposed name does not exist, pick the closest Hugeicons equivalent that carries the same meaning and note the substitution in the commit body. **Do not invent export names** — a wrong name is a build error at best and a blank icon at worst.

- [ ] **Step 3: Write the failing test**

Create `frontend/src/lib/__tests__/icons.test.tsx`. This test is the guard that the wrapper actually covers every icon the app uses:

```tsx
import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import * as icons from "../icons";

// Every icon name the application imports. Derived from the pre-migration
// audit of lucide-react imports; a component needing a new icon adds it here
// and to icons.tsx together.
const REQUIRED = [
  "Activity", "AlertTriangle", "ArrowDown", "ArrowLeft", "ArrowLeftRight",
  "ArrowRight", "Ban", "BarChart3", "Bot", "CalendarClock", "CalendarRange",
  "CandlestickChart", "Check", "CheckCircle2", "ChevronDown", "ChevronRight",
  "ChevronsLeft", "ChevronsRight", "Circle", "CircleDot", "CircleSlash",
  "Clock", "Clock3", "Code2", "Copy", "Cpu", "Database", "Download",
  "ExternalLink", "FileCheck2", "FileText", "Fingerprint", "FlaskConical",
  "Gauge", "Gem", "GitCompare", "Globe", "Grid3x3", "KeyRound", "Landmark",
  "Languages", "LayoutDashboard", "Library", "LineChart", "List", "Loader2",
  "MessageSquare", "MessageSquareMore", "MessageSquarePlus", "Moon",
  "NotebookPen", "Octagon", "OctagonX", "Paperclip", "Pencil", "Play",
  "PlugZap", "Plus", "Power", "RefreshCw", "RotateCcw", "Save", "Search",
  "SearchCheck", "SearchCode", "Send", "Server", "Settings", "ShieldAlert",
  "ShieldCheck", "ShieldOff", "Sigma", "SlidersHorizontal", "Sparkles",
  "Square", "Sun", "Target", "Trash2", "TrendingUp", "UserCircle2", "Users",
  "Wallet", "Wifi", "WifiOff", "X", "XCircle", "Zap",
] as const;

describe("icon surface", () => {
  it.each(REQUIRED)("exports %s", (name) => {
    expect(icons[name as keyof typeof icons]).toBeTypeOf("function");
  });

  it("renders an svg and forwards className", () => {
    const { container } = render(<icons.Activity className="h-4 w-4 text-primary" />);
    const svg = container.querySelector("svg");
    expect(svg).not.toBeNull();
    expect(svg?.getAttribute("class")).toContain("h-4 w-4 text-primary");
  });

  it("marks icons aria-hidden so they are not announced", () => {
    const { container } = render(<icons.Activity />);
    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
  });
});
```

- [ ] **Step 4: Run it and watch it fail**

Run: `cd frontend && npx vitest run src/lib/__tests__/icons.test.tsx`
Expected: FAIL — `../icons` does not exist.

- [ ] **Step 5: Write `frontend/src/lib/icons.tsx`**

One `makeIcon` helper plus 87 named exports. Structure:

```tsx
import { HugeiconsIcon } from "@hugeicons/react";
import {
  Activity01Icon,
  Alert02Icon,
  /* …the verified names from Step 2… */
} from "@hugeicons/core-free-icons";

type IconProps = { className?: string };

/**
 * Icons are decorative here: every one sits beside a text label or inside a
 * control that carries its own accessible name, so they are hidden from the
 * a11y tree rather than announced twice.
 */
function makeIcon(icon: unknown) {
  return function Icon({ className = "h-4 w-4" }: IconProps) {
    return (
      <HugeiconsIcon
        icon={icon as never}
        className={className}
        strokeWidth={1.8}
        aria-hidden="true"
      />
    );
  };
}

export const Activity = makeIcon(Activity01Icon);
export const AlertTriangle = makeIcon(Alert02Icon);
/* …one export per name in the REQUIRED list… */
```

Notes:
- `strokeWidth={1.8}` is the app-wide stroke weight from DESIGN.md — set once here, never per-call.
- `Loader2` is the spinner; consumers apply `animate-spin` via `className`, so the wrapper must not hardcode rotation.
- Default `className` is `"h-4 w-4"` to match the dominant existing usage.

- [ ] **Step 6: Run the test to verify it passes**

Run: `cd frontend && npx vitest run src/lib/__tests__/icons.test.tsx`
Expected: PASS

- [ ] **Step 7: Repoint every consumer**

For each file that imports from `"lucide-react"`, change only the import source:

```bash
cd frontend && grep -rl '"lucide-react"' src --include=*.tsx --include=*.ts
```

For every hit, rewrite `from "lucide-react"` → `from "@/lib/icons"`. The named imports themselves stay identical. Two exceptions to check by hand:
- `Settings` is both an icon and a page component name in `Layout.tsx` — confirm the existing import alias still resolves.
- Any file importing a lucide *type* (e.g. `LucideIcon`) needs that type replaced with `(props: { className?: string }) => JSX.Element`.

- [ ] **Step 8: Remove lucide-react**

```bash
cd frontend && npm uninstall lucide-react
grep -rn "lucide" src package.json || echo "clean"
```
Expected: `clean`.

- [ ] **Step 9: Build and test**

Run: `cd frontend && npm run build && npm run test:run`
Expected: build succeeds, no new test failures. A blank-looking icon is a *silent* failure the build won't catch — spot-check the rendered app in Task 12's verification pass.

- [ ] **Step 10: Commit**

```bash
git add -A frontend
git commit -m "feat(design): migrate all icons to Hugeicons behind one surface"
```

---

### Task 3: Rebrand to Plutus — assets and strings

**Files:**
- Create: `frontend/public/favicon.svg`, `frontend/public/favicon-32.png`, `frontend/public/favicon-180.png`
- Modify: `frontend/src/components/common/BrandMark.tsx`
- Modify: `frontend/index.html` (title, description, icon links)
- Modify: `frontend/src/components/layout/Layout.tsx` (3 branding strings, lines ~108/118/123)
- Modify: `frontend/src/i18n/locales/{en,zh-CN,ja,ko,es,ar}.json`
- Modify: `frontend/package.json` (`"name": "plutus-frontend"`)
- Test: `frontend/src/components/common/__tests__/BrandMark.test.tsx`, `frontend/src/i18n/__tests__/branding.test.ts`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `BrandMark` keeps its existing signature `({ className }: { className?: string })` so `Layout`, `WelcomeScreen`, and `AgentAvatar` need no change.

**Source asset:** `/Users/vishruthsk/Downloads/pluto-planet.png` — a 512×512 flat monochrome Pluto glyph (dark charcoal disc, white cutouts for the Tombaugh Regio "heart" and craters). It is already reduced to a single-color silhouette, which is exactly what a mark needs.

- [ ] **Step 1: Produce the SVG mark**

Trace the PNG to a clean SVG path. Try in order and use the first that is available:

```bash
which potrace || brew list potrace 2>/dev/null
# potrace needs a bitmap: sips -s format bmp ~/Downloads/pluto-planet.png --out /tmp/pluto.bmp
# then: potrace /tmp/pluto.bmp -s -o /tmp/pluto.svg
```

If no tracer is available, hand-author the SVG instead: a `viewBox="0 0 32 32"` disc with the heart-shaped region and craters as `fill-rule="evenodd"` subpaths. Either way the result must:
- use a **single path** with `fill="currentColor"` so the mark inherits text color and themes for free (this is why the flat source matters — no gradient, unlike the outgoing candlestick mark);
- render legibly at 20px (the sidebar size). Simplify crater detail until it does; at 20px, three craters read better than six.

Save as `frontend/public/favicon.svg`.

- [ ] **Step 2: Produce the raster favicons**

```bash
sips -z 32 32 ~/Downloads/pluto-planet.png --out frontend/public/favicon-32.png
sips -z 180 180 ~/Downloads/pluto-planet.png --out frontend/public/favicon-180.png
```

- [ ] **Step 3: Write the failing BrandMark test**

Create `frontend/src/components/common/__tests__/BrandMark.test.tsx`:

```tsx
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
```

- [ ] **Step 4: Run it and watch it fail**

Run: `cd frontend && npx vitest run src/components/common/__tests__/BrandMark.test.tsx`
Expected: FAIL on the `linearGradient` assertion — the current mark is an orange gradient rect.

- [ ] **Step 5: Rewrite `BrandMark.tsx`**

Same signature, Pluto path, `currentColor`:

```tsx
export function BrandMark({ className = "h-6 w-6" }: { className?: string }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 32 32"
      className={className}
      aria-hidden="true"
    >
      {/* Pluto: disc with the Tombaugh Regio sweep and craters knocked out.
          fill-rule=evenodd makes the cutouts holes rather than overpaints. */}
      <path fillRule="evenodd" clipRule="evenodd" fill="currentColor" d="…traced path…" />
    </svg>
  );
}
```

- [ ] **Step 6: Run the test to verify it passes**

Run: `cd frontend && npx vitest run src/components/common/__tests__/BrandMark.test.tsx`
Expected: PASS

- [ ] **Step 7: Write the failing branding test**

Create `frontend/src/i18n/__tests__/branding.test.ts`. This is the structural guard that the rename doesn't rot — it derives truth from the locale files rather than pinning a count:

```ts
import { describe, expect, it } from "vitest";
import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

const DIR = resolve(__dirname, "../locales");
const LOCALES = readdirSync(DIR).filter((f) => f.endsWith(".json"));

// Infrastructure identifiers that legitimately keep the old name: the CLI
// binary, the runtime directory, and env vars are contracts with the backend
// and the user's filesystem, not branding.
const INFRA = /~\/\.vibe-trading|vibe-trading [a-z]|VIBE_TRADING_/;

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

  it.each(LOCALES)("%s names the product Plutus somewhere", (file) => {
    expect(readFileSync(resolve(DIR, file), "utf8")).toMatch(/Plutus/);
  });
});
```

- [ ] **Step 8: Run it and watch it fail**

Run: `cd frontend && npx vitest run src/i18n/__tests__/branding.test.ts`
Expected: FAIL — every locale still says "Vibe-Trading".

- [ ] **Step 9: Rename across the locales and Layout**

In all six locale JSONs replace user-facing "Vibe-Trading" with "Plutus". **Leave untouched**: `~/.vibe-trading/etoro.json`, any `vibe-trading connector …` CLI instruction, and `VIBE_TRADING_*` env var names — the test above encodes exactly this boundary.

In `Layout.tsx`, the three hardcoded strings at ~108, ~118, ~123 become "Plutus" / "Plutus sidebar".

- [ ] **Step 10: Run the test to verify it passes**

Run: `cd frontend && npx vitest run src/i18n/__tests__/branding.test.ts`
Expected: PASS

- [ ] **Step 11: Update `index.html` head and `package.json` name**

```html
    <title>Plutus — your quant research agent</title>
    <link rel="icon" type="image/svg+xml" href="/favicon.svg" />
    <link rel="icon" type="image/png" sizes="32x32" href="/favicon-32.png" />
    <link rel="apple-touch-icon" href="/favicon-180.png" />
    <meta name="description" content="Plutus — a live quant research agent. Scans the S&P 500, runs your signals, reads your portfolio, and screens every idea through a trading-psychology bias check." />
```

`package.json`: `"name": "plutus-frontend"`.

- [ ] **Step 12: Build, test, commit**

```bash
cd frontend && npm run build && npm run test:run
git add -A frontend
git commit -m "feat(brand): rename to Plutus, new Pluto mark and favicons"
```

---

### Task 4: UI primitives

**Files:**
- Create: `frontend/src/components/ui/Button.tsx`, `Card.tsx`, `Input.tsx`, `Badge.tsx`, `Panel.tsx`, `EmptyState.tsx`, `index.ts`
- Test: `frontend/src/components/ui/__tests__/primitives.test.tsx`

**Interfaces:**
- Consumes: tokens from Task 1, icons from Task 2.
- Produces — every later task imports from `@/components/ui`:
  - `Button({ variant?: "primary" | "secondary" | "ghost" | "danger", size?: "sm" | "md", loading?: boolean, ...ButtonHTMLAttributes })`
  - `Card({ className?, children })` — the standard bordered surface. **Never nest a Card in a Card** (DESIGN.md refuses it).
  - `Panel({ title, action?, className?, children })` — Card plus a header row; the workhorse container for page sections.
  - `Input({ ...InputHTMLAttributes })` and `Textarea`
  - `Badge({ tone?: "neutral" | "success" | "danger" | "warning" | "info" | "primary", children })`
  - `EmptyState({ icon, title, hint?, action? })` — teaches the interface, never a bare "Nothing here."

The audit found ~58 files of bespoke Tailwind with no shared layer. These six primitives cover the overwhelming majority of that repetition. **Do not build a primitive nothing consumes** — this list is the floor, and anything beyond it needs a real second caller first.

- [ ] **Step 1: Write the failing test**

Create `frontend/src/components/ui/__tests__/primitives.test.tsx`:

```tsx
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Badge, Button, Card, EmptyState, Input, Panel } from "..";
import { Activity } from "@/lib/icons";

describe("Button", () => {
  it("calls onClick", async () => {
    const onClick = vi.fn();
    render(<Button onClick={onClick}>Run scan</Button>);
    await userEvent.click(screen.getByRole("button", { name: "Run scan" }));
    expect(onClick).toHaveBeenCalledOnce();
  });

  it("is disabled and shows a spinner while loading", () => {
    const { container } = render(<Button loading>Run scan</Button>);
    expect(screen.getByRole("button")).toBeDisabled();
    expect(container.querySelector(".animate-spin")).not.toBeNull();
  });

  it("does not fire onClick while loading", async () => {
    const onClick = vi.fn();
    render(<Button loading onClick={onClick}>Run scan</Button>);
    await userEvent.click(screen.getByRole("button"));
    expect(onClick).not.toHaveBeenCalled();
  });

  it("keeps an accessible name while loading", () => {
    render(<Button loading>Run scan</Button>);
    expect(screen.getByRole("button", { name: /run scan/i })).toBeInTheDocument();
  });
});

describe("Panel", () => {
  it("renders its title and children", () => {
    render(<Panel title="Exposure"><p>body</p></Panel>);
    expect(screen.getByText("Exposure")).toBeInTheDocument();
    expect(screen.getByText("body")).toBeInTheDocument();
  });
});

describe("Badge", () => {
  it("renders its tone as a class, not an inline style", () => {
    const { container } = render(<Badge tone="success">live</Badge>);
    expect(container.firstElementChild?.className).toMatch(/success/);
  });
});

describe("EmptyState", () => {
  it("teaches rather than just reporting emptiness", () => {
    render(<EmptyState icon={Activity} title="No scans yet" hint="Run one from the Agent." />);
    expect(screen.getByText("No scans yet")).toBeInTheDocument();
    expect(screen.getByText("Run one from the Agent.")).toBeInTheDocument();
  });
});

describe("Card", () => {
  it("forwards className", () => {
    const { container } = render(<Card className="mt-4">x</Card>);
    expect(container.firstElementChild?.className).toContain("mt-4");
  });
});

describe("Input", () => {
  it("accepts typing", async () => {
    render(<Input aria-label="ticker" />);
    await userEvent.type(screen.getByLabelText("ticker"), "AAPL");
    expect(screen.getByLabelText("ticker")).toHaveValue("AAPL");
  });
});
```

- [ ] **Step 2: Run it and watch it fail**

Run: `cd frontend && npx vitest run src/components/ui/__tests__/primitives.test.tsx`
Expected: FAIL — the module does not exist.

- [ ] **Step 3: Implement the primitives**

Each is small. `Button` carries the DESIGN.md press affordance (`active:scale-[0.97]`), a visible focus ring, and the full state set:

```tsx
// Button.tsx
import type { ButtonHTMLAttributes } from "react";
import { cn } from "@/lib/utils";
import { Loader2 } from "@/lib/icons";

type Variant = "primary" | "secondary" | "ghost" | "danger";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-primary text-primary-foreground hover:bg-primary/90",
  secondary: "bg-card text-foreground border border-border hover:bg-muted",
  ghost: "text-muted-foreground hover:bg-muted hover:text-foreground",
  danger: "bg-danger text-white hover:bg-danger/90",
};

export function Button({
  variant = "primary",
  size = "md",
  loading = false,
  className,
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: "sm" | "md";
  loading?: boolean;
}) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={cn(
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium",
        "transition-[background-color,transform,opacity] duration-150 ease-out",
        "active:scale-[0.97] disabled:pointer-events-none disabled:opacity-50",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background",
        size === "sm" ? "h-7 px-2.5 text-xs" : "h-9 px-3.5 text-[13px]",
        VARIANTS[variant],
        className,
      )}
    >
      {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
      {children}
    </button>
  );
}
```

`Card`/`Panel` use `bg-card border border-border rounded-lg`; `Panel` adds a header row with the title at `text-[13px] font-medium` and an optional right-aligned `action` slot. `Badge` maps tone → `bg-<tone>/10 text-<tone>`. `Input` gets the same focus ring as `Button`. `EmptyState` centers icon + title + hint + optional action.

`index.ts` re-exports all six.

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd frontend && npx vitest run src/components/ui/__tests__/primitives.test.tsx`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/ui
git commit -m "feat(design): Button/Card/Panel/Input/Badge/EmptyState primitives"
```

---

### Task 5: App shell redesign

**Files:**
- Modify: `frontend/src/components/layout/Layout.tsx` (458 lines)
- Modify: `frontend/src/components/layout/ConnectionBanner.tsx`
- Modify: `frontend/src/components/layout/__tests__/Layout.test.tsx`
- Modify: `frontend/src/i18n/locales/*.json` (nav labels for two new entries)

**Interfaces:**
- Consumes: `@/components/ui`, `@/lib/icons`, `BrandMark`.
- Produces: the nav array shape every route depends on. **Two new nav entries land here**: `/portfolio` (Task 8) and `/signal-scan` (Task 9). Add them to `NAV` and to all six locale files in this task; the routes themselves arrive in Tasks 8-9, so add the routes to `router.tsx` in those tasks — **a nav entry pointing at a missing route is a broken link, so gate this step**: add the nav entries only after confirming with the controller that Tasks 8 and 9 are in the same branch.

- [ ] **Step 1: Read the existing test to learn what behavior is pinned**

Run: `cd frontend && cat src/components/layout/__tests__/Layout.test.tsx`

The existing suite covers nav rendering, the session list, rename/delete, and the collapse toggle. **All of it must keep passing** — this is a visual redesign, not a behavior change. Only assertions that pin the literal string "Vibe-Trading" may change (Task 3 already handled those).

- [ ] **Step 2: Restyle the sidebar**

Keep every behavior: collapse/expand + localStorage persistence, session list with rename/delete, streaming spinner, language switcher, dark-mode toggle, skip-to-main link, RTL support.

Change the surface per DESIGN.md:
- Sidebar sits on `bg-card` with `border-e border-border`; the main pane on `bg-background`. The warm palette makes this two-tone read as a real panel rather than a seam.
- Brand row: `BrandMark` at `h-5 w-5` in `text-primary`, wordmark "Plutus" at `text-[15px] font-semibold tracking-[-0.02em]`.
- **One selection vocabulary.** The nav's active state and the session list's active state must look the same. The session list currently uses `border-s-2 border-s-primary`; DESIGN.md refuses the colored side-border, so both become `bg-primary/10 text-primary font-medium`.
- Nav rows get `transition-colors duration-150` and a real hover (`hover:bg-muted/60`).

- [ ] **Step 3: Add a live-state indicator to the shell**

This is the "alive" thesis made visible in the chrome. In the sidebar footer, above the version stamp, show a single line reflecting real agent state from `useAgentStore`:
- when `streamingSessionId` is set → a `trace-breathe` dot in `--primary` + "Thinking";
- when the SSE status is connected and nothing is streaming → a static dot in `--success` + "Idle";
- when disconnected → a dot in `--danger` + "Offline".

**This must reflect genuine state only** — DESIGN.md forbids ambient fake activity. The store already exposes `sseStatus` and `streamingSessionId`; use them, add no new polling.

- [ ] **Step 4: Restyle `ConnectionBanner`**

Keep the retry logic untouched. Restyle to `bg-warning/10 text-warning border-b border-warning/20`, `text-xs`, icon at `h-3.5 w-3.5`.

- [ ] **Step 5: Run the layout suite**

Run: `cd frontend && npx vitest run src/components/layout`
Expected: PASS with no assertions deleted. If a test fails because a class string changed, the test was asserting on styling — rewrite that assertion to target behavior (role, label, state) instead of the class.

- [ ] **Step 6: Build, then commit**

```bash
cd frontend && npm run build
git add frontend/src/components/layout frontend/src/i18n
git commit -m "feat(design): Plutus app shell — two-tone panel, unified selection, live-state indicator"
```

---

### Task 6: The working trace — the signature surface

**Files:**
- Modify: `frontend/src/components/chat/ThinkingTimeline.tsx` (84 lines)
- Modify: `frontend/src/components/chat/ActivityLine.tsx` (204 lines)
- Modify: `frontend/src/components/chat/ToolProgressIndicator.tsx` (301 lines)
- Modify: `frontend/src/components/chat/ModelRuntimeBar.tsx` (54 lines)
- Test: `frontend/src/components/chat/__tests__/ThinkingTimeline.test.tsx` (extend if present, create if not)

**Interfaces:**
- Consumes: the `.trace-step-enter` / `.trace-breathe` / `.value-settle` classes from Task 1, `@/components/ui`, `@/lib/icons`.
- Produces: no new exports — this restyles existing components in place.

This is the app's one authored moment (DESIGN.md). The agent's reasoning is the content, and it earns room to be read.

- [ ] **Step 1: Write the failing test for state vocabulary**

The four live states must be visually distinct and driven by real status, not decoration. Create/extend `ThinkingTimeline.test.tsx`:

```tsx
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { ActivityLine } from "../ActivityLine";

describe("ActivityLine live state", () => {
  it("breathes only while running", () => {
    const { container, rerender } = render(
      <ActivityLine status="running" label="Fetching AAPL" />,
    );
    expect(container.querySelector(".trace-breathe")).not.toBeNull();

    rerender(<ActivityLine status="done" label="Fetching AAPL" />);
    expect(container.querySelector(".trace-breathe")).toBeNull();
  });

  it("surfaces the error text on a failed step", () => {
    render(<ActivityLine status="failed" label="Fetching AAPL" error="rate limited" />);
    expect(screen.getByText(/rate limited/)).toBeInTheDocument();
  });
});
```

Adjust the props in this test to `ActivityLine`'s real signature — read the component first and match it rather than inventing props.

- [ ] **Step 2: Run it and watch it fail**

Run: `cd frontend && npx vitest run src/components/chat/__tests__/ThinkingTimeline.test.tsx`
Expected: FAIL — no `.trace-breathe` class yet.

- [ ] **Step 3: Restyle `ActivityLine` to the state vocabulary**

Per DESIGN.md, exactly four states, each carrying its own dot and text treatment:

| status | dot | text |
| --- | --- | --- |
| `running` | `bg-primary` + `trace-breathe` | `text-foreground` |
| `queued` | `bg-muted-foreground` | `text-muted-foreground` |
| `done` | check glyph in `text-success` | `text-muted-foreground` |
| `failed` | `bg-danger` | `text-foreground` + inline error |

Keep the existing collapse/expand behavior and the tool-detail payload rendering.

- [ ] **Step 4: Add the staggered entrance in `ThinkingTimeline`**

Each step gets `.trace-step-enter` with an inline `animationDelay` of `Math.min(index, 8) * 40` ms — capped so a 200-step trace doesn't take 8 seconds to appear.

- [ ] **Step 5: Restyle `ToolProgressIndicator` and `ModelRuntimeBar`**

`ToolProgressIndicator`: keep the progress logic; restyle the bar to `bg-primary` on `bg-muted`, `h-1 rounded-full`, and the label to `text-[11px] text-muted-foreground`. `ModelRuntimeBar`: `text-[11px]`, `Cpu` icon at `h-3 w-3`, model name in `font-mono` (this IS genuine technical data, so mono is earned here).

- [ ] **Step 6: Run the test to verify it passes**

Run: `cd frontend && npx vitest run src/components/chat`
Expected: PASS, with the pre-existing chat tests still green.

- [ ] **Step 7: Build, then commit**

```bash
cd frontend && npm run build
git add frontend/src/components/chat
git commit -m "feat(design): the working trace — legible think/plan/execute state"
```

---

### Task 7: Remaining surface restyle

**Files (one commit per group, all following the same pattern):**
- Group A — chat: `Composer.tsx`, `WelcomeScreen.tsx`, `MessageBubble.tsx`, `RunCompleteCard.tsx`, `MetricsCard.tsx`, `GoalPanel.tsx`, `SwarmDashboard.tsx`, `SwarmStatusCard.tsx`, `LiveRuntimePanel.tsx`, `RunnerStatus.tsx`, `MandateProposalCard.tsx`, `PineScriptViewer.tsx`, `ProgressBar.tsx`, `ConversationTimeline.tsx`, `AgentAvatar.tsx`
- Group B — pages: `Agent.tsx`, `Reports.tsx`, `Runtime.tsx`, `Scheduled.tsx`, `Settings.tsx`, `Correlation.tsx`, `OptionsLab.tsx`, `Compare.tsx`, `RunDetail.tsx`, `AlphaZoo.tsx`, `Home.tsx`
- Group C — charts + misc: `frontend/src/lib/echarts.ts` theme, `components/charts/*`, `components/options/*`, `components/settings/*`, `common/ConfirmDialog.tsx`, `common/Skeleton.tsx`, `common/ErrorBoundary.tsx`

**Interfaces:**
- Consumes: `@/components/ui` primitives (Task 4), tokens (Task 1), icons (Task 2).
- Produces: nothing new.

**The pattern, applied to every file:**
1. Replace bespoke button markup with `<Button>`; bespoke bordered boxes with `<Card>`/`<Panel>`; bespoke pills with `<Badge>`; bespoke "nothing here" text with `<EmptyState>`.
2. Every numeric cell gets `className="tabular"`.
3. Delete any nested-card structure (DESIGN.md refuses it) — the inner card becomes a plain bordered row or a bare section.
4. Delete any `border-l-*`/`border-s-*` colored accent bar above 1px — the tint treatment replaces it.
5. Keep every behavior, prop, API call, and test assertion.

**Charts specifically** (`frontend/src/lib/echarts.ts`): the ECharts theme must read from the CSS tokens, not hardcoded hex. Register a theme that maps `--chart-grid`, `--chart-text`, `--chart-axis`, `--chart-compare-a/b`, `--success`, `--danger` by reading `getComputedStyle(document.documentElement)`. It must re-register on theme toggle, or dark-mode charts keep light-mode axes — verify by toggling the theme with a chart on screen.

- [ ] **Step 1: Baseline the test suite**

Run: `cd frontend && npm run test:run 2>&1 | tail -20`
Record pass/fail counts. Every group below must end at the same or better numbers.

- [ ] **Step 2: Group A — chat components**

Apply the pattern. Run `npx vitest run src/components/chat` after. Commit:
```bash
git commit -am "feat(design): restyle chat surface onto Plutus primitives"
```

- [ ] **Step 3: Group B — pages**

Apply the pattern. `Agent.tsx` (1800 lines), `AlphaZoo.tsx` (1463), and `RunDetail.tsx` (1124) are the large ones — work section by section, not as one sweep. Run `npx vitest run src/pages` after. Commit:
```bash
git commit -am "feat(design): restyle pages onto Plutus primitives"
```

- [ ] **Step 4: Group C — charts, options, settings, common**

Apply the pattern plus the ECharts theme work. Run `npm run test:run` after. Commit:
```bash
git commit -am "feat(design): token-driven chart theme, restyle remaining components"
```

- [ ] **Step 5: Verify the suite matches or beats the baseline**

Run: `cd frontend && npm run build && npm run test:run`
Expected: build clean; test counts ≥ the Step 1 baseline.

---

### Task 8: Portfolio surface

**Files:**
- Create: `frontend/src/pages/Portfolio.tsx`
- Create: `frontend/src/components/portfolio/PositionsTable.tsx`, `SectorExposure.tsx`, `AveragingDownCard.tsx`
- Modify: `frontend/src/router.tsx` (add `/portfolio`)
- Modify: `frontend/src/lib/api.ts` (add the fetch call)
- Modify: `frontend/src/i18n/locales/*.json`
- Test: `frontend/src/pages/__tests__/Portfolio.test.tsx`

**Interfaces:**
- Consumes: `@/components/ui`, `@/lib/icons`, the ECharts theme from Task 7.
- Backend: the existing `PortfolioContextTool` in `agent/src/plutus_ext/portfolio.py`. **Read that file first** — it defines the real response shape (`positions[]` with sign-aware `unrealized_pct`, and an `averaging_down` scenario carrying `new_avg_cost`, `breakeven_move_pct_needed`, `note`). Build the UI against the actual shape, not an assumed one. If no HTTP route exposes it yet, add a read-only GET endpoint in the agent's API layer following the pattern of an existing read-only route.

**Scope guard:** this is a *read-only* view. No order entry, no "close position" button, no rebalancing action. Averaging-down is presented as **analysis** (what the math would be), never as a recommendation with an execute affordance.

- [ ] **Step 1: Read the backend tool to learn the real shape**

Run: `cat agent/src/plutus_ext/portfolio.py`
Note the exact field names. The audit confirmed no portfolio UI exists, so there is no incumbent contract to match — the tool is the contract.

- [ ] **Step 2: Write the failing test**

Create `frontend/src/pages/__tests__/Portfolio.test.tsx` covering: positions render with sign-aware P&L coloring (green for gain, red for loss, on both long and short), the sector exposure summary renders, the averaging-down card appears **only** for losing long positions, and the empty state renders when no positions come back. Mock `api` the way the existing page tests do — read `src/pages/__tests__/` for the established mocking pattern first.

- [ ] **Step 3: Run it and watch it fail**

Run: `cd frontend && npx vitest run src/pages/__tests__/Portfolio.test.tsx`
Expected: FAIL — the page does not exist.

- [ ] **Step 4: Build the page**

Composition (Operate mode — density and scanability over expression):
- A header row: total market value, total unrealized P&L (with `value-settle` on change), position count, and a "last synced" timestamp. **Not** the refused hero-metric template — these are a compact inline row, not four big-number tiles.
- `PositionsTable`: ticker (mono), sector badge, quantity, avg cost, last price, unrealized $ and %, all `tabular`. Sortable by column. Losing positions get a subtle `bg-danger/[0.03]` row tint, not a border bar.
- `SectorExposure`: a horizontal stacked bar of GICS sector weights (ECharts, token-themed) plus a legend list with percentages. Concentration above 30% in one sector gets a `Badge tone="warning"`.
- `AveragingDownCard`: for each losing long, the new average cost at a stated add size and the breakeven move required. Phrase impersonally ("Breakeven requires +12.4%"), never "you should".

- [ ] **Step 5: Wire the route and nav**

`router.tsx` gets `/portfolio` → lazy `Portfolio`. Confirm Task 5's nav entry now resolves.

- [ ] **Step 6: Run the test, build, commit**

```bash
cd frontend && npx vitest run src/pages/__tests__/Portfolio.test.tsx && npm run build
git add -A frontend
git commit -m "feat(portfolio): read-only positions, sector exposure, averaging-down analysis"
```

---

### Task 9: Signal Scan surface

**Files:**
- Create: `frontend/src/pages/SignalScan.tsx`
- Create: `frontend/src/components/signals/SignalCard.tsx`, `ScanPlan.tsx`, `BiasCheckBadge.tsx`, `SectorGroup.tsx`
- Modify: `frontend/src/router.tsx` (add `/signal-scan`)
- Modify: `frontend/src/lib/api.ts`
- Modify: `frontend/src/i18n/locales/*.json`
- Test: `frontend/src/pages/__tests__/SignalScan.test.tsx`

**Interfaces:**
- Consumes: `@/components/ui`, `@/lib/icons`, the trace motion classes from Task 1.
- Backend: the `signal-scan` playbook (`agent/src/scheduled_research/playbooks/signal-scan.md`), `agent/src/plutus_ext/psychology.py` (`check_bias` → verdict `clean` | `downgraded` | `vetoed`), `agent/src/plutus_ext/memory.py` (`historical_hit_rate`, `avoid_list`, `calibration_curve`), and the scheduled-run API the `Scheduled` page already calls. **Read all four first.**

This surface is where the think→plan→execute thesis is most literal.

- [ ] **Step 1: Read the backend contracts**

```bash
cat agent/src/plutus_ext/psychology.py agent/src/scheduled_research/playbooks/signal-scan.md
sed -n '1,80p' agent/src/plutus_ext/memory.py
```

- [ ] **Step 2: Write the failing test**

Cover: a `vetoed` signal renders visibly suppressed and states its bias reason; a `downgraded` signal renders with a warning badge; a `clean` signal renders normally; signals group by GICS sector; the empty state renders before any scan has run. Mock `api` per the existing page-test pattern.

- [ ] **Step 3: Run it and watch it fail**

Run: `cd frontend && npx vitest run src/pages/__tests__/SignalScan.test.tsx`
Expected: FAIL — the page does not exist.

- [ ] **Step 4: Build the page as three beats**

- **Plan** (`ScanPlan`): before/while a scan runs, state what it will do in plain language — universe size, which signals (UT Bot raw + Heikin Ashi), what the psychology layer screens for. Steps carry the same four-state vocabulary as the working trace, so a running scan reads as a live plan progressing, not a spinner.
- **Execute → results** (`SectorGroup` + `SignalCard`): signals grouped by GICS sector, each card carrying ticker (mono), direction (long/short), the signal that fired, conviction, and the bias verdict. `vetoed` cards render at reduced emphasis with the reason inline — **shown, never hidden**, because the veto is the product's whole point.
- **Memory**: a compact strip showing historical hit rate and the current avoid-list, sourced from `memory.py`. If a ticker in today's results is on the avoid-list, its card says so.

`BiasCheckBadge` maps verdict → tone: `clean` → neutral, `downgraded` → warning, `vetoed` → danger.

**Scope guard:** no execute affordance. A `SignalCard`'s actions are "open in Agent" (deep-link a chat session about this ticker) and "view chart" — never anything that places an order.

- [ ] **Step 5: Wire the route and nav**

`router.tsx` gets `/signal-scan` → lazy `SignalScan`. Confirm Task 5's nav entry resolves.

- [ ] **Step 6: Run the test, build, commit**

```bash
cd frontend && npx vitest run src/pages/__tests__/SignalScan.test.tsx && npm run build
git add -A frontend
git commit -m "feat(signals): Signal Scan — plan, sector-grouped results, bias verdicts"
```

---

### Task 10: Gemini via Vertex service account

**Files:**
- Create: `agent/src/providers/vertex_auth.py`
- Modify: `agent/src/providers/capabilities.py` (register the `vertex` provider)
- Modify: `agent/src/providers/llm.py` (mint the token at client construction)
- Modify: `agent/.env.example` (document the block)
- Test: `agent/tests/providers/test_vertex_auth.py`

**Interfaces:**
- Produces: `mint_vertex_token(adc_path: str) -> str` and `vertex_base_url(project: str, location: str) -> str`.

**Verified facts** (probed against the live service account before this plan was written — do not re-derive):
- The endpoint is `https://aiplatform.googleapis.com/v1/projects/{PROJECT}/locations/global/endpoints/openapi/chat/completions` for `location=global`; regional locations use `https://{LOCATION}-aiplatform.googleapis.com/...`.
- It speaks the OpenAI chat-completions wire format and accepts `Authorization: Bearer <token>`.
- Model IDs carry a `google/` prefix: `google/gemini-2.5-flash`.
- A service-account JWT exchanged at the SA's `token_uri` with scope `https://www.googleapis.com/auth/cloud-platform` yields a working access token. **Tokens expire in ~1 hour** — this is the one real constraint the design must handle.
- Gemini 2.5 Flash spends reasoning tokens before content, so a small `max_tokens` returns `finish_reason: "length"` with **no `message` key at all**. Any response handling must tolerate a choice without `message`.

- [ ] **Step 1: Write the failing test**

Create `agent/tests/providers/test_vertex_auth.py`. Test with a locally-generated throwaway RSA key written to a temp file — never a real credential:

```python
def test_mints_a_token_and_caches_it_until_near_expiry(tmp_path, monkeypatch): ...
def test_refreshes_once_the_cached_token_is_within_the_skew_window(tmp_path, monkeypatch): ...
def test_global_location_uses_the_unprefixed_host(): ...
def test_regional_location_uses_the_prefixed_host(): ...
def test_missing_credential_file_raises_a_named_error(tmp_path): ...
def test_unreadable_credential_file_raises_rather_than_silently_failing(tmp_path): ...
```

The caching test is the important one: minting a JWT per request would add latency to every call and hammer Google's token endpoint.

- [ ] **Step 2: Run it and watch it fail**

Run: `cd agent && python -m pytest tests/providers/test_vertex_auth.py -v`
Expected: FAIL — module not found.

- [ ] **Step 3: Implement `vertex_auth.py`**

A module-level cache keyed by ADC path, holding `(token, expires_at)`. Refresh when `now >= expires_at - 300` (5-minute skew). Use `PyJWT` + `urllib` (both already available) or `google-auth` if it is already a dependency — check `pyproject.toml` before adding anything.

Raise a named, actionable error when the credential file is missing or unreadable. Per the tenpo incident recorded in this project's history, an unreadable-but-configured credential must fail loudly at construction with the path and the fix in the message — not silently degrade.

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd agent && python -m pytest tests/providers/test_vertex_auth.py -v`
Expected: PASS

- [ ] **Step 5: Register the provider**

In `capabilities.py`:

```python
    "vertex": ProviderCapabilities(
        "vertex",
        None,  # No static key: the token is minted per-construction from the ADC file.
        "VERTEX_BASE_URL",
        gemini_thought_signatures=True,
    ),
```

In `llm.py`'s `build_llm`, add a `vertex` branch alongside the existing copilot special-case: resolve `GOOGLE_APPLICATION_CREDENTIALS`, `GOOGLE_CLOUD_PROJECT`, and `GOOGLE_CLOUD_LOCATION` (defaulting to `global`), mint the token, and pass it as `api_key` with the computed base URL. Follow the copilot branch's structure rather than inventing a new one.

- [ ] **Step 6: Document the env block in `.env.example`**

```bash
# --- Gemini via Vertex AI (GCP service account) ---
# LANGCHAIN_PROVIDER=vertex
# LANGCHAIN_MODEL_NAME=google/gemini-2.5-flash
# GOOGLE_APPLICATION_CREDENTIALS=/etc/plutus/gcp-adc.json   # mode 0640, group-readable by the service user
# GOOGLE_CLOUD_PROJECT=your-project-id
# GOOGLE_CLOUD_LOCATION=global
```

- [ ] **Step 7: Run the provider suite**

Run: `cd agent && python -m pytest tests/providers/ -v`
Expected: PASS, existing provider tests still green.

- [ ] **Step 8: Commit**

```bash
git add agent/src/providers agent/tests/providers agent/.env.example
git commit -m "feat(llm): Gemini via Vertex AI service-account auth"
```

---

### Task 11: Deploy

**Files:** none in-repo; this is operational.

- [ ] **Step 1: Install the credential on the VPS**

Copy the service-account JSON from the tenpo host to `/etc/plutus/gcp-adc.json` on `45.76.252.128`. Mode **0640**, owner `root:plutus` — the node/python process runs as `plutus` and needs group read. A `0600` file here is the exact failure mode that took a sibling deployment down.

Verify: `sudo -u plutus head -c 40 /etc/plutus/gcp-adc.json`

- [ ] **Step 2: Add the env block**

Append to `/home/plutus/plutus-live/agent/.env`, then `chmod 600` it (root reads it via systemd `EnvironmentFile`, so 0600 is correct *there*):

```
LANGCHAIN_PROVIDER=vertex
LANGCHAIN_MODEL_NAME=google/gemini-2.5-flash
GOOGLE_APPLICATION_CREDENTIALS=/etc/plutus/gcp-adc.json
GOOGLE_CLOUD_PROJECT=practical-now-504810-c1
GOOGLE_CLOUD_LOCATION=global
```

- [ ] **Step 3: Deploy the code and restart**

Pull/rsync the branch onto the box, reinstall if dependencies changed, then `sudo systemctl restart plutus-agent && sudo systemctl status plutus-agent`.

- [ ] **Step 4: Verify Gemini answers end to end**

Send one real chat request through `https://api.clawger.com` with the API key and confirm a Gemini-backed reply, plus `journalctl -u plutus-agent -n 50` showing no credential warnings.

- [ ] **Step 5: Deploy the frontend**

```bash
cd frontend && npm run build && vercel --prod --scope vishruths-projects-d09e5186
```

- [ ] **Step 6: Verify the live site**

Confirm `https://clawger.com` serves the redesigned Plutus UI, the favicon is the Pluto mark, light mode is default on a fresh profile, and the app authenticates against the backend.

---

### Task 12: Design verification pass

**Files:** none — this is the finish review.

- [ ] **Step 1: Run the mechanical detector**

```bash
cd /Users/vishruthsk/Desktop/plutus-live
node .claude/skills/impeccable/scripts/detect.mjs --json frontend/src
```
Fix everything mechanical it reports.

- [ ] **Step 2: Screenshot every surface at two widths**

With the dev server running, capture desktop (1440) and mobile (390) for: Agent, Portfolio, Signal Scan, Reports, Runtime, Scheduled, Settings, AlphaZoo, RunDetail, Correlation, OptionsLab. Save into `.impeccable/review/`. Settle entrance motion before capturing, and open each file to confirm it shows what its name claims.

- [ ] **Step 3: Check both themes**

Toggle dark mode and re-capture Agent + Portfolio + Signal Scan. Charts must re-theme (this is the Task 7 failure mode most likely to survive to here).

- [ ] **Step 4: Check the craft floor**

Against `DESIGN.md`: contrast ≥4.5:1 on body text, focus visible on every control, `prefers-reduced-motion` collapsing all motion, no nested cards, no colored border-bars, no gradient text, tabular numerals on every number, RTL still correct in Arabic.

- [ ] **Step 5: Fix findings in one batch, re-capture once, and stop**

Two rounds is the ceiling. Report what remains rather than polishing indefinitely.

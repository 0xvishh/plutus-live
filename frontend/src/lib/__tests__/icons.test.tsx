import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import * as icons from "../icons";

// Every icon name the application imports. Derived from a real grep audit of
// every "lucide-react" import in src/ at migration time (33 files, 88 unique
// names) — not copied from a proposal. A component needing a new icon adds
// it here and to icons.tsx together.
const REQUIRED = [
  "Activity", "AlertTriangle", "AppleStocks", "ArrowDown", "ArrowLeft", "ArrowLeftRight",
  "ArrowRight", "ArrowUp", "Ban", "BarChart3", "Bot", "Braces",
  "CalendarClock", "CalendarRange", "CandlestickChart", "Check",
  "CheckCircle2", "ChevronDown", "ChevronRight", "ChevronsLeft",
  "ChevronsRight", "Circle", "CircleCheck", "CircleDot", "CircleHelp",
  "CircleSlash", "CircleX", "Clock", "Clock3", "Code2", "Copy", "Cpu",
  "Database", "Download", "ExternalLink", "FileCheck2", "FileText",
  "Fingerprint", "FlaskConical", "Gauge", "Gem", "GitCompare", "Globe",
  "Globe2", "Grid3x3", "ImageIcon", "KeyRound", "Landmark", "Languages",
  "Layers", "LayoutDashboard", "Library", "LineChart", "List", "ListTodo",
  "Loader2", "LoaderCircle", "MessageSquare", "MessageSquareMore",
  "MessageSquarePlus", "MessageSquareText", "Moon", "NotebookPen", "Octagon",
  "OctagonX", "Paperclip", "Pencil", "PencilLine", "Play", "PlugZap", "Plus",
  "Power", "RefreshCw", "RotateCcw", "Save", "Search", "SearchCheck",
  "SearchCode", "Send", "Server", "Settings", "ShieldAlert", "ShieldCheck",
  "ShieldOff", "Horse", "MoreHorizontal", "PanelLeft", "PiggyBank",
  "Sigma", "SlidersHorizontal", "Sparkles", "Square", "SquarePen",
  "SquareTerminal", "Sun", "Target", "Trash2", "TrendingUp", "UserCircle2",
  "Users", "Wallet", "Wifi", "WifiOff", "Wrench", "X", "XCircle", "Zap",
] as const;

describe("icon surface", () => {
  it.each(REQUIRED)("exports %s", (name) => {
    expect(icons[name as keyof typeof icons]).toBeTypeOf("function");
  });

  it.each(REQUIRED)("%s renders a non-empty svg with real path content", (name) => {
    const Icon = icons[name as keyof typeof icons];
    const { container } = render(<Icon className="h-4 w-4 text-primary" />);
    const svg = container.querySelector("svg");
    expect(svg).not.toBeNull();
    // A wrong-but-syntactically-valid export name renders an empty <svg> with
    // no children — this is the silent-failure mode a build pass won't catch.
    expect(svg?.children.length).toBeGreaterThan(0);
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

  it("Settings resolves as an icon component, unambiguous with the page concept", () => {
    // Layout.tsx uses the icon name "Settings" alongside a /settings route —
    // this only checks the icon surface exports a callable component under
    // that name, not the route/page concept.
    expect(icons.Settings).toBeTypeOf("function");
    const { container } = render(<icons.Settings />);
    expect(container.querySelector("svg")?.children.length).toBeGreaterThan(0);
  });
});

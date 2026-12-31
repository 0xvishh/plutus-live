import type { Config } from "tailwindcss";

export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        border: "hsl(var(--border))",
        "border-soft": "hsl(var(--border-soft))",
        "border-strong": "hsl(var(--border-strong))",
        ring: "hsl(var(--ring))",
        background: "hsl(var(--background))",
        // `--sidebar` shipped in index.css but was never registered here, so
        // `bg-sidebar` resolved to nothing and the mobile drawer rendered
        // transparent over the chat.
        sidebar: "hsl(var(--sidebar))",
        foreground: "hsl(var(--foreground))",
        body: "hsl(var(--body))",
        muted: { DEFAULT: "hsl(var(--muted))", foreground: "hsl(var(--muted-foreground))" },
        primary: {
          DEFAULT: "hsl(var(--primary))",
          active: "hsl(var(--primary-active))",
          foreground: "hsl(var(--primary-foreground))",
        },
        destructive: { DEFAULT: "hsl(var(--destructive))", foreground: "hsl(var(--destructive-foreground))" },
        card: { DEFAULT: "hsl(var(--card))", foreground: "hsl(var(--card-foreground))" },
        popover: { DEFAULT: "hsl(var(--popover))", foreground: "hsl(var(--popover-foreground))" },
        success: "hsl(var(--success))",
        danger: "hsl(var(--danger))",
        warning: "hsl(var(--warning))",
        info: "hsl(var(--info))",
        // Timeline palette — AI action stages. Scoped to the working trace
        // and the scan plan; never a general-purpose color.
        "stage-thinking": "hsl(var(--stage-thinking))",
        "stage-scanning": "hsl(var(--stage-scanning))",
        "stage-reading": "hsl(var(--stage-reading))",
        "stage-writing": "hsl(var(--stage-writing))",
        "stage-done": "hsl(var(--stage-done))",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        // Display serif for the hero greeting only — system stack, no webfont.
        // Deliberately NOT used for answers/tables (numeric content stays sans/mono).
        serif: ["Georgia", "Songti SC", "Noto Serif SC", "serif"],
        mono: ["JetBrains Mono", "ui-monospace", "monospace"],
      },
      fontSize: {
        // Editorial type scale. Display stays weight 400 with negative
        // tracking — the defining move of the Cursor design language.
        // Never bold; 600 is reserved for title-*/button below.
        // Display and title sizes are fluid: the fixed px scale was tuned on a
        // desktop viewport, and at 375px a 36px headline plus a 16px subhead
        // ate the screen before any content appeared. The lower clamp bound is
        // the phone size, the upper bound is the original desktop value, so
        // nothing shrinks on the layouts these were designed against.
        // Body/caption/label stay fixed — 13-16px is already the right size on
        // a phone, and scaling body copy down hurts readability.
        "display-lg": ["clamp(26px, 5.5vw, 36px)", { lineHeight: "1.15", letterSpacing: "-0.72px", fontWeight: "400" }],
        "display-md": ["clamp(21px, 4vw, 26px)", { lineHeight: "1.2", letterSpacing: "-0.33px", fontWeight: "400" }],
        "display-sm": ["clamp(18px, 3.2vw, 22px)", { lineHeight: "1.25", letterSpacing: "-0.11px", fontWeight: "400" }],
        "title-md": ["clamp(16px, 2.4vw, 18px)", { lineHeight: "1.3", letterSpacing: "0", fontWeight: "600" }],
        "title-sm": ["clamp(15px, 2vw, 16px)", { lineHeight: "1.3", letterSpacing: "0", fontWeight: "600" }],
        "body-md": ["16px", { lineHeight: "1.5", letterSpacing: "0", fontWeight: "400" }],
        "body-sm": ["14px", { lineHeight: "1.5", letterSpacing: "0", fontWeight: "400" }],
        caption: ["13px", { lineHeight: "1.4", letterSpacing: "0", fontWeight: "400" }],
        // One step below caption, for dense controls that should recede —
        // the scan's side-filter tabs. Not for text fields: an input the user
        // types into stays at body-sm. `label` is not this step either, being
        // an uppercase eyebrow at weight 600 with 0.88px tracking.
        "caption-sm": ["10px", { lineHeight: "1.35", letterSpacing: "0", fontWeight: "400" }],
        label: ["11px", { lineHeight: "1.3", letterSpacing: "0.88px", fontWeight: "600" }],
        code: ["13px", { lineHeight: "1.5", letterSpacing: "0", fontWeight: "400" }],
        button: ["14px", { lineHeight: "1.3", letterSpacing: "0", fontWeight: "500" }],
      },
      borderRadius: {
        lg: "var(--radius)",
        md: "calc(var(--radius) - 2px)",
        sm: "calc(var(--radius) - 4px)",
        card: "var(--radius-card)",
      },
    },
  },
  plugins: [require("@tailwindcss/typography")],
} satisfies Config;

import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Activity, ChevronDown, TrendingUp, Globe, Sparkles, Users, UserCircle2, NotebookPen, Landmark, Gem } from "@/lib/icons";
import { BrandMark } from "@/components/common/BrandMark";

interface Example {
  titleKey: string;
  descKey: string;
  promptKey: string;
}

interface Category {
  labelKey: string;
  icon: React.ReactNode;
  examples: Example[];
}

const CATEGORIES: Category[] = [
  {
    labelKey: "welcome.categories.multiMarketBacktest",
    icon: <TrendingUp className="h-4 w-4" />,
    examples: [
      {
        titleKey: "welcome.examples.crossMarketPortfolio",
        descKey: "welcome.examples.crossMarketPortfolioDesc",
        promptKey: "welcome.examples.crossMarketPortfolioPrompt",
      },
      {
        titleKey: "welcome.examples.btcMacd",
        descKey: "welcome.examples.btcMacdDesc",
        promptKey: "welcome.examples.btcMacdPrompt",
      },
      {
        titleKey: "welcome.examples.usTechMaxDiv",
        descKey: "welcome.examples.usTechMaxDivDesc",
        promptKey: "welcome.examples.usTechMaxDivPrompt",
      },
    ],
  },
  {
    labelKey: "welcome.categories.researchAnalysis",
    icon: <Sparkles className="h-4 w-4" />,
    examples: [
      {
        titleKey: "welcome.examples.multiFactorAlpha",
        descKey: "welcome.examples.multiFactorAlphaDesc",
        promptKey: "welcome.examples.multiFactorAlphaPrompt",
      },
      {
        titleKey: "welcome.examples.optionsGreeks",
        descKey: "welcome.examples.optionsGreeksDesc",
        promptKey: "welcome.examples.optionsGreeksPrompt",
      },
    ],
  },
  {
    labelKey: "welcome.categories.valueInvesting",
    icon: <Gem className="h-4 w-4" />,
    examples: [
      {
        titleKey: "welcome.examples.valueCommittee",
        descKey: "welcome.examples.valueCommitteeDesc",
        promptKey: "welcome.examples.valueCommitteePrompt",
      },
      {
        titleKey: "welcome.examples.bottleneckHunter",
        descKey: "welcome.examples.bottleneckHunterDesc",
        promptKey: "welcome.examples.bottleneckHunterPrompt",
      },
      {
        titleKey: "welcome.examples.thesisTracker",
        descKey: "welcome.examples.thesisTrackerDesc",
        promptKey: "welcome.examples.thesisTrackerPrompt",
      },
      {
        titleKey: "welcome.examples.valuationCheck",
        descKey: "welcome.examples.valuationCheckDesc",
        promptKey: "welcome.examples.valuationCheckPrompt",
      },
    ],
  },
  {
    labelKey: "welcome.categories.swarmTeams",
    icon: <Users className="h-4 w-4" />,
    examples: [
      {
        titleKey: "welcome.examples.investmentCommittee",
        descKey: "welcome.examples.investmentCommitteeDesc",
        promptKey: "welcome.examples.investmentCommitteePrompt",
      },
      {
        titleKey: "welcome.examples.quantStrategyDesk",
        descKey: "welcome.examples.quantStrategyDeskDesc",
        promptKey: "welcome.examples.quantStrategyDeskPrompt",
      },
    ],
  },
  {
    labelKey: "welcome.categories.docWebResearch",
    icon: <Globe className="h-4 w-4" />,
    examples: [
      {
        titleKey: "welcome.examples.earningsReport",
        descKey: "welcome.examples.earningsReportDesc",
        promptKey: "welcome.examples.earningsReportPrompt",
      },
      {
        titleKey: "welcome.examples.macroResearch",
        descKey: "welcome.examples.macroResearchDesc",
        promptKey: "welcome.examples.macroResearchPrompt",
      },
    ],
  },
  {
    labelKey: "welcome.categories.tradeJournal",
    icon: <NotebookPen className="h-4 w-4" />,
    examples: [
      {
        titleKey: "welcome.examples.analyzeBrokerExport",
        descKey: "welcome.examples.analyzeBrokerExportDesc",
        promptKey: "welcome.examples.analyzeBrokerExportPrompt",
      },
      {
        titleKey: "welcome.examples.diagnoseBehavior",
        descKey: "welcome.examples.diagnoseBehaviorDesc",
        promptKey: "welcome.examples.diagnoseBehaviorPrompt",
      },
    ],
  },
  {
    labelKey: "welcome.categories.tradingConnectors",
    icon: <Landmark className="h-4 w-4" />,
    examples: [
      {
        titleKey: "welcome.examples.checkConnector",
        descKey: "welcome.examples.checkConnectorDesc",
        promptKey: "welcome.examples.checkConnectorPrompt",
      },
      {
        titleKey: "welcome.examples.analyzePortfolio",
        descKey: "welcome.examples.analyzePortfolioDesc",
        promptKey: "welcome.examples.analyzePortfolioPrompt",
      },
      {
        titleKey: "welcome.examples.quoteTrend",
        descKey: "welcome.examples.quoteTrendDesc",
        promptKey: "welcome.examples.quoteTrendPrompt",
      },
    ],
  },
  {
    labelKey: "welcome.categories.shadowAccount",
    icon: <UserCircle2 className="h-4 w-4" />,
    examples: [
      {
        titleKey: "welcome.examples.trainShadow",
        descKey: "welcome.examples.trainShadowDesc",
        promptKey: "welcome.examples.trainShadowPrompt",
      },
      {
        titleKey: "welcome.examples.shadowDelta",
        descKey: "welcome.examples.shadowDeltaDesc",
        promptKey: "welcome.examples.shadowDeltaPrompt",
      },
      {
        titleKey: "welcome.examples.shadowReport",
        descKey: "welcome.examples.shadowReportDesc",
        promptKey: "welcome.examples.shadowReportPrompt",
      },
    ],
  },
];

const GREETING_KEYS = {
  morning: [
    "welcome.greetings.morning1",
    "welcome.greetings.morning2",
    "welcome.greetings.morning3",
  ],
  afternoon: [
    "welcome.greetings.afternoon1",
    "welcome.greetings.afternoon2",
    "welcome.greetings.afternoon3",
  ],
  evening: [
    "welcome.greetings.evening1",
    "welcome.greetings.evening2",
    "welcome.greetings.evening3",
  ],
  night: [
    "welcome.greetings.night1",
    "welcome.greetings.night2",
    "welcome.greetings.night3",
  ],
} as const;

// The chips get their own labels rather than reusing the example library's
// titles: the library titles are functional ("Options risk check (Greeks)"),
// while the chips are the front door and speak in Vish's voice to the user. Same
// prompts underneath — only the label differs.
const QUICK_ACTIONS = [
  // The two the operator asked for lead: the daily scan, and the
  // what-do-I-do-with-what-I-own question. Both send a condensed version of
  // the signal-scan playbook rather than its full body — pasting ~100 lines
  // of prompt into the chat log is unreadable, and the full text is what the
  // scheduler runs twice a day anyway.
  {
    titleKey: "welcome.quick.buyToday",
    promptKey: "welcome.examples.buyTodayPrompt",
    icon: <Activity className="h-4 w-4" aria-hidden="true" />,
  },
  {
    titleKey: "welcome.quick.sellOrAverage",
    promptKey: "welcome.examples.sellOrAveragePrompt",
    icon: <Landmark className="h-4 w-4" aria-hidden="true" />,
  },
  {
    titleKey: "welcome.quick.valuation",
    promptKey: "welcome.examples.valuationCheckPrompt",
    icon: <Gem className="h-4 w-4" aria-hidden="true" />,
  },
  {
    titleKey: "welcome.quick.greeks",
    promptKey: "welcome.examples.optionsGreeksPrompt",
    icon: <Sparkles className="h-4 w-4" aria-hidden="true" />,
  },
  {
    titleKey: "welcome.quick.balance",
    promptKey: "welcome.examples.crossMarketPortfolioPrompt",
    icon: <TrendingUp className="h-4 w-4" aria-hidden="true" />,
  },
  {
    titleKey: "welcome.quick.committee",
    promptKey: "welcome.examples.investmentCommitteePrompt",
    icon: <Users className="h-4 w-4" aria-hidden="true" />,
  },
] as const;

function pickGreetingKey(): string {
  const hour = new Date().getHours();
  const bucket =
    hour >= 5 && hour < 12
      ? "morning"
      : hour >= 12 && hour < 17
        ? "afternoon"
        : hour >= 17 && hour < 22
          ? "evening"
          : "night";
  const variants = GREETING_KEYS[bucket];
  return variants[Math.floor(Math.random() * variants.length)] ?? variants[0];
}

interface Props {
  onExample: (s: string) => void;
}

/**
 * The empty-state header — greeting and subtitle only.
 *
 * Split from the suggestion chips (below) because the composer now sits
 * *between* them on the empty state: heading, composer, chips, as one centred
 * column. Keeping them one component would have meant moving the composer
 * into this subtree, which remounts it (and the live-runtime panel wrapping
 * it) on the first message.
 */
export function WelcomeScreen(_: Props) {
  const { t } = useTranslation();
  const [greetingKey] = useState(() => pickGreetingKey());

  return (
    <div className="flex w-full flex-col items-center px-4 text-center">
      <div className="mx-auto w-full max-w-2xl">
        {/* Stacked on a phone. Inline, the mark sits beside a heading that
            wraps to two lines there, so the text's optical centre is shifted
            right by half the mark-plus-gap and the whole block reads
            off-centre. Above the heading it centres on the same axis. */}
        <div className="flex flex-col items-center gap-3.5 sm:flex-row sm:justify-center sm:gap-2.5">
          <BrandMark className="h-7 w-7 shrink-0 sm:h-8 sm:w-8" />
          <h1 className="text-balance text-[clamp(21px,5.6vw,32px)] font-normal leading-[1.15] tracking-[-0.028em]">
            {t(greetingKey as any)}
          </h1>
        </div>
        <p className="mx-auto mt-4 max-w-[26rem] text-[13px] leading-relaxed text-muted-foreground sm:mt-3 sm:text-[14px]">
          {t("welcome.taskSubtitle" as any)}
        </p>
      </div>
    </div>
  );
}

/** Suggestion chips + the full example library. Renders below the composer. */
export function WelcomeSuggestions({ onExample }: Props) {
  const { t } = useTranslation();
  const [isExamplesOpen, setIsExamplesOpen] = useState(false);
  const [activeCategory, setActiveCategory] = useState(0);
  const examplesTriggerRef = useRef<HTMLButtonElement>(null);

  return (
    <div className="flex w-full flex-col items-center px-4 pb-6 text-center">
      <div className="w-full max-w-3xl">
        {/* One per row on a phone, wrapping chips from sm up. Centre-wrapped
            chips of unequal width leave a ragged stack that reads as broken
            alignment, and the longest one ran the full 375px anyway. */}
        <div
          className="flex flex-col items-stretch gap-2 sm:flex-row sm:flex-wrap sm:items-center sm:justify-center"
          role="group"
          aria-label={t("welcome.quickActions" as any)}
        >
          {/* Neutral chips, all four alike. Tinting the first one made it read
              as a primary action; the chrome carries no brand colour. */}
          {QUICK_ACTIONS.map((action) => (
            <button
              key={action.titleKey}
              type="button"
              onClick={() => onExample(t(action.promptKey as any))}
              // min-h-11 is the 44px touch target and stays on touch widths.
              // Left-aligned on a phone so the icons form one rail: centred,
              // a chip that wraps to two lines pins its icon to the far left
              // while every single-line chip centres its icon+text as a
              // group, and the column reads as three different alignments.
              // 40px on a phone, 44 from sm up. WCAG 2.2 SC 2.5.8 floors the
              // target at 24px, so 40 stays comfortably tappable while six
              // stacked chips stop eating a third of the screen.
              className="inline-flex min-h-10 w-full items-center justify-start gap-2.5 rounded-full border border-border/70 bg-background px-3.5 py-1.5 text-left text-[13px] text-body sm:min-h-11 sm:px-4 sm:py-2 sm:text-sm transition-colors hover:bg-black/[0.04] hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 sm:w-auto sm:justify-center sm:gap-2 sm:text-center lg:min-h-0"
            >
              <span className="shrink-0">{action.icon}</span>
              <span>{t(action.titleKey as any)}</span>
            </button>
          ))}
        </div>

        <button
          ref={examplesTriggerRef}
          type="button"
          aria-expanded={isExamplesOpen}
          aria-controls="welcome-example-library"
          onClick={() => setIsExamplesOpen((open) => !open)}
          className="mt-6 inline-flex items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
        >
          <span>{t("welcome.browseAllExamples" as any)}</span>
          <ChevronDown
            className={`h-4 w-4 transition-transform duration-300 ${isExamplesOpen ? "rotate-180" : ""}`}
            aria-hidden="true"
          />
        </button>

        <div
          id="welcome-example-library"
          aria-hidden={!isExamplesOpen}
          onKeyDown={(event) => {
            if (event.key !== "Escape" || !isExamplesOpen) return;
            event.preventDefault();
            event.stopPropagation();
            setIsExamplesOpen(false);
            examplesTriggerRef.current?.focus();
          }}
          className={`grid text-left transition-[grid-template-rows,opacity] duration-300 ease-out ${
            isExamplesOpen
              ? "grid-rows-[1fr] opacity-100"
              : "grid-rows-[0fr] opacity-0"
          }`}
        >
          <div className="min-h-0 overflow-hidden">
            {/* One category at a time: a chip tab bar + that category's cards.
                Rendering all 8 categories at once (grid or masonry) reads as
                an unstructured wall — categories have uneven card counts. */}
            <div className="pt-6">
              <div
                className="flex flex-wrap justify-center gap-1.5"
                role="tablist"
                aria-label={t("welcome.browseAllExamples" as any)}
              >
                {CATEGORIES.map((cat, index) => (
                  <button
                    key={cat.labelKey}
                    type="button"
                    role="tab"
                    aria-selected={index === activeCategory}
                    tabIndex={isExamplesOpen ? 0 : -1}
                    onClick={() => setActiveCategory(index)}
                    className={
                      index === activeCategory
                        ? "inline-flex items-center gap-2 rounded-full bg-muted px-3.5 py-2 text-[13px] font-medium text-foreground transition-colors"
                        : "inline-flex items-center gap-2 rounded-full px-3.5 py-2 text-[13px] text-muted-foreground transition-colors hover:bg-black/[0.035] hover:text-foreground"
                    }
                  >
                    {cat.icon}
                    <span>{t(cat.labelKey as any)}</span>
                  </button>
                ))}
              </div>
              <div role="tabpanel" className="mt-5 grid gap-2.5 text-left sm:grid-cols-2">
                {CATEGORIES[activeCategory].examples.map((ex) => (
                  <button
                    key={ex.titleKey}
                    type="button"
                    tabIndex={isExamplesOpen ? 0 : -1}
                    onClick={() => onExample(t(ex.promptKey as any))}
                    className="block w-full rounded-2xl bg-black/[0.025] px-4 py-3.5 text-left transition-colors hover:bg-black/[0.05] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <span className="text-[14px] font-medium leading-snug text-foreground">
                      {t(ex.titleKey as any)}
                    </span>
                    <span className="mt-1 block text-[13px] leading-relaxed text-muted-foreground">
                      {t(ex.descKey as any)}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

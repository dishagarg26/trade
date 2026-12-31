"use client";

import React, { useState } from "react";
import {
  ShieldCheck,
  ChevronDown,
  ChevronRight,
  Crosshair,
  TrendingUp,
  ShieldAlert,
  Brain,
  Clock,
  Award,
  BookOpen,
  Quote,
} from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Modal,
} from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

interface RuleCategory {
  id: string;
  number: string;
  title: string;
  icon: React.ComponentType<{ className?: string }>;
  rules: string[];
}

const DAILY_AFFIRMATION =
  "I am a disciplined trader. I do not chase money; I follow my process. I accept outcomes, respect risk and choose patience over impulse.";

const RULE_CATEGORIES: RuleCategory[] = [
  {
    id: "execution",
    number: "1",
    title: "Trade Execution",
    icon: Crosshair,
    rules: [
      "Maximum 3–4 trades per day.",
      "Quality over quantity.",
      "Never overtrade.",
      "No impulsive entries or FOMO trading.",
      "Trade only when your predefined setup is confirmed.",
      "No revenge trading.",
    ],
  },
  {
    id: "xauusd-setup",
    number: "2",
    title: "Trading Setup — XAUUSD (Gold)",
    icon: TrendingUp,
    rules: [
      "Wait for a liquidity sweep.",
      "Wait for CHOCH (Change of Character) or MSS (Market Structure Shift).",
      "Follow your predefined entry criteria.",
      "Never chase the market.",
      "No setup = No trade.",
    ],
  },
  {
    id: "risk",
    number: "3",
    title: "Risk Management",
    icon: ShieldAlert,
    rules: [
      "Capital protection comes first.",
      "Always define your stop-loss before entering.",
      "Never move your stop-loss to increase risk.",
      "Follow your predetermined risk per trade.",
      "Never increase lot size emotionally.",
      "Respect your daily maximum loss limit.",
    ],
  },
  {
    id: "psychology",
    number: "4",
    title: "Trading Psychology",
    icon: Brain,
    rules: [
      "Accept losses and profits equally.",
      "Never be egotistic in trading.",
      "Never argue with the market.",
      "Choose patience over impulse.",
      "Do not trade when emotionally disturbed.",
      "Never try to recover losses immediately.",
      "Focus on execution, not money.",
      "Discipline over emotions.",
      "Consistency over perfection.",
    ],
  },
  {
    id: "daily-discipline",
    number: "5",
    title: "Daily Trading Discipline",
    icon: Clock,
    rules: [
      "Prepare your trading plan before the session.",
      "Trade only during your planned sessions.",
      "Avoid unnecessary screen time.",
      "Journal every single trade in EdgeLedger.",
      "Review your mistakes and emotions.",
      "Accept the day's outcome, whether profit or loss.",
      "Close the laptop once your trading session ends.",
    ],
  },
  {
    id: "golden-rules",
    number: "6",
    title: "Golden Rules",
    icon: Award,
    rules: [
      "No setup, no trade.",
      "No discipline, no consistency.",
      "Missing a trade is better than forcing a trade.",
      "A profitable rule-breaking trade is still a bad trade.",
      "A losing trade that follows the plan can still be a good trade.",
      "Protect your capital, your mindset and your peace.",
    ],
  },
];

export function TradingRulesCard() {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [allOpen, setAllOpen] = useState(false);

  const toggleCategory = (id: string) => {
    setExpanded((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  return (
    <>
      <Card>
        <CardHeader className="flex-wrap gap-2 py-2.5">
          <div className="flex items-center gap-2 min-w-0">
            <span className="h-6 w-6 rounded-md bg-[#00D9C0]/15 text-[#008F80] dark:text-[#00D9C0] flex items-center justify-center shrink-0">
              <ShieldCheck className="h-3.5 w-3.5" />
            </span>
            <CardTitle className="truncate">2027 Trading Rules &amp; Discipline</CardTitle>
            <Badge variant="accent" className="hidden sm:inline-flex">Process First</Badge>
          </div>
          <Button variant="outline" size="sm" onClick={() => setAllOpen(true)} className="h-7 px-2.5 text-[11px] whitespace-nowrap">
            <BookOpen className="h-3.5 w-3.5" /> View All Rules
          </Button>
        </CardHeader>

        <CardContent className="p-3.5 space-y-3">
          {/* Prominent Daily Affirmation */}
          <div className="rounded-lg border border-[#00D9C0]/30 bg-[#00D9C0]/10 px-3.5 py-2.5 flex items-start gap-2.5">
            <Quote className="h-4 w-4 text-[#008F80] dark:text-[#00D9C0] shrink-0 mt-0.5" />
            <div className="min-w-0">
              <div className="text-[10px] font-bold uppercase tracking-wider text-[#008F80] dark:text-[#00D9C0]">
                Daily Affirmation
              </div>
              <p className="text-xs font-medium text-foreground leading-relaxed mt-0.5">
                &ldquo;{DAILY_AFFIRMATION}&rdquo;
              </p>
            </div>
          </div>

          {/* 6 Individually Collapsible Rule Categories */}
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2 items-start">
            {RULE_CATEGORIES.map((cat) => {
              const Icon = cat.icon;
              const isOpen = Boolean(expanded[cat.id]);
              return (
                <div
                  key={cat.id}
                  className={cn(
                    "rounded-lg border bg-canvas transition-colors overflow-hidden",
                    isOpen ? "border-[#00D9C0]/50" : "border-border hover:border-border-strong"
                  )}
                >
                  <button
                    type="button"
                    onClick={() => toggleCategory(cat.id)}
                    aria-expanded={isOpen}
                    aria-controls={`rules-panel-${cat.id}`}
                    className="w-full flex items-center justify-between gap-2 px-3 py-2 text-left hover:bg-elevated/60 transition-colors"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <Icon className="h-3.5 w-3.5 text-[#008F80] dark:text-[#00D9C0] shrink-0" />
                      <span className="text-xs font-semibold text-foreground truncate">
                        {cat.number}. {cat.title}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <span className="text-[10px] font-mono text-muted">{cat.rules.length}</span>
                      {isOpen ? (
                        <ChevronDown className="h-3.5 w-3.5 text-muted" />
                      ) : (
                        <ChevronRight className="h-3.5 w-3.5 text-muted" />
                      )}
                    </div>
                  </button>

                  {isOpen && (
                    <ul
                      id={`rules-panel-${cat.id}`}
                      className="px-3 pb-2.5 pt-1.5 border-t border-border space-y-1 text-[11.5px] text-muted leading-snug"
                    >
                      {cat.rules.map((rule) => (
                        <li key={rule} className="flex items-start gap-2">
                          <span className="h-1.5 w-1.5 rounded-full bg-[#00D9C0] mt-1.5 shrink-0" />
                          <span className="text-foreground/90">{rule}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            })}
          </div>
        </CardContent>
      </Card>

      {/* Full Rules Reference Modal */}
      <Modal
        open={allOpen}
        onClose={() => setAllOpen(false)}
        title="2027 Trading Rules & Discipline"
        wide
      >
        <div className="space-y-4">
          <div className="rounded-lg border border-[#00D9C0]/30 bg-[#00D9C0]/10 p-3.5 flex items-start gap-2.5">
            <Quote className="h-4 w-4 text-[#008F80] dark:text-[#00D9C0] shrink-0 mt-0.5" />
            <div>
              <div className="text-[10px] font-bold uppercase tracking-wider text-[#008F80] dark:text-[#00D9C0]">
                Daily Affirmation
              </div>
              <p className="text-sm font-medium text-foreground leading-relaxed mt-1">
                &ldquo;{DAILY_AFFIRMATION}&rdquo;
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {RULE_CATEGORIES.map((cat) => {
              const Icon = cat.icon;
              return (
                <div
                  key={cat.id}
                  className="rounded-lg border border-border bg-canvas p-3.5 space-y-2"
                >
                  <div className="flex items-center gap-2 border-b border-border pb-2">
                    <Icon className="h-4 w-4 text-[#008F80] dark:text-[#00D9C0] shrink-0" />
                    <h3 className="text-xs font-bold text-foreground">
                      {cat.number}. {cat.title}
                    </h3>
                  </div>
                  <ul className="space-y-1.5 text-xs leading-snug">
                    {cat.rules.map((rule) => (
                      <li key={rule} className="flex items-start gap-2">
                        <span className="h-1.5 w-1.5 rounded-full bg-[#00D9C0] mt-1.5 shrink-0" />
                        <span className="text-foreground/90">{rule}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>
        </div>
      </Modal>
    </>
  );
}

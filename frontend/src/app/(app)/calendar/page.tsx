"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, BookOpen, Flame } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { cn, formatCurrency, formatPercent, pnlClass } from "@/lib/utils";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function CalendarPage() {
  const user = useAppStore((s) => s.user);
  const currency = user?.preferences?.base_currency || "USD";
  const now = new Date();
  const [year, setYear] = useState(now.getFullYear());
  const [month, setMonth] = useState(now.getMonth() + 1);

  const { data } = useQuery({
    queryKey: ["calendar", year, month],
    queryFn: () => apiFetch(`/api/v1/calendar?year=${year}&month=${month}`),
  });

  const shiftMonth = (delta: number) => {
    const d = new Date(year, month - 1 + delta, 1);
    setYear(d.getFullYear());
    setMonth(d.getMonth() + 1);
  };

  const firstWeekday = (new Date(year, month - 1, 1).getDay() + 6) % 7; // Mon=0
  const days = data?.days || [];
  const summary = data?.summary;

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Trading Calendar</h1>
          <p className="text-xs text-muted">Unified P&amp;L, habits, Start My Day, Report Card, and EOD Review calendar. Click any date to open rituals.</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="icon" onClick={() => shiftMonth(-1)}><ChevronLeft className="h-4 w-4" /></Button>
          <span className="text-sm font-semibold min-w-[140px] text-center">{MONTHS[month - 1]} {year}</span>
          <Button variant="outline" size="icon" onClick={() => shiftMonth(1)}><ChevronRight className="h-4 w-4" /></Button>
          <Button variant="secondary" size="sm" onClick={() => { setYear(now.getFullYear()); setMonth(now.getMonth() + 1); }}>Today</Button>
        </div>
      </div>

      {/* Monthly KPI Summary */}
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
          {[
            { l: "Monthly Net P&L", v: formatCurrency(summary.net_pnl, currency, true), cls: pnlClass(summary.net_pnl) },
            { l: "Total Trades", v: summary.total_trades },
            { l: "Trading Days", v: summary.trading_days },
            { l: "Winning / Losing Days", v: `${summary.winning_days} / ${summary.losing_days}` },
            { l: "Day Win Rate", v: formatPercent(summary.day_win_rate) },
          ].map((k) => (
            <Card key={k.l} className="p-3">
              <div className="text-[11px] text-muted">{k.l}</div>
              <div className={cn("text-base font-bold font-mono mt-1", k.cls)}>{k.v}</div>
            </Card>
          ))}
        </div>
      )}

      {/* Calendar Grid */}
      <Card>
        <CardContent className="p-3">
          <div className="grid grid-cols-7 gap-1.5 mb-1.5">
            {WEEKDAYS.map((wd) => (
              <div key={wd} className="text-center text-[11px] font-semibold text-muted py-1">{wd}</div>
            ))}
          </div>
          <div className="grid grid-cols-7 gap-1.5">
            {Array.from({ length: firstWeekday }).map((_, i) => (
              <div key={`pad-${i}`} className="min-h-[96px] rounded-lg bg-surface" />
            ))}
            {days.map((d: any) => {
              const dayNum = Number(d.date.slice(-2));
              const hasTrades = d.trades > 0;
              const hasHabits = (d.habit_total || 0) > 0;
              const anyRoutine = d.has_start_routine || d.has_report_card || d.has_eod_review;
              return (
                <Link
                  key={d.date}
                  href={`/routines?date=${d.date}`}
                  className={cn(
                    "min-h-[96px] rounded-lg border p-2 flex flex-col justify-between transition-all hover:border-accent",
                    hasTrades
                      ? d.net_pnl > 0.01
                        ? "bg-emerald-500/10 border-emerald-500/30"
                        : d.net_pnl < -0.01
                        ? "bg-red-500/10 border-red-500/30"
                        : "bg-elevated border-border"
                      : "bg-canvas border-border"
                  )}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-[11px] font-semibold text-muted">{dayNum}</span>
                    <div className="flex items-center gap-1">
                      {d.discipline_score !== null && d.discipline_score !== undefined && (
                        <span className="text-[9px] font-mono font-bold px-1 rounded bg-[#00D9C0]/15 text-[#008F80] dark:text-[#00D9C0]">
                          D{d.discipline_score}
                        </span>
                      )}
                      {d.has_journal && <BookOpen className="h-3 w-3 text-accent" />}
                    </div>
                  </div>
                  {hasTrades && (
                    <div className="mt-1">
                      <div className={cn("text-xs font-mono font-bold leading-tight", pnlClass(d.net_pnl))}>
                        {formatCurrency(d.net_pnl, currency, true)}
                      </div>
                      <div className="text-[10px] text-muted mt-0.5">{d.trades}t · {d.win_rate}% WR</div>
                    </div>
                  )}
                  {(hasHabits || anyRoutine) && (
                    <div className="flex items-center justify-between mt-1.5 pt-1 border-t border-border text-[9px] font-mono">
                      <div className="flex items-center gap-0.5">
                        {d.has_start_routine && <span title="Start My Day done" className="px-1 rounded bg-[#00D9C0]/15 text-[#008F80] dark:text-[#00D9C0]">S</span>}
                        {d.has_report_card && <span title="Report Card done" className="px-1 rounded bg-[#F59E0B]/15 text-[#D97706] dark:text-[#F59E0B]">R</span>}
                        {d.has_eod_review && <span title="EOD Review done" className="px-1 rounded bg-[#22C55E]/15 text-[#16A34A] dark:text-[#22C55E]">E</span>}
                      </div>
                      {hasHabits && (
                        <span className="inline-flex items-center gap-0.5 text-muted">
                          <Flame className="h-2.5 w-2.5 text-amber-400" />
                          {d.habit_completed}/{d.habit_total}
                        </span>
                      )}
                    </div>
                  )}
                </Link>
              );
            })}
          </div>
        </CardContent>
      </Card>

      {/* Legend + Weekly Summaries */}
      <div className="flex items-center gap-4 text-[11px] text-muted flex-wrap">
        <span className="inline-flex items-center gap-1"><span className="px-1 rounded bg-[#00D9C0]/15 text-[#008F80] dark:text-[#00D9C0] font-mono text-[9px]">S</span> Start My Day</span>
        <span className="inline-flex items-center gap-1"><span className="px-1 rounded bg-[#F59E0B]/15 text-[#D97706] dark:text-[#F59E0B] font-mono text-[9px]">R</span> Report Card</span>
        <span className="inline-flex items-center gap-1"><span className="px-1 rounded bg-[#22C55E]/15 text-[#16A34A] dark:text-[#22C55E] font-mono text-[9px]">E</span> EOD Review</span>
        <span className="inline-flex items-center gap-1"><Flame className="h-3 w-3 text-[#F59E0B]" /> Habits Done / Total</span>
        <span className="inline-flex items-center gap-1"><span className="px-1 rounded bg-[#00D9C0]/15 text-[#008F80] dark:text-[#00D9C0] font-mono text-[9px]">D##</span> Discipline Score</span>
      </div>

      {data?.weekly_summaries?.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Weekly Summaries</CardTitle></CardHeader>
          <CardContent className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-2.5">
            {data.weekly_summaries.map((w: any) => (
              <div key={w.week} className="rounded-lg border border-border p-3 bg-canvas">
                <div className="text-[11px] text-muted">Week {w.week}</div>
                <div className={cn("text-sm font-mono font-bold mt-1", pnlClass(w.net_pnl))}>
                  {formatCurrency(w.net_pnl, currency, true)}
                </div>
                <div className="text-[10px] text-muted mt-0.5">{w.trades} trades · {w.trading_days} days</div>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

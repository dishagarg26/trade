"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, BookOpen } from "lucide-react";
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
          <p className="text-xs text-muted">Click any date to inspect trades and complete your daily journal.</p>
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
              <div key={`pad-${i}`} className="min-h-[88px] rounded-lg bg-elevated/20" />
            ))}
            {days.map((d: any) => {
              const dayNum = Number(d.date.slice(-2));
              const hasTrades = d.trades > 0;
              return (
                <Link
                  key={d.date}
                  href={`/journal?date=${d.date}`}
                  className={cn(
                    "min-h-[88px] rounded-lg border p-2 flex flex-col justify-between transition-all hover:border-accent",
                    hasTrades
                      ? d.net_pnl > 0.01
                        ? "bg-emerald-500/10 border-emerald-500/30"
                        : d.net_pnl < -0.01
                        ? "bg-red-500/10 border-red-500/30"
                        : "bg-elevated/60 border-border"
                      : "bg-canvas border-border/50"
                  )}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold text-muted">{dayNum}</span>
                    {d.has_journal && <BookOpen className="h-3 w-3 text-accent" />}
                  </div>
                  {hasTrades && (
                    <div className="mt-1">
                      <div className={cn("text-xs font-mono font-bold leading-tight", pnlClass(d.net_pnl))}>
                        {formatCurrency(d.net_pnl, currency, true)}
                      </div>
                      <div className="text-[10px] text-muted mt-0.5">{d.trades}t · {d.win_rate}% WR</div>
                    </div>
                  )}
                </Link>
              );
            })}
          </div>
        </CardContent>
      </Card>

      {/* Weekly Summaries */}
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

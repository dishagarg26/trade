"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Target, Flag, CheckCircle2, ArrowRight } from "lucide-react";
import { apiFetch, buildQuery } from "@/lib/api";
import { Badge, Card, CardContent, CardHeader, CardTitle, Select } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

export function TradeTargetWidget({ accountId }: { accountId?: string }) {
  const qs = buildQuery({ account_id: accountId || "" });
  const { data } = useQuery({
    queryKey: ["trade-targets-widget", qs],
    queryFn: () => apiFetch(`/api/v1/targets/widget/summary${qs}`),
  });
  const targets = data?.targets || [];
  const [selectedIdx, setSelectedIdx] = useState(0);
  const t = targets[selectedIdx] || targets[0];

  return (
    <Card className="col-span-full lg:col-span-2">
      <CardHeader className="flex-wrap gap-2">
        <CardTitle className="flex items-center gap-2">
          <Target className="h-4 w-4 text-cyan-500 dark:text-cyan-400" />
          Trade Target &amp; Progress
        </CardTitle>
        <div className="flex items-center gap-2">
          {targets.length > 1 && (
            <Select
              value={String(selectedIdx)}
              onChange={(e) => setSelectedIdx(Number(e.target.value))}
              className="h-7 py-0 px-2 text-xs w-[170px] rounded-lg"
            >
              {targets.map((item: any, idx: number) => (
                <option key={item.id} value={idx}>{item.title}</option>
              ))}
            </Select>
          )}
          <Link href="/goals#targets" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5 whitespace-nowrap">
            Planner <ArrowRight className="h-3 w-3" />
          </Link>
        </div>
      </CardHeader>
      <CardContent>
        {!t ? (
          <div className="py-5 text-center space-y-2 text-xs text-muted">
            <p>No active trade-count targets yet.</p>
            <Link href="/goals#targets" className="inline-flex h-8 items-center rounded-lg bg-accent px-3 text-xs font-medium text-white">
              Create Trade Target
            </Link>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-sm">{t.title}</span>
                <Badge variant="outline" className="text-[10px] capitalize">{t.data_scope}</Badge>
                <Badge variant={t.status === "completed" ? "profit" : t.status === "exceeded" ? "cyan" : t.status === "expired" ? "loss" : t.status === "paused" ? "warn" : "outline"} className="text-[10px] capitalize">{t.status}</Badge>
              </div>
              <span className="font-mono text-xs font-bold">
                {t.completed_trades.toLocaleString()} / {t.target_count.toLocaleString()} ({t.raw_progress_pct ?? t.progress_pct}%)
              </span>
            </div>

            <div className="h-3 rounded-full bg-elevated overflow-hidden border border-border">
              <div
                className="h-full bg-gradient-to-r from-indigo-500 via-violet-500 to-cyan-400 transition-all"
                style={{ width: `${t.progress_pct}%` }}
              />
            </div>

            <div className="flex items-center gap-1.5 flex-wrap text-[10px]">
              {(t.milestones || []).map((ms: any) => (
                <span
                  key={ms.percent}
                  className={cn(
                    "inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-full border font-mono",
                    ms.reached ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-600 dark:text-emerald-400" : "border-border text-muted"
                  )}
                >
                  {ms.reached ? <CheckCircle2 className="h-2.5 w-2.5" /> : <Flag className="h-2.5 w-2.5" />}
                  {ms.percent}%
                </span>
              ))}
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs">
              {[
                { l: "Remaining", v: t.remaining_trades.toLocaleString() },
                { l: "Today", v: t.today_trades },
                { l: "Week / Month", v: `${t.week_trades} / ${t.month_trades}` },
                { l: "Req. Pace", v: `${t.required_pace_per_day}/d` },
                { l: "Est. Done", v: t.estimated_completion_date || "—" },
              ].map((k) => (
                <div key={k.l} className="rounded-lg border border-border bg-canvas p-2">
                  <div className="text-[10px] text-muted">{k.l}</div>
                  <div className="font-mono font-bold mt-0.5">{k.v}</div>
                </div>
              ))}
            </div>
            <p className="text-[10px] text-muted">Tracking goal only — prioritize setup quality and risk limits over trade count.</p>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

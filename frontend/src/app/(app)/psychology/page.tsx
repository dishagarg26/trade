"use client";

import React from "react";
import { useQuery } from "@tanstack/react-query";
import { ResponsiveContainer, BarChart, Bar, Cell, XAxis, YAxis, CartesianGrid, Tooltip, AreaChart, Area } from "recharts";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { cn, formatCurrency, pnlClass } from "@/lib/utils";

export default function PsychologyPage() {
  const user = useAppStore((s) => s.user);
  const currency = user?.preferences?.base_currency || "USD";
  const { data } = useQuery({
    queryKey: ["psychology"],
    queryFn: () => apiFetch("/api/v1/psychology/overview"),
  });

  const tooltipStyle = { backgroundColor: "var(--bg-surface)", border: "1px solid var(--border-subtle)", borderRadius: "8px", fontSize: "12px" };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold tracking-tight">Trading Psychology Analysis</h1>
        <p className="text-xs text-muted">Quantify how emotions, mistakes, and rule discipline correlate with actual P&amp;L.</p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card>
          <CardHeader><CardTitle>Net P&amp;L by Emotional State</CardTitle></CardHeader>
          <CardContent className="h-[260px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data?.emotions || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(100,116,139,0.18)" />
                <XAxis dataKey="emotion" tick={{ fontSize: 10, fill: "#8494AB" }} />
                <YAxis tick={{ fontSize: 10, fill: "#8494AB" }} width={58} />
                <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => formatCurrency(Number(v), currency, true)} />
                <Bar dataKey="net_pnl" radius={[4, 4, 0, 0]}>
                  {(data?.emotions || []).map((e: any, i: number) => (
                    <Cell key={i} fill={e.net_pnl >= 0 ? "#10B981" : "#EF4444"} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle>Weekly Emotional Frequency Trends</CardTitle></CardHeader>
          <CardContent className="h-[260px]">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={data?.emotion_trends || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(100,116,139,0.18)" />
                <XAxis dataKey="week" tick={{ fontSize: 10, fill: "#8494AB" }} />
                <YAxis tick={{ fontSize: 10, fill: "#8494AB" }} />
                <Tooltip contentStyle={tooltipStyle} />
                <Area type="monotone" dataKey="disciplined" stackId="1" stroke="#10B981" fill="#10B981" fillOpacity={0.35} />
                <Area type="monotone" dataKey="confident" stackId="1" stroke="#4F6EF7" fill="#4F6EF7" fillOpacity={0.35} />
                <Area type="monotone" dataKey="anxious_stress" stackId="1" stroke="#F59E0B" fill="#F59E0B" fillOpacity={0.35} />
                <Area type="monotone" dataKey="fomo_revenge" stackId="1" stroke="#EF4444" fill="#EF4444" fillOpacity={0.35} />
              </AreaChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>
      </div>

      {/* Adherence impact */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {(data?.adherence_comparison || []).map((b: any) => (
          <Card key={b.label} className="p-4 flex items-center justify-between">
            <div>
              <div className="text-xs text-muted">{b.label}</div>
              <div className="text-sm font-semibold mt-0.5">{b.trades} trades · {b.win_rate}% Win Rate</div>
            </div>
            <div className={cn("text-lg font-mono font-bold", pnlClass(b.net_pnl))}>
              {formatCurrency(b.net_pnl, currency, true)}
            </div>
          </Card>
        ))}
      </div>

      {/* Mistake frequency */}
      <Card className="overflow-hidden">
        <CardHeader><CardTitle>Mistake Frequency &amp; Cost</CardTitle></CardHeader>
        <table className="w-full text-xs">
          <thead className="bg-elevated/50 text-muted">
            <tr>
              <th className="text-left px-4 py-2">Mistake</th>
              <th className="text-right px-3 py-2">Occurrences</th>
              <th className="text-right px-3 py-2">Win Rate</th>
              <th className="text-right px-4 py-2">Net P&amp;L Impact</th>
            </tr>
          </thead>
          <tbody>
            {(data?.mistakes || []).map((m: any) => (
              <tr key={m.mistake} className="border-t border-border/50 font-mono">
                <td className="px-4 py-2 font-sans font-medium">{m.mistake}</td>
                <td className="px-3 py-2 text-right">{m.count}</td>
                <td className="px-3 py-2 text-right">{m.win_rate}%</td>
                <td className={cn("px-4 py-2 text-right font-bold", pnlClass(m.net_pnl))}>{formatCurrency(m.net_pnl, currency, true)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

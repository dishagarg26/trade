"use client";

import React from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ResponsiveContainer, AreaChart, Area, XAxis, YAxis, Tooltip, CartesianGrid } from "recharts";
import { apiFetch } from "@/lib/api";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { cn, formatCurrency, pnlClass } from "@/lib/utils";

export default function BacktestingAnalyticsPage() {
  const { data } = useQuery({
    queryKey: ["bt-analytics"],
    queryFn: () => apiFetch("/api/v1/backtesting/analytics"),
  });

  const m = data?.metrics;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Backtesting Analytics</h1>
          <p className="text-xs text-muted">Aggregated performance across simulated sessions (strictly separated from real trades).</p>
        </div>
        <Link href="/backtesting" className="text-xs text-accent hover:underline">← Back to Simulator</Link>
      </div>

      {m && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            {[
              { l: "Sessions", v: data.session_count },
              { l: "Simulated Trades", v: m.closed_trades },
              { l: "Sim Net P&L", v: formatCurrency(m.net_pnl, "USD", true), cls: pnlClass(m.net_pnl) },
              { l: "Win Rate", v: `${m.win_rate}%` },
              { l: "Profit Factor", v: m.profit_factor ?? "—" },
            ].map((k) => (
              <Card key={k.l} className="p-3">
                <div className="text-[11px] text-muted">{k.l}</div>
                <div className={cn("text-base font-mono font-bold mt-1", k.cls)}>{k.v}</div>
              </Card>
            ))}
          </div>

          <Card>
            <CardHeader><CardTitle>Combined Simulation Equity Curve</CardTitle></CardHeader>
            <CardContent className="h-[280px]">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={m.equity_curve}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#293548" strokeOpacity={0.5} />
                  <XAxis dataKey="date" tick={{ fontSize: 10, fill: "#94A3B8" }} />
                  <YAxis tick={{ fontSize: 10, fill: "#94A3B8" }} width={64} />
                  <Tooltip contentStyle={{ backgroundColor: "var(--bg-surface)", border: "1px solid var(--border-subtle)", borderRadius: "8px", fontSize: "12px", color: "var(--text-primary)" }} />
                  <Area type="monotone" dataKey="equity" stroke="#00D9C0" strokeWidth={2} fill="#00D9C0" fillOpacity={0.18} />
                </AreaChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>

          <Card className="overflow-hidden">
            <CardHeader><CardTitle>Sessions Comparison</CardTitle></CardHeader>
            <table className="w-full text-xs">
              <thead className="bg-elevated/50 text-muted">
                <tr>
                  <th className="text-left px-4 py-2">Session</th>
                  <th className="text-left px-3 py-2">Symbol / TF</th>
                  <th className="text-left px-3 py-2">Data Source</th>
                  <th className="text-right px-3 py-2">Initial</th>
                  <th className="text-right px-3 py-2">Current</th>
                  <th className="text-right px-4 py-2">Return %</th>
                </tr>
              </thead>
              <tbody>
                {(data.sessions_summary || []).map((s: any) => (
                  <tr key={s.id} className="border-t border-border/50 font-mono">
                    <td className="px-4 py-2 font-sans font-medium">{s.name}</td>
                    <td className="px-3 py-2">{s.symbol} · {s.timeframe}</td>
                    <td className="px-3 py-2"><Badge variant={s.data_source === "synthetic_demo" ? "warn" : "outline"}>{s.data_source}</Badge></td>
                    <td className="px-3 py-2 text-right">{formatCurrency(s.initial_balance)}</td>
                    <td className="px-3 py-2 text-right">{formatCurrency(s.current_balance)}</td>
                    <td className={cn("px-4 py-2 text-right font-bold", pnlClass(s.return_pct))}>{s.return_pct}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </>
      )}
    </div>
  );
}

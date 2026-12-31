"use client";

import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  Cell,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ScatterChart,
  Scatter,
} from "recharts";
import { Download } from "lucide-react";
import { apiFetch, API_BASE } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { cn, formatCurrency, pnlClass } from "@/lib/utils";

const REPORT_TABS = [
  { key: "by_symbol", label: "Symbol" },
  { key: "by_strategy", label: "Strategy" },
  { key: "by_time_of_day", label: "Time of Day" },
  { key: "by_day_of_week", label: "Day of Week" },
  { key: "by_month", label: "Monthly" },
  { key: "by_session", label: "Session" },
  { key: "by_direction", label: "Long vs Short" },
  { key: "by_asset_class", label: "Asset Class" },
  { key: "by_duration", label: "Duration" },
  { key: "by_size", label: "Position Size" },
  { key: "by_r_multiple", label: "R-Multiple" },
  { key: "by_mistake", label: "Mistakes" },
  { key: "by_emotion", label: "Emotions" },
  { key: "by_tag", label: "Tags" },
  { key: "by_account", label: "Accounts" },
];

export default function ReportsPage() {
  const user = useAppStore((s) => s.user);
  const currency = user?.preferences?.base_currency || "USD";
  const [activeTab, setActiveTab] = useState("by_symbol");

  const { data, isLoading } = useQuery({
    queryKey: ["reports-overview"],
    queryFn: () => apiFetch("/api/v1/reports/overview"),
  });

  const rows: any[] = data?.[activeTab] || [];
  const costs = data?.costs_breakdown;

  const tooltipStyle = {
    backgroundColor: "var(--bg-surface)",
    border: "1px solid var(--border-subtle)",
    borderRadius: "8px",
    fontSize: "12px",
  };

  const exportCsv = () => {
    const header = "Label,Trades,Wins,Losses,Win Rate %,Net P&L,Gross P&L,Costs,Profit Factor,Expectancy,Avg R\n";
    const body = rows
      .map((r) => `${r.label},${r.trades},${r.wins},${r.losses},${r.win_rate},${r.net_pnl},${r.gross_pnl},${r.costs},${r.profit_factor ?? ""},${r.expectancy},${r.avg_r ?? ""}`)
      .join("\n");
    const blob = new Blob([header + body], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `edgeledger_report_${activeTab}.csv`;
    a.click();
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Reports &amp; Analytics</h1>
          <p className="text-xs text-muted">16 dimensional performance breakdowns calculated from closed trades.</p>
        </div>
        <Button variant="outline" size="sm" onClick={exportCsv}>
          <Download className="h-3.5 w-3.5" /> Export Report CSV
        </Button>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-1.5">
        {REPORT_TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setActiveTab(t.key)}
            className={cn(
              "px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors",
              activeTab === t.key
                ? "bg-[#00D9C0] text-[#06211E] border-[#00D9C0] font-semibold"
                : "border-border bg-surface text-muted hover:text-foreground"
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {isLoading ? (
        <div className="text-xs text-muted p-6">Calculating reports…</div>
      ) : (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <Card className="lg:col-span-2">
              <CardHeader>
                <CardTitle>Net P&amp;L by {REPORT_TABS.find((t) => t.key === activeTab)?.label}</CardTitle>
              </CardHeader>
              <CardContent className="h-[280px]">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={rows}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(100,116,139,0.18)" />
                    <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#8494AB" }} />
                    <YAxis tick={{ fontSize: 10, fill: "#8494AB" }} width={60} />
                    <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => formatCurrency(Number(v), currency, true)} />
                    <Bar dataKey="net_pnl" radius={[4, 4, 0, 0]}>
                      {rows.map((r, i) => (
                        <Cell key={i} fill={r.net_pnl >= 0 ? "#10B981" : "#EF4444"} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </CardContent>
            </Card>

            <Card>
              <CardHeader><CardTitle>Commissions &amp; Fees Drag</CardTitle></CardHeader>
              <CardContent className="space-y-3 text-xs">
                {costs && [
                  { l: "Gross P&L", v: formatCurrency(costs.gross_pnl, currency, true), cls: pnlClass(costs.gross_pnl) },
                  { l: "Commissions", v: formatCurrency(-costs.commissions, currency), cls: "text-loss" },
                  { l: "Exchange / Reg Fees", v: formatCurrency(-costs.fees, currency), cls: "text-loss" },
                  { l: "Swap / Financing", v: formatCurrency(-costs.swap, currency), cls: "text-loss" },
                  { l: "Total Trading Costs", v: formatCurrency(-costs.total, currency), cls: "text-loss font-bold" },
                  { l: "Net Realized P&L", v: formatCurrency(costs.net_pnl, currency, true), cls: cn("font-bold", pnlClass(costs.net_pnl)) },
                ].map((item) => (
                  <div key={item.l} className="flex justify-between py-1.5 border-b border-border/50 last:border-0">
                    <span className="text-muted">{item.l}</span>
                    <span className={cn("font-mono", item.cls)}>{item.v}</span>
                  </div>
                ))}
              </CardContent>
            </Card>
          </div>

          {/* Statistical Table */}
          <Card className="overflow-hidden">
            <CardHeader><CardTitle>Detailed Statistical Breakdown</CardTitle></CardHeader>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-elevated/60 text-muted border-b border-border">
                  <tr>
                    <th className="text-left px-4 py-2">Bucket</th>
                    <th className="text-right px-3 py-2">Trades</th>
                    <th className="text-right px-3 py-2">Win Rate</th>
                    <th className="text-right px-3 py-2">Profit Factor</th>
                    <th className="text-right px-3 py-2">Expectancy</th>
                    <th className="text-right px-3 py-2">Avg R</th>
                    <th className="text-right px-3 py-2">Costs</th>
                    <th className="text-right px-4 py-2">Net P&amp;L</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.label} className="border-b border-border/50 hover:bg-elevated/30 font-mono">
                      <td className="px-4 py-2 font-sans font-medium">{r.label}</td>
                      <td className="px-3 py-2 text-right">{r.trades}</td>
                      <td className="px-3 py-2 text-right">{r.win_rate}%</td>
                      <td className="px-3 py-2 text-right">{r.profit_factor ?? "∞"}</td>
                      <td className={cn("px-3 py-2 text-right", pnlClass(r.expectancy))}>{formatCurrency(r.expectancy, currency, true)}</td>
                      <td className="px-3 py-2 text-right">{r.avg_r !== null ? `${r.avg_r}R` : "—"}</td>
                      <td className="px-3 py-2 text-right text-muted">{formatCurrency(r.costs, currency)}</td>
                      <td className={cn("px-4 py-2 text-right font-bold", pnlClass(r.net_pnl))}>{formatCurrency(r.net_pnl, currency, true)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          {/* Scatter Plot: Holding Duration vs Net P&L */}
          <Card>
            <CardHeader><CardTitle>Holding Duration (min) vs Net P&amp;L Scatter</CardTitle></CardHeader>
            <CardContent className="h-[260px]">
              <ResponsiveContainer width="100%" height="100%">
                <ScatterChart>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(100,116,139,0.18)" />
                  <XAxis type="number" dataKey="duration_min" name="Minutes" tick={{ fontSize: 10, fill: "#8494AB" }} />
                  <YAxis type="number" dataKey="net_pnl" name="Net P&L" tick={{ fontSize: 10, fill: "#8494AB" }} width={60} />
                  <Tooltip contentStyle={tooltipStyle} cursor={{ strokeDasharray: "3 3" }} />
                  <Scatter data={data?.scatter || []} fill="#4F6EF7" />
                </ScatterChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}

"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  LineChart,
  Line,
  BarChart,
  Bar,
  PieChart,
  Pie,
  Cell,
  RadarChart,
  Radar,
  PolarGrid,
  PolarAngleAxis,
  PolarRadiusAxis,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";
import {
  ArrowUpRight,
  ArrowDownRight,
  SlidersHorizontal,
  RotateCcw,
  Save,
  Sparkles,
  Plus,
  GripVertical,
  Eye,
  EyeOff,
  ChevronUp,
  ChevronDown,
  Filter,
  CalendarDays,
} from "lucide-react";
import { apiFetch, buildQuery } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  Modal,
  Select,
  Skeleton,
} from "@/components/ui/primitives";
import {
  cn,
  formatCurrency,
  formatDuration,
  formatNumber,
  formatPercent,
  pnlClass,
  sessionLabel,
} from "@/lib/utils";
import { TradeTargetWidget } from "@/components/targets/TradeTargetWidget";
import { TradingRulesCard } from "@/components/dashboard/TradingRulesCard";

interface WidgetCfg {
  id: string;
  title: string;
  visible: boolean;
  order: number;
  size: string;
}

export default function DashboardPage() {
  const qc = useQueryClient();
  const { user, filters, setFilter, resetFilters, toast } = useAppStore();
  const currency = user?.preferences?.base_currency || "USD";
  const displayTz = user?.preferences?.timezone || "UTC";
  const [customizeOpen, setCustomizeOpen] = useState(false);
  const [draftWidgets, setDraftWidgets] = useState<WidgetCfg[]>([]);
  const [dailyView, setDailyView] = useState<"chart" | "table">("chart");

  const toTzDateKey = (iso: string | null | undefined): string => {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
    try {
      return new Intl.DateTimeFormat("en-CA", {
        timeZone: displayTz,
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).format(d);
    } catch {
      return d.toISOString().slice(0, 10);
    }
  };

  const toTzDateLabel = (iso: string | null | undefined): string => {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
    try {
      return d.toLocaleDateString("en-US", {
        timeZone: displayTz,
        month: "short",
        day: "2-digit",
        year: "numeric",
      });
    } catch {
      return d.toLocaleDateString("en-US", {
        month: "short",
        day: "2-digit",
        year: "numeric",
      });
    }
  };

  const { data: accounts = [] } = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiFetch("/api/v1/accounts"),
  });
  const { data: strategies = [] } = useQuery({
    queryKey: ["strategies"],
    queryFn: () => apiFetch("/api/v1/strategies"),
  });
  const { data: tags = [] } = useQuery({
    queryKey: ["tags"],
    queryFn: () => apiFetch("/api/v1/tags"),
  });

  const queryStr = buildQuery({
    account_id: filters.account_id,
    asset_class: filters.asset_class,
    strategy_id: filters.strategy_id,
    direction: filters.direction,
    tag_id: filters.tag_id,
    symbol: filters.symbol,
    date_from: filters.date_from,
    date_to: filters.date_to,
    include_demo: filters.include_demo,
  });

  const { data: dash, isLoading } = useQuery({
    queryKey: ["dashboard-summary", queryStr],
    queryFn: () => apiFetch(`/api/v1/dashboard/summary${queryStr}`),
  });

  const { data: layoutData } = useQuery({
    queryKey: ["dashboard-layout"],
    queryFn: () => apiFetch("/api/v1/dashboard/layout"),
  });

  const loadDemoMut = useMutation({
    mutationFn: () => apiFetch("/api/v1/users/demo-data/load", { method: "POST" }),
    onSuccess: (res: any) => {
      toast({ title: "Synthetic demo loaded", description: res.message });
      qc.invalidateQueries();
    },
  });

  const saveLayoutMut = useMutation({
    mutationFn: (widgets: WidgetCfg[]) =>
      apiFetch("/api/v1/dashboard/layout", {
        method: "PUT",
        body: JSON.stringify({ name: "Custom Layout", widgets }),
      }),
    onSuccess: () => {
      toast({ title: "Dashboard layout saved" });
      qc.invalidateQueries({ queryKey: ["dashboard-layout"] });
      setCustomizeOpen(false);
    },
  });

  const resetLayoutMut = useMutation({
    mutationFn: () => apiFetch("/api/v1/dashboard/layout/reset", { method: "POST" }),
    onSuccess: () => {
      toast({ title: "Layout reset to default" });
      qc.invalidateQueries({ queryKey: ["dashboard-layout"] });
      setCustomizeOpen(false);
    },
  });

  const widgets: WidgetCfg[] = [...(layoutData?.widgets || [])].sort((a, b) => a.order - b.order);
  const m = dash?.metrics;

  const openCustomize = () => {
    setDraftWidgets(widgets.map((w) => ({ ...w })));
    setCustomizeOpen(true);
  };

  const moveWidget = (idx: number, dir: -1 | 1) => {
    const next = [...draftWidgets];
    const target = idx + dir;
    if (target < 0 || target >= next.length) return;
    [next[idx], next[target]] = [next[target], next[idx]];
    setDraftWidgets(next.map((w, i) => ({ ...w, order: i })));
  };

  const tooltipStyle = {
    backgroundColor: "var(--bg-surface)",
    border: "1px solid var(--border-subtle)",
    borderRadius: "8px",
    fontSize: "12px",
    color: "var(--text-primary)",
  };

  const renderWidget = (w: WidgetCfg) => {
    if (!w.visible || !dash || !m) return null;

    switch (w.id) {
      case "kpi_grid": {
        const kpis = [
          {
            label: "Net P&L",
            value: formatCurrency(m.net_pnl, currency, true),
            sub: `Gross ${formatCurrency(m.gross_pnl, currency, true)}`,
            tone: pnlClass(m.net_pnl),
            stripe: m.net_pnl >= 0 ? "from-emerald-500 to-teal-400" : "from-rose-500 to-pink-500",
            chip: m.net_pnl >= 0 ? "bg-emerald-500/15 text-emerald-500 dark:text-emerald-400" : "bg-rose-500/15 text-rose-500 dark:text-rose-400",
            icon: m.net_pnl >= 0 ? ArrowUpRight : ArrowDownRight,
          },
          {
            label: "Trade Win Rate",
            value: formatPercent(m.win_rate),
            sub: `${m.winning_trades}W · ${m.losing_trades}L · ${m.breakeven_trades}BE`,
            tone: m.win_rate >= 50 ? "text-profit" : "text-foreground",
            stripe: "from-indigo-500 to-violet-500",
          },
          {
            label: "Profit Factor",
            value: m.profit_factor_infinite ? "∞" : m.profit_factor !== null ? formatNumber(m.profit_factor) : "—",
            sub: `Win/Loss ${m.win_loss_ratio ?? "—"}`,
            tone: (m.profit_factor || 0) >= 1.5 || m.profit_factor_infinite ? "text-profit" : "text-foreground",
            stripe: "from-cyan-500 to-sky-400",
          },
          {
            label: "Expectancy",
            value: formatCurrency(m.expectancy, currency, true),
            sub: `Avg R: ${m.avg_r_multiple !== null ? `${m.avg_r_multiple}R` : "—"}`,
            tone: pnlClass(m.expectancy),
            stripe: "from-fuchsia-500 to-violet-500",
          },
          {
            label: "Current Balance",
            value: formatCurrency(m.current_balance, currency),
            sub: `Init ${formatCurrency(m.initial_balance, currency)}`,
            stripe: "from-blue-500 to-indigo-500",
          },
          {
            label: "Max Drawdown",
            value: formatCurrency(-m.max_drawdown, currency),
            sub: `${formatPercent(m.max_drawdown_pct)} · Avg ${formatCurrency(-m.avg_drawdown, currency)}`,
            tone: m.max_drawdown > 0 ? "text-loss" : "text-muted",
            stripe: "from-rose-500 to-orange-400",
          },
          {
            label: "Day Win Rate",
            value: formatPercent(m.day_win_rate),
            sub: `${m.winning_days}W / ${m.trading_days} days`,
            stripe: "from-violet-500 to-indigo-400",
          },
          {
            label: "Avg Win / Loss",
            value: formatCurrency(m.avg_win, currency),
            sub: `Avg loss ${formatCurrency(m.avg_loss, currency)} · R:R ${m.avg_planned_rr ?? "—"}`,
            tone: "text-profit",
            stripe: "from-emerald-400 to-cyan-400",
          },
          {
            label: "Total Costs",
            value: formatCurrency(m.total_costs, currency),
            sub: `Comm ${formatCurrency(m.total_commissions, currency)} · Fees ${formatCurrency(m.total_fees, currency)}`,
            stripe: "from-amber-500 to-orange-400",
          },
          {
            label: "Streaks & Duration",
            value: `${m.max_win_streak}W / ${m.max_loss_streak}L`,
            sub: `Avg hold ${formatDuration(m.avg_holding_duration_seconds)}`,
            stripe: "from-teal-500 to-cyan-400",
          },
          {
            label: "Best / Worst Day",
            value: m.best_day ? formatCurrency(m.best_day.net_pnl, currency, true) : "—",
            sub: m.worst_day ? `Worst ${formatCurrency(m.worst_day.net_pnl, currency, true)}` : "—",
            tone: m.best_day ? "text-profit" : "text-muted",
            stripe: "from-pink-500 to-fuchsia-500",
          },
          {
            label: "Sharpe / Sortino",
            value: `${m.sharpe_ratio ?? "—"} / ${m.sortino_ratio ?? "—"}`,
            sub: `Total ${m.total_trades} (${m.open_trades} open)`,
            stripe: "from-sky-500 to-indigo-500",
          },
        ];
        return (
          <div key={w.id} className="col-span-full grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
            {kpis.map((k) => (
              <Card key={k.label} className="relative overflow-hidden p-3.5 hover:-translate-y-0.5 transition-all">
                <div className={cn("absolute top-0 left-0 right-0 h-[3px] bg-gradient-to-r opacity-90", k.stripe)} />
                <div className="text-[11px] font-medium text-muted flex items-center justify-between pt-0.5">
                  <span>{k.label}</span>
                  {k.icon && (
                    <span className={cn("h-5 w-5 rounded-md flex items-center justify-center", k.chip)}>
                      <k.icon className="h-3.5 w-3.5" />
                    </span>
                  )}
                </div>
                <div className={cn("mt-1.5 text-base font-bold font-mono tabular-nums truncate", k.tone || "text-foreground")}>
                  {k.value}
                </div>
                <div className="mt-1 text-[10px] text-muted truncate">{k.sub}</div>
              </Card>
            ))}
          </div>
        );
      }

      case "equity_curve":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-2">
            <CardHeader>
              <CardTitle>Account Equity Curve</CardTitle>
              <Badge variant="outline" className="font-mono">{formatCurrency(m.current_balance, currency)}</Badge>
            </CardHeader>
            <CardContent className="h-[260px]">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={m.equity_curve}>
                  <defs>
                    <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#6366F1" stopOpacity={0.42} />
                      <stop offset="50%" stopColor="#06B6D4" stopOpacity={0.18} />
                      <stop offset="95%" stopColor="#06B6D4" stopOpacity={0.01} />
                    </linearGradient>
                    <linearGradient id="eqStroke" x1="0" y1="0" x2="1" y2="0">
                      <stop offset="0%" stopColor="#6366F1" />
                      <stop offset="55%" stopColor="#A855F7" />
                      <stop offset="100%" stopColor="#06B6D4" />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(129,140,248,0.14)" />
                  <XAxis dataKey="date" tick={{ fontSize: 11, fill: "#8E9FBF" }} />
                  <YAxis tick={{ fontSize: 11, fill: "#8E9FBF" }} width={64} />
                  <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => formatCurrency(Number(v), currency)} />
                  <Area type="monotone" dataKey="equity" stroke="url(#eqStroke)" strokeWidth={2.5} fill="url(#eqGrad)" />
                </AreaChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        );

      case "cumulative_pnl":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-1">
            <CardHeader>
              <CardTitle>Cumulative Net P&amp;L</CardTitle>
              <span className={cn("text-xs font-mono font-semibold", pnlClass(m.net_pnl))}>
                {formatCurrency(m.net_pnl, currency, true)}
              </span>
            </CardHeader>
            <CardContent className="h-[260px]">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={m.equity_curve}>
                  <defs>
                    <linearGradient id="cumPnlStroke" x1="0" y1="0" x2="1" y2="0">
                      <stop offset="0%" stopColor="#10B981" />
                      <stop offset="100%" stopColor="#06B6D4" />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(129,140,248,0.14)" />
                  <XAxis dataKey="date" tick={{ fontSize: 10, fill: "#8E9FBF" }} />
                  <YAxis tick={{ fontSize: 10, fill: "#8E9FBF" }} width={56} />
                  <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => formatCurrency(Number(v), currency, true)} />
                  <Line type="monotone" dataKey="cumulative_pnl" stroke="url(#cumPnlStroke)" strokeWidth={2.5} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        );

      case "daily_pnl": {
        const dailyDesc = [...(m.daily_pnl || [])].reverse();
        return (
          <Card key={w.id} className="col-span-full lg:col-span-2">
            <CardHeader className="flex-wrap gap-2">
              <div className="flex items-center gap-2">
                <CardTitle>Daily Net P&amp;L</CardTitle>
                <span className="text-[11px] text-muted">{m.trading_days} trading days</span>
              </div>
              <div className="inline-flex rounded-lg border border-border bg-canvas p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setDailyView("chart")}
                  className={cn(
                    "px-2.5 py-0.5 rounded-md font-medium transition-colors",
                    dailyView === "chart"
                      ? "bg-elevated text-foreground border border-border"
                      : "text-muted hover:text-foreground"
                  )}
                >
                  Chart
                </button>
                <button
                  type="button"
                  onClick={() => setDailyView("table")}
                  className={cn(
                    "px-2.5 py-0.5 rounded-md font-medium transition-colors",
                    dailyView === "table"
                      ? "bg-elevated text-foreground border border-border"
                      : "text-muted hover:text-foreground"
                  )}
                >
                  Daily Log
                </button>
              </div>
            </CardHeader>
            {dailyView === "chart" ? (
              <CardContent className="h-[240px]">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={m.daily_pnl}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(100,116,139,0.18)" />
                    <XAxis dataKey="date" tick={{ fontSize: 10, fill: "#8494AB" }} />
                    <YAxis tick={{ fontSize: 10, fill: "#8494AB" }} width={56} />
                    <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => formatCurrency(Number(v), currency, true)} />
                    <Bar dataKey="net_pnl" radius={[4, 4, 0, 0]}>
                      {m.daily_pnl.map((d: any, i: number) => (
                        <Cell key={i} fill={d.net_pnl >= 0 ? "#10B981" : "#EF4444"} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </CardContent>
            ) : (
              <CardContent className="p-0 h-[240px] overflow-auto">
                <table className="w-full text-xs">
                  <thead className="sticky top-0 bg-elevated text-muted border-b border-border">
                    <tr>
                      <th className="text-left px-4 py-2 font-medium">Date</th>
                      <th className="text-right px-3 py-2 font-medium">Trades</th>
                      <th className="text-right px-3 py-2 font-medium">W / L</th>
                      <th className="text-right px-3 py-2 font-medium">Win Rate</th>
                      <th className="text-right px-4 py-2 font-medium">Net P&amp;L</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dailyDesc.map((d: any) => {
                      const wr = d.trades > 0 ? Math.round((d.wins / d.trades) * 100) : 0;
                      return (
                        <tr key={d.date} className="border-b border-border/50 hover:bg-elevated/30">
                          <td className="px-4 py-1.5 font-mono">
                            <Link href={`/journal?date=${d.date}`} className="text-accent hover:underline">
                              {d.date}
                            </Link>
                          </td>
                          <td className="px-3 py-1.5 text-right font-mono">{d.trades}</td>
                          <td className="px-3 py-1.5 text-right font-mono text-muted">
                            {d.wins}W / {d.losses}L
                          </td>
                          <td className="px-3 py-1.5 text-right font-mono">{wr}%</td>
                          <td className={cn("px-4 py-1.5 text-right font-mono font-semibold tabular-nums", pnlClass(d.net_pnl))}>
                            {formatCurrency(d.net_pnl, currency, true)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </CardContent>
            )}
          </Card>
        );
      }

      case "drawdown_chart":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-1">
            <CardHeader>
              <CardTitle>Drawdown Curve</CardTitle>
              <span className="text-xs font-mono text-loss">{formatPercent(-m.max_drawdown_pct)}</span>
            </CardHeader>
            <CardContent className="h-[240px]">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={m.equity_curve}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(100,116,139,0.18)" />
                  <XAxis dataKey="date" tick={{ fontSize: 10, fill: "#8494AB" }} />
                  <YAxis tick={{ fontSize: 10, fill: "#8494AB" }} width={56} />
                  <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => formatCurrency(Number(v), currency)} />
                  <Area type="monotone" dataKey="drawdown" stroke="#EF4444" fill="rgba(239,68,68,0.22)" />
                </AreaChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        );

      case "win_loss_dist":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-1">
            <CardHeader>
              <CardTitle>Win / Loss Distribution</CardTitle>
            </CardHeader>
            <CardContent className="h-[240px] flex items-center">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={dash.win_loss_distribution}
                    dataKey="value"
                    nameKey="name"
                    innerRadius={52}
                    outerRadius={82}
                    paddingAngle={3}
                  >
                    {dash.win_loss_distribution.map((entry: any, i: number) => (
                      <Cell key={i} fill={entry.color} />
                    ))}
                  </Pie>
                  <Tooltip contentStyle={tooltipStyle} />
                </PieChart>
              </ResponsiveContainer>
              <div className="space-y-2 pr-3 text-xs shrink-0">
                {dash.win_loss_distribution.map((e: any) => (
                  <div key={e.name} className="flex items-center gap-2">
                    <span className="h-2.5 w-2.5 rounded-full" style={{ background: e.color }} />
                    <span className="text-muted">{e.name}</span>
                    <span className="font-mono font-semibold ml-auto">{e.value}</span>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        );

      case "radar_chart":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-1">
            <CardHeader>
              <CardTitle>Trading Performance Radar</CardTitle>
            </CardHeader>
            <CardContent className="h-[240px]">
              <ResponsiveContainer width="100%" height="100%">
                <RadarChart data={dash.radar}>
                  <defs>
                    <linearGradient id="radarGrad" x1="0" y1="0" x2="1" y2="1">
                      <stop offset="0%" stopColor="#A855F7" stopOpacity={0.5} />
                      <stop offset="100%" stopColor="#06B6D4" stopOpacity={0.35} />
                    </linearGradient>
                  </defs>
                  <PolarGrid stroke="rgba(129,140,248,0.28)" />
                  <PolarAngleAxis dataKey="metric" tick={{ fontSize: 10, fill: "#8E9FBF" }} />
                  <PolarRadiusAxis domain={[0, 100]} tick={false} axisLine={false} />
                  <Radar name="Score" dataKey="score" stroke="#A855F7" strokeWidth={2} fill="url(#radarGrad)" fillOpacity={0.7} />
                  <Tooltip contentStyle={tooltipStyle} />
                </RadarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        );

      case "monthly_perf":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-1">
            <CardHeader>
              <CardTitle>Monthly Performance</CardTitle>
            </CardHeader>
            <CardContent className="h-[240px]">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={m.monthly_performance}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(100,116,139,0.18)" />
                  <XAxis dataKey="month" tick={{ fontSize: 10, fill: "#8494AB" }} />
                  <YAxis tick={{ fontSize: 10, fill: "#8494AB" }} width={56} />
                  <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => formatCurrency(Number(v), currency, true)} />
                  <Bar dataKey="net_pnl" radius={[4, 4, 0, 0]}>
                    {m.monthly_performance.map((mo: any, i: number) => (
                      <Cell key={i} fill={mo.net_pnl >= 0 ? "#10B981" : "#EF4444"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        );

      case "calendar_mini": {
        const dailyRows = [...(m.daily_pnl || [])].reverse();
        return (
          <Card key={w.id} className="col-span-full">
            <CardHeader>
              <CardTitle>Recent Daily Performance &amp; Date Log</CardTitle>
              <Link href="/calendar" className="text-xs text-accent hover:underline">Open Full Calendar →</Link>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid grid-cols-4 sm:grid-cols-7 lg:grid-cols-10 gap-2">
                {m.daily_pnl.slice(-20).map((d: any) => (
                  <Link
                    key={d.date}
                    href={`/journal?date=${d.date}`}
                    className={cn(
                      "rounded-lg border p-2 text-center transition-transform hover:-translate-y-0.5",
                      d.net_pnl > 0.01
                        ? "border-emerald-500/30 bg-emerald-500/10"
                        : d.net_pnl < -0.01
                        ? "border-red-500/30 bg-red-500/10"
                        : "border-border bg-elevated/40"
                    )}
                  >
                    <div className="text-[10px] text-muted">{d.date.slice(5)}</div>
                    <div className={cn("text-xs font-mono font-semibold mt-0.5", pnlClass(d.net_pnl))}>
                      {d.net_pnl >= 0 ? "+" : ""}{Math.round(d.net_pnl)}
                    </div>
                    <div className="text-[9px] text-muted">{d.trades}t</div>
                  </Link>
                ))}
              </div>

              {dailyRows.length > 0 && (
                <div className="rounded-xl border border-border overflow-hidden">
                  <div className="max-h-[240px] overflow-auto">
                    <table className="w-full text-xs">
                      <thead className="sticky top-0 bg-elevated text-muted border-b border-border">
                        <tr>
                          <th className="text-left px-4 py-2 font-medium">Date</th>
                          <th className="text-right px-3 py-2 font-medium">Trades</th>
                          <th className="text-right px-3 py-2 font-medium">W / L</th>
                          <th className="text-right px-3 py-2 font-medium">Win Rate</th>
                          <th className="text-right px-3 py-2 font-medium">Gross P&amp;L</th>
                          <th className="text-right px-3 py-2 font-medium">Net P&amp;L</th>
                          <th className="text-right px-4 py-2 font-medium">Daily Update</th>
                        </tr>
                      </thead>
                      <tbody>
                        {dailyRows.map((d: any) => {
                          const wr = d.trades > 0 ? Math.round((d.wins / d.trades) * 100) : 0;
                          return (
                            <tr key={d.date} className="border-b border-border/50 last:border-0 hover:bg-elevated/30">
                              <td className="px-4 py-2 font-mono font-medium whitespace-nowrap">{d.date}</td>
                              <td className="px-3 py-2 text-right font-mono">{d.trades}</td>
                              <td className="px-3 py-2 text-right font-mono text-muted whitespace-nowrap">
                                {d.wins}W / {d.losses}L
                              </td>
                              <td className="px-3 py-2 text-right font-mono">{wr}%</td>
                              <td className={cn("px-3 py-2 text-right font-mono tabular-nums whitespace-nowrap", pnlClass(d.gross_pnl))}>
                                {formatCurrency(d.gross_pnl, currency, true)}
                              </td>
                              <td className={cn("px-3 py-2 text-right font-mono font-semibold tabular-nums whitespace-nowrap", pnlClass(d.net_pnl))}>
                                {formatCurrency(d.net_pnl, currency, true)}
                              </td>
                              <td className="px-4 py-2 text-right whitespace-nowrap">
                                <Link href={`/journal?date=${d.date}`} className="text-[11px] text-accent hover:underline font-medium">
                                  Journal →
                                </Link>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        );
      }

      case "strategy_perf":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-2">
            <CardHeader>
              <CardTitle>Strategy Performance</CardTitle>
              <Link href="/strategies" className="text-xs text-accent hover:underline">Manage Playbooks →</Link>
            </CardHeader>
            <CardContent className="space-y-2.5">
              {dash.strategy_performance.map((s: any) => (
                <div key={s.strategy_id} className="flex items-center justify-between gap-3 rounded-lg border border-border px-3 py-2">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className="h-2.5 w-2.5 rounded-full shrink-0" style={{ background: s.color }} />
                    <span className="text-xs font-medium truncate">{s.name}</span>
                    <Badge variant="outline">{s.trades} trades</Badge>
                  </div>
                  <div className="flex items-center gap-4 text-xs font-mono tabular-nums shrink-0">
                    <span className="text-muted">{s.win_rate}% WR</span>
                    <span className={cn("font-semibold", pnlClass(s.net_pnl))}>
                      {formatCurrency(s.net_pnl, currency, true)}
                    </span>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        );

      case "session_perf":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-1">
            <CardHeader>
              <CardTitle>Trading Session Performance</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {dash.session_performance.map((s: any) => (
                <div key={s.session} className="flex items-center justify-between text-xs py-1.5 border-b border-border/60 last:border-0">
                  <div>
                    <div className="font-medium">{sessionLabel(s.session)}</div>
                    <div className="text-[10px] text-muted">{s.trades} trades · {s.win_rate}% WR</div>
                  </div>
                  <div className={cn("font-mono font-semibold tabular-nums", pnlClass(s.net_pnl))}>
                    {formatCurrency(s.net_pnl, currency, true)}
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        );

      case "recent_trades":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-2">
            <CardHeader>
              <CardTitle>Recent Trades</CardTitle>
              <Link href="/trades" className="text-xs text-accent hover:underline">View All Trades →</Link>
            </CardHeader>
            <CardContent className="overflow-x-auto p-0">
              <table className="w-full text-xs">
                <thead className="bg-elevated/50 text-muted border-b border-border">
                  <tr>
                    <th className="text-left px-4 py-2 font-medium whitespace-nowrap">Date</th>
                    <th className="text-left px-3 py-2 font-medium">Symbol</th>
                    <th className="text-left px-3 py-2 font-medium">Side</th>
                    <th className="text-left px-3 py-2 font-medium">Status</th>
                    <th className="text-right px-3 py-2 font-medium whitespace-nowrap">R-Mult</th>
                    <th className="text-right px-4 py-2 font-medium whitespace-nowrap">Net P&amp;L</th>
                  </tr>
                </thead>
                <tbody>
                  {dash.recent_trades.map((t: any) => {
                    const ts = t.exit_time || t.entry_time;
                    const dayKey = toTzDateKey(ts);
                    return (
                      <tr key={t.id} className="border-b border-border/50 hover:bg-elevated/30">
                        <td className="px-4 py-2 whitespace-nowrap font-mono text-[11px] text-muted">
                          {dayKey ? (
                            <Link href={`/journal?date=${dayKey}`} className="hover:text-accent hover:underline">
                              {toTzDateLabel(ts)}
                            </Link>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="px-3 py-2">
                          <Link href={`/trades/${t.id}`} className="font-semibold text-foreground hover:text-accent">
                            {t.symbol}
                          </Link>
                        </td>
                        <td className="px-3 py-2">
                          <Badge variant={t.direction === "long" ? "profit" : "loss"}>{t.direction.toUpperCase()}</Badge>
                        </td>
                        <td className="px-3 py-2 capitalize text-muted">{t.status}</td>
                        <td className="px-3 py-2 text-right font-mono">{t.r_multiple !== null ? `${t.r_multiple}R` : "—"}</td>
                        <td className={cn("px-4 py-2 text-right font-mono font-semibold tabular-nums whitespace-nowrap", pnlClass(t.net_pnl))}>
                          {formatCurrency(t.net_pnl, currency, true)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </CardContent>
          </Card>
        );

      case "open_positions":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-1">
            <CardHeader>
              <CardTitle>Open Positions ({dash.open_positions.length})</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {dash.open_positions.length === 0 ? (
                <p className="text-xs text-muted py-4 text-center">No open positions.</p>
              ) : (
                dash.open_positions.map((t: any) => (
                  <Link
                    key={t.id}
                    href={`/trades/${t.id}`}
                    className="flex items-center justify-between rounded-lg border border-border p-2.5 hover:border-accent/50"
                  >
                    <div>
                      <div className="text-xs font-semibold">{t.symbol} <span className="text-[10px] text-muted">({t.direction})</span></div>
                      <div className="text-[10px] text-muted font-mono">Entry {t.entry_price} · Qty {t.quantity}</div>
                    </div>
                    <Badge variant="accent">Open</Badge>
                  </Link>
                ))
              )}
            </CardContent>
          </Card>
        );

      case "trade_targets":
        return <TradeTargetWidget key={w.id} accountId={filters.account_id} />;

      default:
        return null;
    }
  };

  return (
    <div className="space-y-5">
      {/* Colorful Gradient Hero Header */}
      <div className="relative overflow-hidden rounded-2xl border border-indigo-400/25 bg-gradient-to-r from-indigo-500/12 via-violet-500/10 to-cyan-500/12 p-4 sm:p-5 glass-surface">
        <div className="absolute -right-12 -top-12 h-40 w-40 rounded-full bg-cyan-400/15 blur-3xl pointer-events-none" />
        <div className="absolute -left-12 -bottom-12 h-40 w-40 rounded-full bg-fuchsia-500/15 blur-3xl pointer-events-none" />
        <div className="relative flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h1 className="text-xl sm:text-2xl font-extrabold tracking-tight">
              <span className="text-gradient">Performance Dashboard</span>
            </h1>
            <p className="text-xs text-muted mt-0.5">Real-time analytics calculated directly from your persisted execution records.</p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            {dash?.has_synthetic_demo && (
              <Badge variant="warn">Includes Synthetic Demo Data</Badge>
            )}
            <Button variant="outline" size="sm" onClick={openCustomize}>
              <SlidersHorizontal className="h-3.5 w-3.5" /> Customize Widgets
            </Button>
            <Button variant="secondary" size="sm" onClick={() => loadDemoMut.mutate()} disabled={loadDemoMut.isPending}>
              <Sparkles className="h-3.5 w-3.5 text-fuchsia-400" /> Load Demo Data
            </Button>
          </div>
        </div>
      </div>

      {/* Filters */}
      <Card className="p-3 space-y-2.5">
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-7 gap-2 items-center">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-muted col-span-2 sm:col-span-3 lg:col-span-1">
            <Filter className="h-3.5 w-3.5" /> Filters
          </div>
          <Select value={filters.account_id} onChange={(e) => setFilter("account_id", e.target.value)} className="h-8 text-xs">
            <option value="">All Accounts</option>
            {accounts.map((a: any) => (
              <option key={a.id} value={a.id}>{a.name}</option>
            ))}
          </Select>
          <Select value={filters.asset_class} onChange={(e) => setFilter("asset_class", e.target.value)} className="h-8 text-xs">
            <option value="">All Markets</option>
            <option value="stocks">Stocks</option>
            <option value="futures">Futures</option>
            <option value="forex">Forex</option>
            <option value="options">Options</option>
            <option value="crypto">Crypto</option>
            <option value="cfd">CFDs</option>
            <option value="indian_equity">NSE/BSE Equity</option>
            <option value="indian_fno">NSE/BSE F&amp;O</option>
          </Select>
          <Select value={filters.strategy_id} onChange={(e) => setFilter("strategy_id", e.target.value)} className="h-8 text-xs">
            <option value="">All Strategies</option>
            {strategies.map((s: any) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </Select>
          <Select value={filters.tag_id} onChange={(e) => setFilter("tag_id", e.target.value)} className="h-8 text-xs">
            <option value="">All Tags</option>
            {tags.map((t: any) => (
              <option key={t.id} value={t.id}>{t.name}</option>
            ))}
          </Select>
          <Select value={filters.direction} onChange={(e) => setFilter("direction", e.target.value)} className="h-8 text-xs">
            <option value="">Long &amp; Short</option>
            <option value="long">Long Only</option>
            <option value="short">Short Only</option>
          </Select>
          <Input
            placeholder="Symbol…"
            value={filters.symbol}
            onChange={(e) => setFilter("symbol", e.target.value)}
            className="h-8 text-xs"
          />
        </div>

        {/* Date Range Filter Row (records filtered daily by entry date) */}
        <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-border/50">
          <div className="flex items-center gap-1.5 text-xs font-medium text-muted">
            <CalendarDays className="h-3.5 w-3.5" /> Date Range
          </div>
          <Input
            type="date"
            aria-label="From date"
            value={filters.date_from}
            onChange={(e) => setFilter("date_from", e.target.value)}
            className="h-8 text-xs w-[150px]"
          />
          <span className="text-[11px] text-muted">to</span>
          <Input
            type="date"
            aria-label="To date"
            value={filters.date_to}
            onChange={(e) => setFilter("date_to", e.target.value)}
            className="h-8 text-xs w-[150px]"
          />
          <Button variant="ghost" size="sm" onClick={resetFilters} className="h-8 ml-auto">
            <RotateCcw className="h-3.5 w-3.5" /> Reset
          </Button>
        </div>
      </Card>

      {/* Informational 2027 Trading Rules & Discipline Card */}
      <TradingRulesCard />

      {isLoading ? (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-44" />
          ))}
        </div>
      ) : !m || m.total_trades === 0 ? (
        <Card>
          <EmptyState
            icon={<Plus className="h-6 w-6" />}
            title="No trades match your current view"
            description="Log your first trade manually, import a CSV broker statement, or load our clearly labeled synthetic demo dataset to explore all analytics."
            action={
              <div className="flex items-center gap-2 justify-center flex-wrap">
                <Link href="/trades" className="inline-flex h-9 items-center rounded-lg bg-accent px-4 text-xs font-medium text-white hover:bg-accent-hover">
                  Log a Trade
                </Link>
                <Link href="/import" className="inline-flex h-9 items-center rounded-lg border border-border px-4 text-xs font-medium hover:bg-elevated">
                  Import CSV
                </Link>
                <Button variant="secondary" size="md" onClick={() => loadDemoMut.mutate()}>
                  Load Synthetic Demo
                </Button>
              </div>
            }
          />
        </Card>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          {widgets.map((w) => renderWidget(w))}
        </div>
      )}

      {/* Customize Widgets Modal */}
      <Modal open={customizeOpen} onClose={() => setCustomizeOpen(false)} title="Customize Dashboard Layout">
        <p className="text-xs text-muted mb-3">Show, hide, or reorder widgets. Saved layouts persist per user in the database.</p>
        <div className="space-y-2 max-h-[55vh] overflow-y-auto pr-1">
          {draftWidgets.map((w, idx) => (
            <div key={w.id} className="flex items-center justify-between gap-2 rounded-lg border border-border px-3 py-2 bg-canvas">
              <div className="flex items-center gap-2 min-w-0">
                <GripVertical className="h-3.5 w-3.5 text-muted shrink-0" />
                <span className="text-xs font-medium truncate">{w.title}</span>
              </div>
              <div className="flex items-center gap-1 shrink-0">
                <button onClick={() => moveWidget(idx, -1)} disabled={idx === 0} className="p-1 rounded hover:bg-elevated disabled:opacity-30">
                  <ChevronUp className="h-3.5 w-3.5" />
                </button>
                <button onClick={() => moveWidget(idx, 1)} disabled={idx === draftWidgets.length - 1} className="p-1 rounded hover:bg-elevated disabled:opacity-30">
                  <ChevronDown className="h-3.5 w-3.5" />
                </button>
                <button
                  onClick={() =>
                    setDraftWidgets((prev) =>
                      prev.map((x, i) => (i === idx ? { ...x, visible: !x.visible } : x))
                    )
                  }
                  className={cn("p-1 rounded hover:bg-elevated", w.visible ? "text-accent" : "text-muted")}
                >
                  {w.visible ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
                </button>
              </div>
            </div>
          ))}
        </div>
        <div className="flex items-center justify-between mt-4 pt-3 border-t border-border">
          <Button variant="ghost" size="sm" onClick={() => resetLayoutMut.mutate()}>
            <RotateCcw className="h-3.5 w-3.5" /> Reset Default
          </Button>
          <Button size="sm" onClick={() => saveLayoutMut.mutate(draftWidgets)} disabled={saveLayoutMut.isPending}>
            <Save className="h-3.5 w-3.5" /> Save Layout
          </Button>
        </div>
      </Modal>
    </div>
  );
}

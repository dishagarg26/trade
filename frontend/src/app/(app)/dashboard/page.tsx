"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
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
  SlidersHorizontal,
  RotateCcw,
  Save,
  Plus,
  GripVertical,
  Eye,
  EyeOff,
  ChevronUp,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Target,
  CheckCircle2,
  Circle,
  ArrowRight,
  Flag,
  ClipboardCheck,
  Filter,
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
  formatDate,
  formatPercent,
  pnlClass,
  sessionLabel,
} from "@/lib/utils";

interface WidgetCfg {
  id: string;
  title: string;
  visible: boolean;
  order: number;
  size: string;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function todayIso(): string {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

const TOOLTIP_STYLE = {
  backgroundColor: "#0D1420",
  border: "1px solid #293548",
  borderRadius: "8px",
  fontSize: "12px",
  color: "#F1F5F9",
};

export default function DashboardPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { user, filters, setFilter, resetFilters, toast } = useAppStore();
  const currency = user?.preferences?.base_currency || "USD";

  const [chartMode, setChartMode] = useState<"equity" | "drawdown">("equity");
  const [customizeOpen, setCustomizeOpen] = useState(false);
  const [showFilters, setShowFilters] = useState(false);
  const [draftWidgets, setDraftWidgets] = useState<WidgetCfg[]>([]);

  const now = new Date();
  const [calYear, setCalYear] = useState(now.getFullYear());
  const [calMonth, setCalMonth] = useState(now.getMonth() + 1);
  const todayStr = todayIso();

  const { data: accounts = [] } = useQuery({ queryKey: ["accounts"], queryFn: () => apiFetch("/api/v1/accounts") });
  const { data: strategies = [] } = useQuery({ queryKey: ["strategies"], queryFn: () => apiFetch("/api/v1/strategies") });
  const { data: tags = [] } = useQuery({ queryKey: ["tags"], queryFn: () => apiFetch("/api/v1/tags") });

  const strategyMap = useMemo(() => {
    const map = new Map<string, any>();
    for (const s of strategies) map.set(s.id, s);
    return map;
  }, [strategies]);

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

  const targetQs = buildQuery({ account_id: filters.account_id || "" });
  const { data: targetWidget } = useQuery({
    queryKey: ["trade-targets-widget", targetQs],
    queryFn: () => apiFetch(`/api/v1/targets/widget/summary${targetQs}`),
  });

  const calQs = buildQuery({ year: calYear, month: calMonth, account_id: filters.account_id || "" });
  const { data: calData } = useQuery({
    queryKey: ["calendar", calYear, calMonth, filters.account_id || ""],
    queryFn: () => apiFetch(`/api/v1/calendar${calQs}`),
  });

  const { data: routineData } = useQuery({
    queryKey: ["daily-routine", todayStr, filters.account_id || ""],
    queryFn: () => apiFetch(`/api/v1/routines/daily/${todayStr}${targetQs}`),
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
        body: JSON.stringify({ name: "Default Layout", widgets }),
      }),
    onSuccess: () => {
      toast({ title: "Dashboard layout saved" });
      setCustomizeOpen(false);
      qc.invalidateQueries({ queryKey: ["dashboard-layout"] });
    },
  });

  const resetLayoutMut = useMutation({
    mutationFn: () => apiFetch("/api/v1/dashboard/layout/reset", { method: "POST" }),
    onSuccess: () => {
      toast({ title: "Layout reset to default" });
      setCustomizeOpen(false);
      qc.invalidateQueries({ queryKey: ["dashboard-layout"] });
    },
  });

  const openCustomize = () => {
    const existing: WidgetCfg[] = layoutData?.widgets || [];
    setDraftWidgets([...existing].sort((a, b) => a.order - b.order));
    setCustomizeOpen(true);
  };

  const moveWidget = (idx: number, dir: -1 | 1) => {
    setDraftWidgets((prev) => {
      const next = [...prev];
      const swapIdx = idx + dir;
      if (swapIdx < 0 || swapIdx >= next.length) return prev;
      [next[idx], next[swapIdx]] = [next[swapIdx], next[idx]];
      return next.map((w, i) => ({ ...w, order: i }));
    });
  };

  const widgetVisibility = useMemo(() => {
    const m = new Map<string, boolean>();
    for (const w of layoutData?.widgets || []) m.set(w.id, Boolean(w.visible));
    return m;
  }, [layoutData]);

  const isWidgetVisible = (id: string) => (widgetVisibility.has(id) ? widgetVisibility.get(id)! : true);

  const m = dash?.metrics;
  const activeTarget = targetWidget?.targets?.[0];
  const routine = routineData?.routine;
  const calDays = calData?.days || [];
  const calSummary = calData?.summary;
  const firstWeekday = (new Date(calYear, calMonth - 1, 1).getDay() + 6) % 7;

  const shiftMonth = (delta: number) => {
    const d = new Date(calYear, calMonth - 1 + delta, 1);
    setCalYear(d.getFullYear());
    setCalMonth(d.getMonth() + 1);
  };

  const extraWidgets = useMemo(() => {
    const primaryIds = new Set(["kpi_grid", "equity_curve", "trade_targets", "calendar_mini", "recent_trades"]);
    const ws: WidgetCfg[] = layoutData?.widgets || [];
    return ws
      .filter((w) => !primaryIds.has(w.id) && w.visible)
      .sort((a, b) => a.order - b.order);
  }, [layoutData]);

  const renderExtraWidget = (w: WidgetCfg) => {
    if (!m) return null;
    switch (w.id) {
      case "cumulative_pnl":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-4">
            <CardHeader><CardTitle>Cumulative P&amp;L</CardTitle></CardHeader>
            <CardContent className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={m.equity_curve}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#293548" strokeOpacity={0.5} />
                  <XAxis dataKey="date" tick={{ fontSize: 10, fill: "#94A3B8" }} tickFormatter={(v) => v.slice(5)} />
                  <YAxis tick={{ fontSize: 10, fill: "#94A3B8" }} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v: any) => formatCurrency(Number(v), currency, true)} />
                  <Line type="monotone" dataKey="cumulative_pnl" stroke="#00D9C0" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        );
      case "daily_pnl":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-4">
            <CardHeader><CardTitle>Daily Net P&amp;L</CardTitle></CardHeader>
            <CardContent className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={m.daily_pnl}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#293548" strokeOpacity={0.5} />
                  <XAxis dataKey="date" tick={{ fontSize: 10, fill: "#94A3B8" }} tickFormatter={(v) => v.slice(5)} />
                  <YAxis tick={{ fontSize: 10, fill: "#94A3B8" }} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v: any) => formatCurrency(Number(v), currency, true)} />
                  <Bar dataKey="net_pnl" radius={[3, 3, 0, 0]}>
                    {(m.daily_pnl || []).map((entry: any, i: number) => (
                      <Cell key={i} fill={entry.net_pnl >= 0 ? "#22C55E" : "#EF4444"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        );
      case "win_loss_dist": {
        const pieData = [
          { name: "Wins", value: m.winning_trades, color: "#22C55E" },
          { name: "Losses", value: m.losing_trades, color: "#EF4444" },
          { name: "Breakeven", value: m.breakeven_trades, color: "#94A3B8" },
        ].filter((d) => d.value > 0);
        return (
          <Card key={w.id} className="col-span-full lg:col-span-4">
            <CardHeader><CardTitle>Win / Loss Distribution</CardTitle></CardHeader>
            <CardContent className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={pieData} dataKey="value" innerRadius={48} outerRadius={74} paddingAngle={2}>
                    {pieData.map((d) => <Cell key={d.name} fill={d.color} />)}
                  </Pie>
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                </PieChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        );
      }
      case "radar_chart":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-4">
            <CardHeader><CardTitle>Performance Radar</CardTitle></CardHeader>
            <CardContent className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <RadarChart data={dash?.radar || []}>
                  <PolarGrid stroke="#293548" />
                  <PolarAngleAxis dataKey="metric" tick={{ fontSize: 10, fill: "#94A3B8" }} />
                  <PolarRadiusAxis domain={[0, 100]} tick={false} axisLine={false} />
                  <Radar dataKey="score" stroke="#00D9C0" fill="#00D9C0" fillOpacity={0.22} />
                </RadarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        );
      case "monthly_perf":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-4">
            <CardHeader><CardTitle>Monthly Performance</CardTitle></CardHeader>
            <CardContent className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={m.monthly_performance || []}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#293548" strokeOpacity={0.5} />
                  <XAxis dataKey="month" tick={{ fontSize: 10, fill: "#94A3B8" }} />
                  <YAxis tick={{ fontSize: 10, fill: "#94A3B8" }} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v: any) => formatCurrency(Number(v), currency, true)} />
                  <Bar dataKey="net_pnl" radius={[3, 3, 0, 0]}>
                    {(m.monthly_performance || []).map((entry: any, i: number) => (
                      <Cell key={i} fill={entry.net_pnl >= 0 ? "#22C55E" : "#EF4444"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        );
      case "strategy_perf":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-4">
            <CardHeader><CardTitle>Strategy Performance</CardTitle></CardHeader>
            <CardContent className="space-y-2 text-xs">
              {(dash?.strategy_performance || []).slice(0, 5).map((s: any) => (
                <div key={s.strategy_id} className="flex items-center justify-between border-b border-border pb-1.5 last:border-0">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="h-2 w-2 rounded-full shrink-0" style={{ background: s.color }} />
                    <span className="truncate font-medium">{s.name}</span>
                  </div>
                  <div className="font-mono shrink-0 flex items-center gap-3">
                    <span className="text-muted text-[11px]">{s.trades}t · {s.win_rate}%</span>
                    <span className={cn("font-semibold", pnlClass(s.net_pnl))}>{formatCurrency(s.net_pnl, currency, true)}</span>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        );
      case "session_perf":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-4">
            <CardHeader><CardTitle>Session Performance</CardTitle></CardHeader>
            <CardContent className="space-y-2 text-xs">
              {(dash?.session_performance || []).slice(0, 5).map((s: any) => (
                <div key={s.session} className="flex items-center justify-between border-b border-border pb-1.5 last:border-0">
                  <span className="font-medium">{sessionLabel(s.session)}</span>
                  <div className="font-mono flex items-center gap-3">
                    <span className="text-muted text-[11px]">{s.trades}t · {s.win_rate}%</span>
                    <span className={cn("font-semibold", pnlClass(s.net_pnl))}>{formatCurrency(s.net_pnl, currency, true)}</span>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        );
      case "open_positions":
        return (
          <Card key={w.id} className="col-span-full lg:col-span-4">
            <CardHeader><CardTitle>Open Positions ({dash?.open_positions?.length || 0})</CardTitle></CardHeader>
            <CardContent className="space-y-2">
              {(dash?.open_positions || []).length === 0 ? (
                <p className="text-xs text-muted py-4 text-center">No open positions.</p>
              ) : (
                dash.open_positions.map((t: any) => (
                  <Link
                    key={t.id}
                    href={`/trades/${t.id}`}
                    className="flex items-center justify-between rounded-lg border border-border px-3 py-2 hover:border-[#00D9C0]/60 text-xs"
                  >
                    <div>
                      <div className="font-semibold">{t.symbol} <span className="text-[10px] text-muted uppercase">({t.direction})</span></div>
                      <div className="text-[10px] text-muted font-mono">Entry {t.entry_price} · Qty {t.quantity}</div>
                    </div>
                    <Badge variant="accent">Open</Badge>
                  </Link>
                ))
              )}
            </CardContent>
          </Card>
        );
      default:
        return null;
    }
  };

  return (
    <div className="space-y-4">
      {/* Compact Header Toolbar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-bold tracking-tight text-foreground">Dashboard</h2>
          <p className="text-xs text-muted">
            Live account performance, target pace, calendar &amp; daily routine.
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <Button variant="outline" size="sm" onClick={() => setShowFilters((v) => !v)}>
            <Filter className="h-3.5 w-3.5" /> Filters
          </Button>
          <Button variant="outline" size="sm" onClick={openCustomize}>
            <SlidersHorizontal className="h-3.5 w-3.5" /> Customize
          </Button>
        </div>
      </div>

      {/* Collapsible Filter Bar */}
      {showFilters && (
        <Card className="p-3">
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2 text-xs">
            <Select value={filters.account_id} onChange={(e) => setFilter("account_id", e.target.value)} className="h-8 text-xs">
              <option value="">All Accounts</option>
              {accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name} ({a.currency})</option>)}
            </Select>
            <Select value={filters.asset_class} onChange={(e) => setFilter("asset_class", e.target.value)} className="h-8 text-xs">
              <option value="">All Asset Classes</option>
              <option value="stocks">Stocks</option>
              <option value="forex">Forex</option>
              <option value="futures">Futures</option>
              <option value="options">Options</option>
              <option value="crypto">Crypto</option>
              <option value="cfd">CFD</option>
            </Select>
            <Select value={filters.strategy_id} onChange={(e) => setFilter("strategy_id", e.target.value)} className="h-8 text-xs">
              <option value="">All Strategies</option>
              {strategies.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </Select>
            <Select value={filters.direction} onChange={(e) => setFilter("direction", e.target.value)} className="h-8 text-xs">
              <option value="">All Directions</option>
              <option value="long">Long</option>
              <option value="short">Short</option>
            </Select>
            <Select value={filters.tag_id} onChange={(e) => setFilter("tag_id", e.target.value)} className="h-8 text-xs">
              <option value="">All Tags</option>
              {tags.map((t: any) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </Select>
            <Button variant="ghost" size="sm" onClick={resetFilters} className="h-8">
              <RotateCcw className="h-3.5 w-3.5" /> Reset
            </Button>
          </div>
        </Card>
      )}

      {isLoading ? (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-24 lg:col-span-2" />)}
          <Skeleton className="h-72 lg:col-span-8" />
          <Skeleton className="h-72 lg:col-span-4" />
        </div>
      ) : !m || m.total_trades === 0 ? (
        <Card>
          <EmptyState
            icon={<Plus className="h-5 w-5" />}
            title="No trades match your current view"
            description="Log your first trade manually, import a CSV broker statement, or sync your MT5 account to unlock live performance analytics."
            action={
              <div className="flex items-center gap-2 justify-center flex-wrap">
                <Link href="/trades" className="inline-flex h-9 items-center rounded-lg bg-[#00D9C0] px-4 text-xs font-semibold text-[#06211E]">
                  Log a Trade
                </Link>
                <Link href="/import" className="inline-flex h-9 items-center rounded-lg border border-border px-4 text-xs font-medium hover:bg-elevated">
                  Import CSV
                </Link>
                <Button variant="secondary" onClick={() => loadDemoMut.mutate()}>Load Synthetic Demo</Button>
              </div>
            }
          />
        </Card>
      ) : (
        <div className="space-y-4">
          {/* ROW 1: Five Core KPI Cards */}
          {isWidgetVisible("kpi_grid") && (
            <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-5 gap-3">
              {[
                {
                  label: "Net P&L",
                  value: formatCurrency(m.net_pnl, currency, true),
                  sub: `Gross ${formatCurrency(m.gross_pnl, currency, true)}`,
                  cls: pnlClass(m.net_pnl),
                },
                {
                  label: "Win Rate",
                  value: formatPercent(m.win_rate),
                  sub: `${m.winning_trades}W · ${m.losing_trades}L · ${m.breakeven_trades}BE`,
                  cls: "text-foreground",
                },
                {
                  label: "Profit Factor",
                  value: m.profit_factor !== null ? String(m.profit_factor) : "∞",
                  sub: `Avg Win ${formatCurrency(m.avg_win, currency)}`,
                  cls: m.profit_factor === null || m.profit_factor >= 1 ? "text-[#22C55E]" : "text-[#EF4444]",
                },
                {
                  label: "Expectancy",
                  value: formatCurrency(m.expectancy, currency, true),
                  sub: `Avg R: ${m.avg_r_multiple !== null ? `${m.avg_r_multiple}R` : "—"}`,
                  cls: pnlClass(m.expectancy),
                },
                {
                  label: "Maximum Drawdown",
                  value: formatCurrency(-m.max_drawdown, currency),
                  sub: `${formatPercent(m.max_drawdown_pct)} · Bal ${formatCurrency(m.current_balance, currency)}`,
                  cls: m.max_drawdown > 0 ? "text-[#EF4444]" : "text-muted",
                },
              ].map((kpi) => (
                <Card key={kpi.label} className="p-4">
                  <div className="text-[11px] font-medium text-muted">{kpi.label}</div>
                  <div className={cn("text-xl font-bold font-mono tabular-nums mt-1.5 tracking-tight", kpi.cls)}>
                    {kpi.value}
                  </div>
                  <div className="text-[11px] text-muted font-mono mt-1 truncate">{kpi.sub}</div>
                </Card>
              ))}
            </div>
          )}

          {/* ROW 2: Equity Curve (~65%) + Annual Trade Target Planner (~35%) */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            {isWidgetVisible("equity_curve") && (
              <Card className={isWidgetVisible("trade_targets") ? "lg:col-span-8" : "lg:col-span-12"}>
                <CardHeader className="flex-wrap gap-2">
                  <div>
                    <CardTitle>{chartMode === "equity" ? "Account Equity Curve" : "Account Drawdown"}</CardTitle>
                    <p className="text-[11px] text-muted">
                      Balance: <span className="font-mono text-foreground font-semibold">{formatCurrency(m.current_balance, currency)}</span>
                    </p>
                  </div>
                  <div className="inline-flex rounded-lg border border-border bg-canvas p-0.5 text-[11px]">
                    <button
                      onClick={() => setChartMode("equity")}
                      className={cn(
                        "px-2.5 py-1 rounded-md font-medium transition-colors",
                        chartMode === "equity" ? "bg-[#00D9C0] text-[#06211E]" : "text-muted hover:text-foreground"
                      )}
                    >
                      Equity
                    </button>
                    <button
                      onClick={() => setChartMode("drawdown")}
                      className={cn(
                        "px-2.5 py-1 rounded-md font-medium transition-colors",
                        chartMode === "drawdown" ? "bg-[#EF4444] text-white" : "text-muted hover:text-foreground"
                      )}
                    >
                      Drawdown
                    </button>
                  </div>
                </CardHeader>
                <CardContent className="h-[280px] pt-3">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={chartMode === "equity" ? m.equity_curve : m.drawdown_curve}>
                      <defs>
                        <linearGradient id="eqFill" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor={chartMode === "equity" ? "#00D9C0" : "#EF4444"} stopOpacity={0.28} />
                          <stop offset="95%" stopColor={chartMode === "equity" ? "#00D9C0" : "#EF4444"} stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" stroke="#293548" strokeOpacity={0.5} />
                      <XAxis dataKey="date" tick={{ fontSize: 10, fill: "#94A3B8" }} tickFormatter={(v) => String(v).slice(5)} />
                      <YAxis tick={{ fontSize: 10, fill: "#94A3B8" }} width={64} />
                      <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v: any) => formatCurrency(Number(v), currency)} />
                      <Area
                        type="monotone"
                        dataKey={chartMode === "equity" ? "equity" : "drawdown"}
                        stroke={chartMode === "equity" ? "#00D9C0" : "#EF4444"}
                        strokeWidth={2}
                        fill="url(#eqFill)"
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>
            )}

            {isWidgetVisible("trade_targets") && (
              <Card className="lg:col-span-4 flex flex-col">
                <CardHeader>
                  <CardTitle className="flex items-center gap-1.5">
                    <Target className="h-4 w-4 text-[#00D9C0]" />
                    Trade Target Planner
                  </CardTitle>
                  <Link href="/goals#targets" className="text-[11px] font-medium text-[#00A896] dark:text-[#00D9C0] hover:underline inline-flex items-center gap-0.5">
                    Manage Target <ArrowRight className="h-3 w-3" />
                  </Link>
                </CardHeader>
                <CardContent className="flex-1 flex flex-col justify-between gap-3">
                  {!activeTarget ? (
                    <div className="flex-1 flex flex-col items-center justify-center text-center py-8 gap-2">
                      <p className="text-xs text-muted">No active trade-count target configured.</p>
                      <Link href="/goals#targets" className="inline-flex h-8 items-center rounded-lg bg-[#00D9C0] px-3 text-xs font-semibold text-[#06211E]">
                        Create Target
                      </Link>
                    </div>
                  ) : (
                    <>
                      <div className="space-y-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-sm font-semibold truncate">{activeTarget.title}</span>
                          <Badge variant="outline" className="capitalize text-[10px]">{activeTarget.data_scope}</Badge>
                        </div>
                        <div className="flex items-baseline justify-between font-mono">
                          <span className="text-2xl font-bold text-foreground">
                            {activeTarget.completed_trades.toLocaleString()}
                            <span className="text-sm text-muted font-normal"> / {activeTarget.target_count.toLocaleString()}</span>
                          </span>
                          <span className="text-sm font-bold text-[#00A896] dark:text-[#00D9C0]">
                            {activeTarget.raw_progress_pct ?? activeTarget.progress_pct}%
                          </span>
                        </div>
                        <div className="h-2.5 rounded-full bg-elevated overflow-hidden border border-border">
                          <div
                            className="h-full bg-[#00D9C0] transition-all"
                            style={{ width: `${activeTarget.progress_pct}%` }}
                          />
                        </div>
                        <div className="flex items-center gap-1.5 flex-wrap">
                          {(activeTarget.milestones || []).map((ms: any) => (
                            <span
                              key={ms.percent}
                              className={cn(
                                "inline-flex items-center gap-0.5 text-[10px] font-mono px-1.5 py-0.5 rounded border",
                                ms.reached ? "border-[#22C55E]/40 bg-[#22C55E]/15 text-[#22C55E]" : "border-border text-muted"
                              )}
                            >
                              {ms.reached ? <CheckCircle2 className="h-2.5 w-2.5" /> : <Flag className="h-2.5 w-2.5" />}
                              {ms.percent}%
                            </span>
                          ))}
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-2 text-xs pt-2 border-t border-border">
                        <div className="rounded-lg bg-canvas border border-border p-2">
                          <div className="text-[10px] text-muted">Remaining</div>
                          <div className="font-mono font-bold mt-0.5">{activeTarget.remaining_trades.toLocaleString()}</div>
                        </div>
                        <div className="rounded-lg bg-canvas border border-border p-2">
                          <div className="text-[10px] text-muted">Today&apos;s Trades</div>
                          <div className="font-mono font-bold mt-0.5">{activeTarget.today_trades}</div>
                        </div>
                        <div className="rounded-lg bg-canvas border border-border p-2">
                          <div className="text-[10px] text-muted">Required Pace</div>
                          <div className="font-mono font-bold mt-0.5">{activeTarget.required_pace_per_day}/day</div>
                        </div>
                        <div className="rounded-lg bg-canvas border border-border p-2">
                          <div className="text-[10px] text-muted">Est. Completion</div>
                          <div className="font-mono font-bold mt-0.5">{activeTarget.estimated_completion_date || "—"}</div>
                        </div>
                      </div>

                      <p className="text-[10px] text-muted">
                        Tracking tool only — never a mandatory trading quota.
                      </p>
                    </>
                  )}
                </CardContent>
              </Card>
            )}
          </div>

          {/* ROW 3: Monthly Calendar (~60%) + Today's Routine (~40%) */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            {isWidgetVisible("calendar_mini") && (
              <Card className="lg:col-span-7">
                <CardHeader className="flex-wrap gap-2">
                  <div className="flex items-center gap-3">
                    <CardTitle>Monthly Calendar</CardTitle>
                    {calSummary && (
                      <span className={cn("text-xs font-mono font-bold", pnlClass(calSummary.net_pnl))}>
                        {formatCurrency(calSummary.net_pnl, currency, true)}
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Button variant="outline" size="icon" className="h-7 w-7" onClick={() => shiftMonth(-1)}>
                      <ChevronLeft className="h-3.5 w-3.5" />
                    </Button>
                    <span className="text-xs font-semibold min-w-[78px] text-center">{MONTHS[calMonth - 1]} {calYear}</span>
                    <Button variant="outline" size="icon" className="h-7 w-7" onClick={() => shiftMonth(1)}>
                      <ChevronRight className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </CardHeader>
                <CardContent className="p-3">
                  <div className="grid grid-cols-7 gap-1 mb-1">
                    {WEEKDAYS.map((wd) => (
                      <div key={wd} className="text-center text-[10px] font-semibold text-muted py-0.5">{wd}</div>
                    ))}
                  </div>
                  <div className="grid grid-cols-7 gap-1">
                    {Array.from({ length: firstWeekday }).map((_, i) => (
                      <div key={`pad-${i}`} className="min-h-[54px] rounded-md bg-canvas/50" />
                    ))}
                    {calDays.map((d: any) => {
                      const dayNum = Number(d.date.slice(-2));
                      const hasTrades = d.trades > 0;
                      return (
                        <Link
                          key={d.date}
                          href={`/routines?date=${d.date}`}
                          className={cn(
                            "min-h-[54px] rounded-md border p-1.5 flex flex-col justify-between transition-colors hover:border-[#00D9C0]",
                            hasTrades
                              ? d.net_pnl > 0.01
                                ? "bg-[#22C55E]/12 border-[#22C55E]/30"
                                : d.net_pnl < -0.01
                                ? "bg-[#EF4444]/12 border-[#EF4444]/30"
                                : "bg-elevated border-border"
                              : "bg-canvas border-border"
                          )}
                        >
                          <span className="text-[10px] font-mono text-muted">{dayNum}</span>
                          {hasTrades && (
                            <div className="leading-none">
                              <div className={cn("text-[10px] font-mono font-bold truncate", pnlClass(d.net_pnl))}>
                                {d.net_pnl >= 0 ? "+" : ""}{d.net_pnl.toFixed(0)}
                              </div>
                              <div className="text-[9px] text-muted mt-0.5">{d.trades}t</div>
                            </div>
                          )}
                        </Link>
                      );
                    })}
                  </div>
                </CardContent>
              </Card>
            )}

            <Card className="lg:col-span-5 flex flex-col">
              <CardHeader>
                <CardTitle className="flex items-center gap-1.5">
                  <ClipboardCheck className="h-4 w-4 text-[#00D9C0]" />
                  Today&apos;s Routine
                </CardTitle>
                <Link href={`/routines?date=${todayStr}`} className="text-[11px] font-medium text-[#00A896] dark:text-[#00D9C0] hover:underline inline-flex items-center gap-0.5">
                  Open <ArrowRight className="h-3 w-3" />
                </Link>
              </CardHeader>
              <CardContent className="flex-1 space-y-3 text-xs">
                {/* Completion Status Rows */}
                <div className="space-y-1.5">
                  {[
                    { label: "Start My Day", done: Boolean(routine?.start_my_day?.completed_at), href: `/routines?date=${todayStr}&tab=start` },
                    { label: "Daily Report Card", done: Boolean(routine?.report_card?.completed_at), href: `/routines?date=${todayStr}&tab=report` },
                    { label: "End-of-Day Review", done: Boolean(routine?.eod_review?.completed_at), href: `/routines?date=${todayStr}&tab=eod` },
                  ].map((item) => (
                    <Link
                      key={item.label}
                      href={item.href}
                      className="flex items-center justify-between rounded-lg border border-border bg-canvas px-3 py-2 hover:border-[#00D9C0]/60 transition-colors"
                    >
                      <span className="flex items-center gap-2 font-medium">
                        {item.done ? (
                          <CheckCircle2 className="h-4 w-4 text-[#22C55E]" />
                        ) : (
                          <Circle className="h-4 w-4 text-muted" />
                        )}
                        {item.label}
                      </span>
                      <Badge variant={item.done ? "profit" : "outline"}>{item.done ? "Done" : "Pending"}</Badge>
                    </Link>
                  ))}
                </div>

                {/* Risk Limits */}
                <div className="grid grid-cols-2 gap-2 pt-2 border-t border-border">
                  <div className="rounded-lg border border-border bg-canvas p-2">
                    <div className="text-[10px] text-muted">Max Daily Loss</div>
                    <div className="font-mono font-semibold mt-0.5">
                      {routine?.start_my_day?.max_daily_loss !== null && routine?.start_my_day?.max_daily_loss !== undefined
                        ? formatCurrency(routine.start_my_day.max_daily_loss, currency)
                        : "Not set"}
                    </div>
                  </div>
                  <div className="rounded-lg border border-border bg-canvas p-2">
                    <div className="text-[10px] text-muted">Max Trades Limit</div>
                    <div className="font-mono font-semibold mt-0.5">
                      {routine?.start_my_day?.max_trades_limit ?? "Not set"}
                    </div>
                  </div>
                </div>

                {/* Trading Plan Preview */}
                <div className="rounded-lg border border-border bg-canvas p-2.5">
                  <div className="text-[10px] font-semibold text-muted uppercase mb-1">Trading Plan</div>
                  <p className="text-xs text-foreground line-clamp-2">
                    {routine?.start_my_day?.trading_plan || "No session plan written yet. Click Open to prepare before trading."}
                  </p>
                </div>

                {/* Checklist Count */}
                {routine?.start_my_day?.pre_market_checklist_json?.length > 0 && (
                  <div className="text-[11px] text-muted flex items-center justify-between">
                    <span>Morning Checklist</span>
                    <span className="font-mono font-semibold text-foreground">
                      {routine.start_my_day.pre_market_checklist_json.filter((c: any) => c.done).length} /{" "}
                      {routine.start_my_day.pre_market_checklist_json.length} checked
                    </span>
                  </div>
                )}
              </CardContent>
            </Card>
          </div>

          {/* ROW 4: Full-width Compact Recent Trades Table */}
          {isWidgetVisible("recent_trades") && (
            <Card>
              <CardHeader>
                <CardTitle>Recent Trades</CardTitle>
                <Link href="/trades" className="text-[11px] font-medium text-[#00A896] dark:text-[#00D9C0] hover:underline inline-flex items-center gap-0.5">
                  View All <ArrowRight className="h-3 w-3" />
                </Link>
              </CardHeader>
              <CardContent className="p-0 overflow-x-auto">
                <table className="w-full text-xs text-left border-collapse">
                  <thead>
                    <tr className="border-b border-border text-[11px] text-muted">
                      <th className="py-2.5 pl-4 pr-3 font-medium">Symbol</th>
                      <th className="py-2.5 px-3 font-medium">Direction</th>
                      <th className="py-2.5 px-3 font-medium">Date</th>
                      <th className="py-2.5 px-3 font-medium text-right">Entry</th>
                      <th className="py-2.5 px-3 font-medium text-right">Exit</th>
                      <th className="py-2.5 px-3 font-medium text-right">Size</th>
                      <th className="py-2.5 px-3 font-medium text-right">Net P&amp;L</th>
                      <th className="py-2.5 px-3 font-medium">Strategy</th>
                      <th className="py-2.5 pl-3 pr-4 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(dash?.recent_trades || []).map((t: any) => {
                      const strat = t.strategy_id ? strategyMap.get(t.strategy_id) : null;
                      return (
                        <tr
                          key={t.id}
                          onClick={() => router.push(`/trades/${t.id}`)}
                          className="border-b border-border last:border-0 hover:bg-elevated cursor-pointer transition-colors"
                        >
                          <td className="py-2.5 pl-4 pr-3 font-semibold font-mono text-foreground">{t.symbol}</td>
                          <td className="py-2.5 px-3">
                            <Badge variant={t.direction === "long" ? "profit" : "loss"}>
                              {t.direction.toUpperCase()}
                            </Badge>
                          </td>
                          <td className="py-2.5 px-3 text-muted font-mono whitespace-nowrap">
                            {formatDate(t.exit_time || t.entry_time)}
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono tabular-nums">{t.entry_price}</td>
                          <td className="py-2.5 px-3 text-right font-mono tabular-nums">{t.exit_price ?? "—"}</td>
                          <td className="py-2.5 px-3 text-right font-mono tabular-nums">{t.quantity}</td>
                          <td className={cn("py-2.5 px-3 text-right font-mono font-semibold tabular-nums whitespace-nowrap", pnlClass(t.net_pnl))}>
                            {formatCurrency(t.net_pnl, currency, true)}
                          </td>
                          <td className="py-2.5 px-3 text-muted truncate max-w-[140px]">{strat?.name || "—"}</td>
                          <td className="py-2.5 pl-3 pr-4 capitalize text-muted">{t.status}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          )}

          {/* Optional Extra Customizable Widgets */}
          {extraWidgets.length > 0 && (
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
              {extraWidgets.map((w) => renderExtraWidget(w))}
            </div>
          )}
        </div>
      )}

      {/* Customize Widgets Modal */}
      <Modal open={customizeOpen} onClose={() => setCustomizeOpen(false)} title="Customize Dashboard Layout">
        <p className="text-xs text-muted mb-3">Show, hide, or reorder widgets. Saved layouts persist per user.</p>
        <div className="space-y-1.5 max-h-[55vh] overflow-y-auto pr-1">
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
                  className={cn("p-1 rounded hover:bg-elevated", w.visible ? "text-[#00D9C0]" : "text-muted")}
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

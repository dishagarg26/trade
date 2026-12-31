"use client";

import React, { useEffect, useMemo, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";
import {
  Target,
  Plus,
  Pause,
  Play,
  Archive,
  RotateCcw,
  Trash2,
  Edit3,
  Calendar,
  ChevronLeft,
  ChevronRight,
  Flag,
  ShieldCheck,
  X,
  CheckCircle2,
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
  Input,
  Label,
  Modal,
  Select,
  Textarea,
} from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

const PRESETS = [100, 200, 300, 400, 500, 1000, 2000, 5000];
const WEEKDAYS = [
  { idx: 0, label: "Mon" },
  { idx: 1, label: "Tue" },
  { idx: 2, label: "Wed" },
  { idx: 3, label: "Thu" },
  { idx: 4, label: "Fri" },
  { idx: 5, label: "Sat" },
  { idx: 6, label: "Sun" },
];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

function toIso(d: Date): string {
  const off = d.getTimezoneOffset();
  return new Date(d.getTime() - off * 60000).toISOString().slice(0, 10);
}

function periodBounds(periodType: string): { start: string; end: string } {
  const now = new Date();
  const y = now.getFullYear();
  const m = now.getMonth();
  if (periodType === "monthly") {
    return { start: toIso(new Date(y, m, 1)), end: toIso(new Date(y, m + 1, 0)) };
  }
  if (periodType === "quarterly") {
    const qStart = Math.floor(m / 3) * 3;
    return { start: toIso(new Date(y, qStart, 1)), end: toIso(new Date(y, qStart + 3, 0)) };
  }
  if (periodType === "yearly") {
    return { start: toIso(new Date(y, 0, 1)), end: toIso(new Date(y, 11, 31)) };
  }
  return { start: toIso(now), end: toIso(new Date(y, m + 1, 0)) };
}

function statusVariant(st: string): "profit" | "cyan" | "loss" | "warn" | "outline" | "accent" {
  if (st === "completed") return "profit";
  if (st === "exceeded") return "cyan";
  if (st === "expired") return "loss";
  if (st === "paused") return "warn";
  if (st === "active") return "accent";
  return "outline";
}

function scopeBadge(scope: string) {
  if (scope === "live") return { label: "Real / Live", cls: "text-[#16A34A] dark:text-[#22C55E] border-[#22C55E]/40" };
  if (scope === "demo") return { label: "Demo / Paper", cls: "text-[#008F80] dark:text-[#00D9C0] border-[#00D9C0]/40" };
  return { label: "Backtesting", cls: "text-[#D97706] dark:text-[#F59E0B] border-[#F59E0B]/40" };
}

export function TradeTargetPlanner() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);

  // Filters
  const [filterScope, setFilterScope] = useState("");
  const [filterStatus, setFilterStatus] = useState("");
  const [filterAccount, setFilterAccount] = useState("");
  const [filterStrategy, setFilterStrategy] = useState("");
  const [filterSymbol, setFilterSymbol] = useState("");
  const [filterFrom, setFilterFrom] = useState("");
  const [filterTo, setFilterTo] = useState("");

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [calYear, setCalYear] = useState(() => new Date().getFullYear());
  const [calMonth, setCalMonth] = useState(() => new Date().getMonth() + 1);
  const [editingDay, setEditingDay] = useState<{ date: string; value: string } | null>(null);

  // Create / Edit modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editingTarget, setEditingTarget] = useState<any>(null);
  const [holidayInput, setHolidayInput] = useState("");
  const [form, setForm] = useState(() => {
    const b = periodBounds("monthly");
    return {
      title: "Monthly Execution Target",
      target_count: 100,
      period_type: "monthly",
      start_date: b.start,
      end_date: b.end,
      data_scope: "live",
      account_id: "",
      strategy_id: "",
      symbol: "",
      trading_days_json: [0, 1, 2, 3, 4],
      holidays_json: [] as string[],
      notes: "",
    };
  });

  const { data: accounts = [] } = useQuery({ queryKey: ["accounts"], queryFn: () => apiFetch("/api/v1/accounts") });
  const { data: strategies = [] } = useQuery({ queryKey: ["strategies"], queryFn: () => apiFetch("/api/v1/strategies") });

  const listQs = buildQuery({
    data_scope: filterScope,
    status: filterStatus,
    account_id: filterAccount,
    strategy_id: filterStrategy,
    symbol: filterSymbol,
    date_from: filterFrom,
    date_to: filterTo,
  });

  const { data: listData, isLoading } = useQuery({
    queryKey: ["trade-targets", listQs],
    queryFn: () => apiFetch(`/api/v1/targets${listQs}`),
  });

  const targets = listData?.targets || [];
  useEffect(() => {
    if (targets.length > 0 && (!selectedId || !targets.some((t: any) => t.id === selectedId))) {
      setSelectedId(targets[0].id);
    } else if (targets.length === 0) {
      setSelectedId(null);
    }
  }, [targets, selectedId]);

  const detailQs = buildQuery({
    account_id: filterAccount,
    strategy_id: filterStrategy,
    symbol: filterSymbol,
    date_from: filterFrom,
    date_to: filterTo,
  });
  const { data: detail } = useQuery({
    queryKey: ["trade-target-detail", selectedId, detailQs],
    queryFn: () => apiFetch(`/api/v1/targets/${selectedId}${detailQs}`),
    enabled: Boolean(selectedId),
  });

  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ["trade-targets"] });
    qc.invalidateQueries({ queryKey: ["trade-target-detail"] });
    qc.invalidateQueries({ queryKey: ["trade-targets-widget"] });
  };

  const saveMut = useMutation({
    mutationFn: () => {
      const payload = {
        title: form.title.trim(),
        target_count: Math.max(1, Number(form.target_count) || 1),
        period_type: form.period_type,
        start_date: form.start_date,
        end_date: form.end_date,
        data_scope: form.data_scope,
        account_id: form.account_id || null,
        strategy_id: form.strategy_id || null,
        symbol: form.symbol.trim().toUpperCase(),
        trading_days_json: form.trading_days_json,
        holidays_json: form.holidays_json,
        notes: form.notes.trim(),
      };
      if (editingTarget) {
        return apiFetch(`/api/v1/targets/${editingTarget.id}`, { method: "PATCH", body: JSON.stringify(payload) });
      }
      return apiFetch("/api/v1/targets", { method: "POST", body: JSON.stringify(payload) });
    },
    onSuccess: (res: any) => {
      toast({ title: editingTarget ? "Target updated" : "Trade target created" });
      setModalOpen(false);
      setEditingTarget(null);
      setSelectedId(res.id);
      invalidateAll();
    },
    onError: (e: any) => toast({ title: "Save failed", description: e?.message, variant: "error" }),
  });

  const actionMut = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "pause" | "resume" | "archive" | "reset" }) =>
      apiFetch(`/api/v1/targets/${id}/action`, { method: "POST", body: JSON.stringify({ action }) }),
    onSuccess: (_, vars) => {
      toast({
        title:
          vars.action === "reset"
            ? "Target counter reset (trades preserved)"
            : `Target ${vars.action}d`,
      });
      invalidateAll();
    },
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/targets/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      toast({ title: "Target deleted (historical trades untouched)" });
      setSelectedId(null);
      invalidateAll();
    },
  });

  const planDayMut = useMutation({
    mutationFn: ({ id, date, count }: { id: string; date: string; count: number }) =>
      apiFetch(`/api/v1/targets/${id}/plan`, { method: "PUT", body: JSON.stringify({ entries: { [date]: count } }) }),
    onSuccess: () => {
      setEditingDay(null);
      invalidateAll();
    },
  });

  const openCreate = () => {
    const b = periodBounds("monthly");
    setEditingTarget(null);
    setForm({
      title: "Monthly Execution Target",
      target_count: 100,
      period_type: "monthly",
      start_date: b.start,
      end_date: b.end,
      data_scope: "live",
      account_id: "",
      strategy_id: "",
      symbol: "",
      trading_days_json: [0, 1, 2, 3, 4],
      holidays_json: [],
      notes: "",
    });
    setModalOpen(true);
  };

  const openEdit = (t: any) => {
    setEditingTarget(t);
    setForm({
      title: t.title,
      target_count: t.target_count,
      period_type: t.period_type,
      start_date: t.start_date,
      end_date: t.end_date,
      data_scope: t.data_scope,
      account_id: t.account_id || "",
      strategy_id: t.strategy_id || "",
      symbol: t.symbol || "",
      trading_days_json: t.trading_days || [0, 1, 2, 3, 4],
      holidays_json: t.holidays || [],
      notes: t.notes || "",
    });
    setModalOpen(true);
  };

  // Future Calendar Planner grid for (calYear, calMonth)
  const calPrefix = `${calYear}-${String(calMonth).padStart(2, "0")}`;
  const calMap = useMemo(() => {
    const m = new Map<string, any>();
    for (const cd of detail?.calendar_days || []) m.set(cd.date, cd);
    return m;
  }, [detail]);

  const firstWeekday = (new Date(calYear, calMonth - 1, 1).getDay() + 6) % 7;
  const daysInMonth = new Date(calYear, calMonth, 0).getDate();
  const shiftMonth = (delta: number) => {
    const d = new Date(calYear, calMonth - 1 + delta, 1);
    setCalYear(d.getFullYear());
    setCalMonth(d.getMonth() + 1);
  };

  return (
    <div id="targets" className="space-y-4">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold tracking-tight flex items-center gap-2">
            <Target className="h-5 w-5 text-cyan-500 dark:text-cyan-400" />
            Trade Target &amp; Progress Planner
          </h2>
          <p className="text-xs text-muted">
            Track distinct trade counts across real, demo, and backtesting data with holiday-aware pace planning.
          </p>
        </div>
        <Button size="sm" className="whitespace-nowrap shrink-0" onClick={openCreate}>
          <Plus className="h-3.5 w-3.5" /> New Trade Target
        </Button>
      </div>

      {/* Non-overtrading reminder banner (#13) */}
      <div className="rounded-lg border border-[#00D9C0]/30 bg-[#00D9C0]/10 px-3.5 py-2 text-[11px] flex items-center gap-2 text-[#007367] dark:text-[#7CEEE0]">
        <ShieldCheck className="h-4 w-4 shrink-0" />
        <span>
          <strong>Tracking goals only:</strong> Targets are never mandatory trading quotas. Prioritize A+ setups, risk limits, and discipline over hitting a trade count.
        </span>
      </div>

      {/* Filters */}
      <Card className="p-3">
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-7 gap-2 text-xs">
          <Select value={filterScope} onChange={(e) => setFilterScope(e.target.value)} className="h-8 text-xs">
            <option value="">All Scopes</option>
            <option value="live">Real / Live</option>
            <option value="demo">Demo / Paper</option>
            <option value="backtest">Backtesting</option>
          </Select>
          <Select value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)} className="h-8 text-xs">
            <option value="">All Statuses</option>
            <option value="active">Active</option>
            <option value="paused">Paused</option>
            <option value="completed">Completed</option>
            <option value="exceeded">Exceeded</option>
            <option value="expired">Expired</option>
            <option value="archived">Archived</option>
          </Select>
          <Select value={filterAccount} onChange={(e) => setFilterAccount(e.target.value)} className="h-8 text-xs">
            <option value="">All Accounts</option>
            {accounts.map((a: any) => (
              <option key={a.id} value={a.id}>{a.name} ({a.account_type})</option>
            ))}
          </Select>
          <Select value={filterStrategy} onChange={(e) => setFilterStrategy(e.target.value)} className="h-8 text-xs">
            <option value="">All Strategies</option>
            {strategies.map((s: any) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </Select>
          <Input placeholder="Symbol…" value={filterSymbol} onChange={(e) => setFilterSymbol(e.target.value)} className="h-8 text-xs" />
          <Input type="date" value={filterFrom} onChange={(e) => setFilterFrom(e.target.value)} className="h-8 text-xs" />
          <Input type="date" value={filterTo} onChange={(e) => setFilterTo(e.target.value)} className="h-8 text-xs" />
        </div>
      </Card>

      {isLoading ? (
        <Card className="p-8 text-center text-xs text-muted">Loading trade targets…</Card>
      ) : targets.length === 0 ? (
        <Card className="p-8 text-center space-y-3">
          <p className="text-xs text-muted">No trade targets yet. Pick a preset (100–5,000) or create a custom range.</p>
          <div className="flex flex-wrap justify-center gap-1.5">
            {PRESETS.map((p) => (
              <Button
                key={p}
                size="sm"
                variant="outline"
                onClick={() => {
                  const b = periodBounds("monthly");
                  setEditingTarget(null);
                  setForm({
                    title: `${p.toLocaleString()} Trade Target`,
                    target_count: p,
                    period_type: p >= 1000 ? "yearly" : "monthly",
                    start_date: p >= 1000 ? periodBounds("yearly").start : b.start,
                    end_date: p >= 1000 ? periodBounds("yearly").end : b.end,
                    data_scope: "live",
                    account_id: "",
                    strategy_id: "",
                    symbol: "",
                    trading_days_json: [0, 1, 2, 3, 4],
                    holidays_json: [],
                    notes: "",
                  });
                  setModalOpen(true);
                }}
              >
                {p.toLocaleString()}
              </Button>
            ))}
          </div>
        </Card>
      ) : (
        <>
          {/* Target Selector Cards */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {targets.map((t: any) => {
              const sb = scopeBadge(t.data_scope);
              const selected = t.id === selectedId;
              return (
                <button
                  key={t.id}
                  onClick={() => {
                    setSelectedId(t.id);
                    const sd = new Date(`${t.start_date}T12:00:00Z`);
                    const now = new Date();
                    const anchor = now >= sd && now <= new Date(`${t.end_date}T12:00:00Z`) ? now : sd;
                    setCalYear(anchor.getFullYear());
                    setCalMonth(anchor.getMonth() + 1);
                  }}
                  className={cn(
                    "text-left rounded-[10px] border p-4 space-y-2.5 transition-colors bg-surface",
                    selected ? "border-[#00D9C0] ring-1 ring-[#00D9C0]/30" : "border-border hover:border-border-strong"
                  )}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-semibold text-sm truncate">{t.title}</div>
                      <div className="text-[10px] text-muted mt-0.5 capitalize">
                        {t.period_type} · {t.start_date} → {t.end_date}
                      </div>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <Badge variant="outline" className={cn("text-[9px]", sb.cls)}>{sb.label}</Badge>
                      <Badge variant={statusVariant(t.status)} className="text-[9px] capitalize">
                        {t.status}
                      </Badge>
                    </div>
                  </div>
                  <div className="h-2 rounded-full bg-elevated overflow-hidden">
                    <div
                      className="h-full bg-[#00D9C0] transition-all"
                      style={{ width: `${t.progress_pct}%` }}
                    />
                  </div>
                  <div className="flex items-center justify-between text-[11px] font-mono">
                    <span className="font-bold">{t.completed_trades.toLocaleString()} / {t.target_count.toLocaleString()}</span>
                    <span className="text-muted">
                      {t.raw_progress_pct ?? t.progress_pct}% · {t.is_exceeded ? `+${t.exceeded_by} over` : `${t.remaining_trades.toLocaleString()} left`}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>

          {/* Active Target Detailed View */}
          {detail && (
            <div className="space-y-4">
              <Card>
                <CardHeader className="flex-wrap gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <CardTitle>{detail.title}</CardTitle>
                      <Badge variant="outline" className={scopeBadge(detail.data_scope).cls}>
                        {scopeBadge(detail.data_scope).label}
                      </Badge>
                      <Badge variant={statusVariant(detail.status)} className="capitalize">
                        {detail.status}
                      </Badge>
                      {detail.symbol && <Badge variant="outline" className="font-mono">{detail.symbol}</Badge>}
                    </div>
                    <p className="text-[11px] text-muted mt-0.5">
                      Timezone: {detail.timezone} · Distinct canonical trades only (executions, scale-ins &amp; partial closes counted once)
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <Button size="sm" variant="outline" onClick={() => openEdit(detail)}>
                      <Edit3 className="h-3.5 w-3.5" /> Edit
                    </Button>
                    {detail.raw_status === "paused" ? (
                      <Button size="sm" variant="outline" onClick={() => actionMut.mutate({ id: detail.id, action: "resume" })}>
                        <Play className="h-3.5 w-3.5" /> Resume
                      </Button>
                    ) : (
                      <Button size="sm" variant="outline" onClick={() => actionMut.mutate({ id: detail.id, action: "pause" })}>
                        <Pause className="h-3.5 w-3.5" /> Pause
                      </Button>
                    )}
                    <Button size="sm" variant="outline" title="Reset count without deleting historical trades" onClick={() => actionMut.mutate({ id: detail.id, action: "reset" })}>
                      <RotateCcw className="h-3.5 w-3.5" /> Reset
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => actionMut.mutate({ id: detail.id, action: "archive" })}>
                      <Archive className="h-3.5 w-3.5" /> Archive
                    </Button>
                    <Button size="sm" variant="danger" onClick={() => deleteMut.mutate(detail.id)}>
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </CardHeader>

                <CardContent className="space-y-4">
                  {/* Interactive Progress Bar with Milestone Markers */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-xs font-mono">
                      <span className="font-bold text-sm">
                        {detail.completed_trades.toLocaleString()} / {detail.target_count.toLocaleString()} trades ({detail.raw_progress_pct ?? detail.progress_pct}%)
                      </span>
                      <span className="text-muted">
                        {detail.is_exceeded ? `Exceeded by +${detail.exceeded_by.toLocaleString()}` : `Remaining: ${detail.remaining_trades.toLocaleString()}`}
                      </span>
                    </div>
                    <div className="relative h-4 rounded-full bg-elevated overflow-hidden border border-border">
                      <div
                        className="h-full bg-[#00D9C0] transition-all duration-300"
                        style={{ width: `${detail.progress_pct}%` }}
                      />
                    </div>
                    <div className="flex items-center justify-between gap-2 flex-wrap text-[11px]">
                      {(detail.milestones || []).map((ms: any) => (
                        <div
                          key={ms.percent}
                          className={cn(
                            "inline-flex items-center gap-1 px-2 py-0.5 rounded-full border font-mono",
                            ms.reached
                              ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                              : "border-border text-muted"
                          )}
                        >
                          {ms.reached ? <CheckCircle2 className="h-3 w-3" /> : <Flag className="h-3 w-3" />}
                          {ms.percent}% ({ms.trade_threshold.toLocaleString()})
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Full Required KPI Strip (#3) */}
                  <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2.5">
                    {[
                      { l: "Total Target", v: detail.target_count.toLocaleString() },
                      { l: "Completed", v: detail.completed_trades.toLocaleString(), cls: "text-emerald-600 dark:text-emerald-400" },
                      { l: "Remaining", v: detail.remaining_trades.toLocaleString() },
                      { l: "Today's Trades", v: detail.today_trades.toLocaleString() },
                      { l: "Weekly / Monthly", v: `${detail.week_trades} / ${detail.month_trades}` },
                      { l: "Progress", v: `${detail.progress_pct}%`, cls: "text-[#008F80] dark:text-[#00D9C0]" },
                      { l: "Remaining Trading Days", v: `${detail.remaining_trading_days}d` },
                      { l: "Required Pace / Day", v: `${detail.required_pace_per_day}/d` },
                      { l: "Historical Pace", v: `${detail.historical_pace_per_day}/d` },
                      { l: "Est. Completion", v: detail.estimated_completion_date || "—" },
                    ].map((k) => (
                      <div key={k.l} className="rounded-xl border border-border bg-canvas p-2.5">
                        <div className="text-[10px] text-muted">{k.l}</div>
                        <div className={cn("text-sm font-bold font-mono mt-0.5", k.cls)}>{k.v}</div>
                      </div>
                    ))}
                  </div>
                </CardContent>
              </Card>

              {/* Charts: Cumulative Progress & Daily Breakdown */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <Card>
                  <CardHeader><CardTitle>Cumulative Progress Curve</CardTitle></CardHeader>
                  <CardContent className="h-64">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={detail.cumulative_series || []}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#293548" strokeOpacity={0.5} />
                        <XAxis dataKey="date" tick={{ fontSize: 10, fill: "#94A3B8" }} tickFormatter={(v) => v.slice(5)} />
                        <YAxis tick={{ fontSize: 10, fill: "#94A3B8" }} />
                        <Tooltip contentStyle={{ backgroundColor: "var(--bg-surface)", border: "1px solid var(--border-subtle)", borderRadius: "8px", fontSize: "12px", color: "var(--text-primary)" }} />
                        <Line type="monotone" dataKey="actual_cumulative" name="Actual" stroke="#22C55E" strokeWidth={2.25} dot={false} />
                        <Line type="monotone" dataKey="planned_cumulative" name="Planned" stroke="#00D9C0" strokeWidth={2} strokeDasharray="4 4" dot={false} />
                        <Line type="monotone" dataKey="pace_line" name="Even Pace" stroke="#94A3B8" strokeWidth={1.5} dot={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader><CardTitle>Daily Trade Breakdown</CardTitle></CardHeader>
                  <CardContent className="h-64">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={detail.daily_breakdown || []}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#293548" strokeOpacity={0.5} />
                        <XAxis dataKey="date" tick={{ fontSize: 10, fill: "#94A3B8" }} tickFormatter={(v) => v.slice(5)} />
                        <YAxis tick={{ fontSize: 10, fill: "#94A3B8" }} allowDecimals={false} />
                        <Tooltip contentStyle={{ backgroundColor: "var(--bg-surface)", border: "1px solid var(--border-subtle)", borderRadius: "8px", fontSize: "12px", color: "var(--text-primary)" }} />
                        <Bar dataKey="planned" name="Planned" fill="#00D9C0" radius={[3, 3, 0, 0]} />
                        <Bar dataKey="actual" name="Actual" fill="#22C55E" radius={[3, 3, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </CardContent>
                </Card>
              </div>

              {/* Future Calendar Planner (#4) */}
              <Card>
                <CardHeader className="flex-wrap gap-2">
                  <CardTitle className="flex items-center gap-2">
                    <Calendar className="h-4 w-4 text-cyan-500 dark:text-cyan-400" />
                    Future Calendar Planner (Planned vs Actual)
                  </CardTitle>
                  <div className="flex items-center gap-1.5">
                    <Button size="icon" variant="outline" className="h-7 w-7" onClick={() => shiftMonth(-1)}>
                      <ChevronLeft className="h-3.5 w-3.5" />
                    </Button>
                    <span className="text-xs font-semibold min-w-[120px] text-center">{MONTHS[calMonth - 1]} {calYear}</span>
                    <Button size="icon" variant="outline" className="h-7 w-7" onClick={() => shiftMonth(1)}>
                      <ChevronRight className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </CardHeader>
                <CardContent className="p-3">
                  <p className="text-[11px] text-muted mb-2">Click any date within your target range to set a planned trade count (optional guidance only).</p>
                  <div className="grid grid-cols-7 gap-1 mb-1">
                    {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((wd) => (
                      <div key={wd} className="text-center text-[10px] font-semibold text-muted py-1">{wd}</div>
                    ))}
                  </div>
                  <div className="grid grid-cols-7 gap-1">
                    {Array.from({ length: firstWeekday }).map((_, i) => (
                      <div key={`pad-${i}`} className="min-h-[64px] rounded-lg bg-surface" />
                    ))}
                    {Array.from({ length: daysInMonth }).map((_, idx) => {
                      const dNum = idx + 1;
                      const iso = `${calPrefix}-${String(dNum).padStart(2, "0")}`;
                      const cell = calMap.get(iso);
                      const inRange = Boolean(cell);
                      return (
                        <button
                          key={iso}
                          type="button"
                          disabled={!inRange}
                          onClick={() => cell && setEditingDay({ date: iso, value: String(cell.planned || cell.suggested || 0) })}
                          className={cn(
                            "min-h-[64px] rounded-lg border p-1.5 text-left flex flex-col justify-between transition-all text-[10px]",
                            !inRange
                              ? "opacity-35 bg-surface border-border cursor-default"
                              : cell.is_holiday
                              ? "bg-amber-500/10 border-amber-500/30 hover:border-amber-400"
                              : cell.is_today
                              ? "bg-[#00D9C0]/15 border-[#00D9C0]"
                              : cell.is_trading_day
                              ? "bg-canvas border-border hover:border-[#00D9C0]/60"
                              : "bg-surface border-border hover:border-border-strong"
                          )}
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-mono font-semibold text-muted">{dNum}</span>
                            {cell?.is_holiday && <span className="text-[8px] font-bold text-amber-500">HOL</span>}
                          </div>
                          {inRange && (
                            <div className="font-mono leading-tight">
                              <div className="text-[#16A34A] dark:text-[#22C55E] font-bold">A: {cell.actual}</div>
                              <div className="text-[#008F80] dark:text-[#00D9C0]">
                                P: {cell.planned > 0 ? cell.planned : cell.suggested > 0 ? `~${cell.suggested}` : 0}
                              </div>
                            </div>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </CardContent>
              </Card>
            </div>
          )}
        </>
      )}

      {/* Edit Day Planned Count Modal */}
      <Modal open={Boolean(editingDay)} onClose={() => setEditingDay(null)} title={`Plan Trades for ${editingDay?.date || ""}`}>
        {editingDay && detail && (
          <div className="space-y-3 text-xs">
            <Label>Planned Trade Count (set 0 to clear)</Label>
            <Input
              type="number"
              min={0}
              max={10000}
              value={editingDay.value}
              onChange={(e) => setEditingDay({ ...editingDay, value: e.target.value })}
            />
            <p className="text-[10px] text-muted">Planning reminder only — never force trades if quality setups do not appear.</p>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setEditingDay(null)}>Cancel</Button>
              <Button onClick={() => planDayMut.mutate({ id: detail.id, date: editingDay.date, count: Math.max(0, Number(editingDay.value) || 0) })}>
                Save Plan
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* Create / Edit Target Modal */}
      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editingTarget ? "Edit Trade Target" : "Create Trade Target"} wide>
        <div className="space-y-3 text-xs">
          <div>
            <Label>Target Title</Label>
            <Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="e.g., Q1 Live Execution Plan" />
          </div>

          <div>
            <Label>Preset Trade Count (or enter custom below)</Label>
            <div className="flex flex-wrap gap-1.5 mt-1">
              {PRESETS.map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => setForm({ ...form, target_count: p })}
                  className={cn(
                    "px-2.5 py-1 rounded-lg border font-mono text-[11px] transition-colors",
                    Number(form.target_count) === p
                      ? "bg-[#00D9C0]/15 border-[#00D9C0] text-[#008F80] dark:text-[#00D9C0] font-bold"
                      : "border-border text-muted hover:text-foreground"
                  )}
                >
                  {p.toLocaleString()}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <Label>Custom Target Count</Label>
              <Input
                type="number"
                min={1}
                max={1000000}
                value={form.target_count}
                onChange={(e) => setForm({ ...form, target_count: Number(e.target.value) })}
              />
            </div>
            <div>
              <Label>Period Range</Label>
              <Select
                value={form.period_type}
                onChange={(e) => {
                  const pt = e.target.value;
                  const b = periodBounds(pt);
                  setForm({ ...form, period_type: pt, start_date: pt === "custom" ? form.start_date : b.start, end_date: pt === "custom" ? form.end_date : b.end });
                }}
              >
                <option value="monthly">Monthly</option>
                <option value="quarterly">Quarterly</option>
                <option value="yearly">Yearly</option>
                <option value="custom">Custom Range</option>
              </Select>
            </div>
            <div>
              <Label>Data Scope (Strictly Separated)</Label>
              <Select value={form.data_scope} onChange={(e) => setForm({ ...form, data_scope: e.target.value })}>
                <option value="live">Real / Live Trades</option>
                <option value="demo">Demo / Paper Trades</option>
                <option value="backtest">Backtesting Trades</option>
              </Select>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div><Label>Start Date</Label><Input type="date" value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value })} /></div>
            <div><Label>End Date</Label><Input type="date" value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} /></div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <Label>Account Filter (optional)</Label>
              <Select value={form.account_id} onChange={(e) => setForm({ ...form, account_id: e.target.value })}>
                <option value="">All matching scope</option>
                {accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name} ({a.account_type})</option>)}
              </Select>
            </div>
            <div>
              <Label>Strategy Filter (optional)</Label>
              <Select value={form.strategy_id} onChange={(e) => setForm({ ...form, strategy_id: e.target.value })}>
                <option value="">All Strategies</option>
                {strategies.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </Select>
            </div>
            <div>
              <Label>Symbol Filter (optional)</Label>
              <Input value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })} placeholder="e.g., XAUUSD" />
            </div>
          </div>

          <div>
            <Label>Active Trading Days</Label>
            <div className="flex flex-wrap gap-1.5 mt-1">
              {WEEKDAYS.map((wd) => {
                const active = form.trading_days_json.includes(wd.idx);
                return (
                  <button
                    key={wd.idx}
                    type="button"
                    onClick={() => {
                      const next = active
                        ? form.trading_days_json.filter((x) => x !== wd.idx)
                        : [...form.trading_days_json, wd.idx].sort();
                      setForm({ ...form, trading_days_json: next.length ? next : [wd.idx] });
                    }}
                    className={cn(
                      "px-2.5 py-1 rounded-lg border text-[11px]",
                      active ? "bg-cyan-500/20 border-cyan-400 text-cyan-700 dark:text-cyan-300 font-semibold" : "border-border text-muted"
                    )}
                  >
                    {wd.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div>
            <Label>Market Holidays (excluded from remaining trading days &amp; ETA)</Label>
            <div className="flex gap-2 mt-1">
              <Input type="date" value={holidayInput} onChange={(e) => setHolidayInput(e.target.value)} className="h-8 text-xs w-[170px]" />
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  if (holidayInput && !form.holidays_json.includes(holidayInput)) {
                    setForm({ ...form, holidays_json: [...form.holidays_json, holidayInput].sort() });
                  }
                  setHolidayInput("");
                }}
              >
                Add Holiday
              </Button>
            </div>
            <div className="flex flex-wrap gap-1.5 mt-2">
              {form.holidays_json.map((h) => (
                <Badge key={h} variant="outline" className="font-mono inline-flex items-center gap-1">
                  {h}
                  <button type="button" onClick={() => setForm({ ...form, holidays_json: form.holidays_json.filter((x) => x !== h) })}>
                    <X className="h-3 w-3" />
                  </button>
                </Badge>
              ))}
            </div>
          </div>

          <div>
            <Label>Notes (optional)</Label>
            <Textarea rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t border-border">
            <Button variant="outline" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button onClick={() => form.title.trim() && saveMut.mutate()} disabled={saveMut.isPending}>
              {editingTarget ? "Save Changes" : "Create Target"}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

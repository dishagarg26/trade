"use client";

import React, { useState } from "react";
import Link from "next/link";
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
  Cell,
} from "recharts";
import {
  Flame,
  Plus,
  Check,
  Trash2,
  Edit3,
  BarChart3,
  Target,
  Calendar,
  TrendingUp,
  Award,
  AlertTriangle,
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
import { cn, formatCurrency, pnlClass } from "@/lib/utils";
import { TradeTargetWidget } from "@/components/targets/TradeTargetWidget";

const CATEGORIES = [
  { value: "pre_market", label: "Pre-Market" },
  { value: "execution", label: "Execution" },
  { value: "risk", label: "Risk Mgmt" },
  { value: "review", label: "Review" },
  { value: "mindset", label: "Mindset" },
  { value: "discipline", label: "Discipline" },
];

const FREQUENCIES = [
  { value: "daily", label: "Daily" },
  { value: "weekdays", label: "Weekdays" },
  { value: "weekly", label: "Weekly" },
];

const PRESET_COLORS = ["#00D9C0", "#22C55E", "#F59E0B", "#38BDF8", "#94A3B8", "#EF4444"];

function todayIso(): string {
  const d = new Date();
  const off = d.getTimezoneOffset();
  return new Date(d.getTime() - off * 60000).toISOString().slice(0, 10);
}

export default function ProgressPage() {
  const qc = useQueryClient();
  const { user, toast } = useAppStore();
  const currency = user?.preferences?.base_currency || "USD";

  const [tab, setTab] = useState<"tracker" | "analytics">("tracker");
  const [period, setPeriod] = useState<"daily" | "weekly" | "monthly">("daily");
  const [anchorDate, setAnchorDate] = useState(todayIso());
  const [days, setDays] = useState(90);
  const [accountId, setAccountId] = useState("");

  const [modalOpen, setModalOpen] = useState(false);
  const [editingHabit, setEditingHabit] = useState<any>(null);
  const [form, setForm] = useState({
    title: "",
    description: "",
    category: "discipline",
    frequency: "daily",
    weight: 10,
    color: "#00D9C0",
  });

  const { data: accounts = [] } = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiFetch("/api/v1/accounts"),
  });

  const trackerQs = buildQuery({ period, date: anchorDate });
  const { data: tracker, isLoading: trackerLoading } = useQuery({
    queryKey: ["progress-tracker", trackerQs],
    queryFn: () => apiFetch(`/api/v1/progress/tracker${trackerQs}`),
  });

  const analyticsQs = buildQuery({ days, account_id: accountId });
  const { data: analytics, isLoading: analyticsLoading } = useQuery({
    queryKey: ["progress-analytics", analyticsQs],
    queryFn: () => apiFetch(`/api/v1/progress/analytics${analyticsQs}`),
    enabled: tab === "analytics",
  });

  const toggleMut = useMutation({
    mutationFn: ({ habitId, completed }: { habitId: string; completed: boolean }) =>
      apiFetch(`/api/v1/progress/habits/${habitId}/toggle`, {
        method: "POST",
        body: JSON.stringify({ log_date: anchorDate, completed }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["progress-tracker"] });
      qc.invalidateQueries({ queryKey: ["progress-analytics"] });
      qc.invalidateQueries({ queryKey: ["calendar"] });
    },
    onError: (e: any) => toast({ title: "Could not update habit", description: e?.message, variant: "error" }),
  });

  const saveHabitMut = useMutation({
    mutationFn: () => {
      const body = {
        title: form.title.trim(),
        description: form.description.trim(),
        category: form.category,
        frequency: form.frequency,
        weight: Number(form.weight) || 10,
        color: form.color,
      };
      if (editingHabit) {
        return apiFetch(`/api/v1/progress/habits/${editingHabit.id}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
      }
      return apiFetch("/api/v1/progress/habits", {
        method: "POST",
        body: JSON.stringify(body),
      });
    },
    onSuccess: () => {
      toast({ title: editingHabit ? "Habit updated" : "Habit created" });
      setModalOpen(false);
      setEditingHabit(null);
      qc.invalidateQueries({ queryKey: ["progress-tracker"] });
      qc.invalidateQueries({ queryKey: ["calendar"] });
    },
    onError: (e: any) => toast({ title: "Save failed", description: e?.message, variant: "error" }),
  });

  const deleteHabitMut = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/progress/habits/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      toast({ title: "Habit deleted" });
      qc.invalidateQueries({ queryKey: ["progress-tracker"] });
      qc.invalidateQueries({ queryKey: ["calendar"] });
    },
  });

  const openCreate = () => {
    setEditingHabit(null);
    setForm({ title: "", description: "", category: "discipline", frequency: "daily", weight: 10, color: "#00D9C0" });
    setModalOpen(true);
  };

  const openEdit = (h: any) => {
    setEditingHabit(h);
    setForm({
      title: h.title,
      description: h.description || "",
      category: h.category || "discipline",
      frequency: h.frequency || "daily",
      weight: h.weight || 10,
      color: h.color || "#00D9C0",
    });
    setModalOpen(true);
  };

  const heatColor = (pct: number, hasRoutine: boolean) => {
    if (pct >= 100) return "bg-[#22C55E] text-[#052E16] border-[#22C55E]";
    if (pct >= 60) return "bg-[#22C55E]/35 border-[#22C55E]/50 text-foreground";
    if (pct >= 30 || hasRoutine) return "bg-[#00D9C0]/25 border-[#00D9C0]/45 text-foreground";
    if (pct > 0) return "bg-[#F59E0B]/25 border-[#F59E0B]/40 text-foreground";
    return "bg-canvas border-border text-muted";
  };

  const habits = tracker?.habits || [];
  const heatmap = tracker?.heatmap || [];
  const repCcy = analytics?.reporting_currency || currency;

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight flex items-center gap-2">
            <Flame className="h-5 w-5 text-amber-400" />
            Progress Tracker
          </h1>
          <p className="text-xs text-muted">
            Daily habits, discipline score, consistency streaks, and rule-adherence vs profitability analytics.
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <div className="inline-flex rounded-lg border border-border bg-surface p-0.5 text-xs">
            <button
              onClick={() => setTab("tracker")}
              className={cn(
                "px-3 py-1.5 rounded-md font-medium inline-flex items-center gap-1.5 transition-colors",
                tab === "tracker" ? "bg-[#00D9C0] text-[#06211E] font-semibold" : "text-muted hover:text-foreground"
              )}
            >
              <Target className="h-3.5 w-3.5" /> Tracker
            </button>
            <button
              onClick={() => setTab("analytics")}
              className={cn(
                "px-3 py-1.5 rounded-md font-medium inline-flex items-center gap-1.5 transition-colors",
                tab === "analytics" ? "bg-[#00D9C0] text-[#06211E] font-semibold" : "text-muted hover:text-foreground"
              )}
            >
              <BarChart3 className="h-3.5 w-3.5" /> Analytics
            </button>
          </div>
          <Button size="sm" onClick={openCreate}>
            <Plus className="h-3.5 w-3.5" /> New Habit
          </Button>
        </div>
      </div>

      {tab === "tracker" && (
        <div className="space-y-4">
          {/* Controls */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="inline-flex rounded-lg border border-border bg-surface p-0.5 text-xs w-fit">
              {(["daily", "weekly", "monthly"] as const).map((p) => (
                <button
                  key={p}
                  onClick={() => setPeriod(p)}
                  className={cn(
                    "px-3 py-1 rounded-md capitalize font-medium transition-colors",
                    period === p ? "bg-elevated text-foreground border border-border" : "text-muted hover:text-foreground"
                  )}
                >
                  {p}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2">
              <Input
                type="date"
                value={anchorDate}
                onChange={(e) => setAnchorDate(e.target.value)}
                className="h-8 text-xs w-[150px]"
              />
              <Button variant="outline" size="sm" onClick={() => setAnchorDate(todayIso())}>
                Today
              </Button>
              <Link href={`/routines?date=${anchorDate}`}>
                <Button variant="secondary" size="sm">Open Daily Rituals</Button>
              </Link>
              <Link href="/goals#targets">
                <Button variant="outline" size="sm">Trade Targets</Button>
              </Link>
            </div>
          </div>

          {/* KPI Strip */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <Card className="p-3.5">
              <div className="text-[11px] text-muted flex items-center justify-between">
                <span>Discipline Score</span>
                <Award className="h-3.5 w-3.5 text-[#00D9C0]" />
              </div>
              <div className="text-2xl font-bold font-mono mt-1 text-[#008F80] dark:text-[#00D9C0]">
                {tracker?.discipline_score !== null && tracker?.discipline_score !== undefined
                  ? `${tracker.discipline_score}/100`
                  : "—"}
              </div>
              <div className="text-[10px] text-muted mt-0.5">Weighted habits + daily rituals</div>
            </Card>
            <Card className="p-3.5">
              <div className="text-[11px] text-muted flex items-center justify-between">
                <span>Completion ({period})</span>
                <Check className="h-3.5 w-3.5 text-emerald-400" />
              </div>
              <div className="text-2xl font-bold font-mono mt-1 text-emerald-500 dark:text-emerald-400">
                {tracker ? `${period === "daily" ? tracker.daily_completion_pct : tracker.period_completion_pct}%` : "—"}
              </div>
              <div className="text-[10px] text-muted mt-0.5">
                {tracker
                  ? period === "daily"
                    ? `${tracker.completed_today} / ${tracker.total_habits} habits on ${anchorDate}`
                    : `${tracker.completed_in_period} / ${tracker.expected_in_period} check-ins (${period})`
                  : "Loading…"}
              </div>
            </Card>
            <Card className="p-3.5">
              <div className="text-[11px] text-muted flex items-center justify-between">
                <span>Consistency Streak</span>
                <Flame className="h-3.5 w-3.5 text-amber-400" />
              </div>
              <div className="text-2xl font-bold font-mono mt-1 text-amber-400">
                {tracker ? `${tracker.consistency_streak}d` : "—"}
              </div>
              <div className="text-[10px] text-muted mt-0.5">Days with ≥50% habits or ritual</div>
            </Card>
            <Card className="p-3.5">
              <div className="text-[11px] text-muted flex items-center justify-between">
                <span>Best Streak</span>
                <TrendingUp className="h-3.5 w-3.5 text-cyan-400" />
              </div>
              <div className="text-2xl font-bold font-mono mt-1 text-cyan-400">
                {tracker ? `${tracker.best_consistency_streak}d` : "—"}
              </div>
              <div className="text-[10px] text-muted mt-0.5">Rolling 90-day record</div>
            </Card>
          </div>

          <TradeTargetWidget accountId={accountId} />

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            {/* Habit Checklist */}
            <Card className="lg:col-span-7">
              <CardHeader>
                <CardTitle>Custom Habits &amp; Checklists ({habits.length})</CardTitle>
                <span className="text-[11px] text-muted">
                  {tracker ? `${tracker.range_start} → ${tracker.range_end}` : ""}
                </span>
              </CardHeader>
              <CardContent className="space-y-2.5">
                {trackerLoading ? (
                  <p className="text-xs text-muted py-6 text-center">Loading habits…</p>
                ) : habits.length === 0 ? (
                  <div className="text-center py-8 space-y-2">
                    <p className="text-xs text-muted">No habits yet. Build your trading discipline checklist.</p>
                    <Button size="sm" onClick={openCreate}>
                      <Plus className="h-3.5 w-3.5" /> Add First Habit
                    </Button>
                  </div>
                ) : (
                  habits.map((h: any) => (
                    <div
                      key={h.id}
                      className={cn(
                        "rounded-xl border p-3 flex items-start gap-3 transition-colors",
                        h.completed_today ? "border-emerald-500/40 bg-emerald-500/5" : "border-border bg-canvas"
                      )}
                    >
                      <button
                        onClick={() => toggleMut.mutate({ habitId: h.id, completed: !h.completed_today })}
                        aria-label={`Toggle ${h.title}`}
                        className={cn(
                          "mt-0.5 h-5 w-5 rounded-md border flex items-center justify-center shrink-0 transition-all",
                          h.completed_today
                            ? "bg-emerald-500 border-emerald-500 text-white"
                            : "border-border bg-surface hover:border-accent"
                        )}
                      >
                        {h.completed_today && <Check className="h-3.5 w-3.5" />}
                      </button>

                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="h-2 w-2 rounded-full shrink-0" style={{ background: h.color }} />
                          <span className={cn("text-sm font-semibold", h.completed_today && "line-through text-muted")}>
                            {h.title}
                          </span>
                          <Badge variant="outline" className="text-[10px] capitalize">
                            {h.category.replace("_", " ")}
                          </Badge>
                          <Badge variant="outline" className="text-[10px] capitalize">
                            {h.frequency}
                          </Badge>
                          <span className="text-[10px] text-muted font-mono">wt:{h.weight}</span>
                        </div>
                        {h.description && <p className="text-[11px] text-muted mt-1">{h.description}</p>}

                        <div className="mt-2 flex items-center gap-3 text-[10px] text-muted">
                          <div className="flex-1 h-1.5 rounded-full bg-elevated overflow-hidden">
                            <div
                              className="h-full rounded-full transition-all"
                              style={{ width: `${Math.min(100, h.completion_rate)}%`, background: h.color }}
                            />
                          </div>
                          <span className="font-mono shrink-0">
                            {h.completed_in_period}/{h.expected_in_period} ({h.completion_rate}%)
                          </span>
                          <span className="inline-flex items-center gap-0.5 text-amber-600 dark:text-amber-400 font-mono shrink-0">
                            <Flame className="h-3 w-3" /> {h.current_streak}{h.streak_unit || "d"} (best {h.best_streak}{h.streak_unit || "d"})
                          </span>
                        </div>
                      </div>

                      <div className="flex items-center gap-1 shrink-0">
                        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => openEdit(h)}>
                          <Edit3 className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          size="icon"
                          variant="ghost"
                          className="h-7 w-7 text-muted hover:text-loss"
                          onClick={() => deleteHabitMut.mutate(h.id)}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>

            {/* 35-Day Heatmap Calendar */}
            <Card className="lg:col-span-5">
              <CardHeader>
                <CardTitle className="flex items-center gap-1.5">
                  <Calendar className="h-4 w-4 text-[#00D9C0]" />
                  35-Day Completion Heatmap
                </CardTitle>
                <span className="text-[10px] text-muted">Click day to review</span>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="grid grid-cols-7 gap-1.5">
                  {heatmap.map((cell: any) => {
                    const hasRoutine = cell.has_start || cell.has_report || cell.has_eod;
                    const isSelected = cell.date === anchorDate;
                    return (
                      <button
                        key={cell.date}
                        onClick={() => setAnchorDate(cell.date)}
                        title={`${cell.date} • ${cell.completed}/${cell.total} habits (${cell.completion_pct}%)${
                          cell.discipline_score !== null ? ` • Disc ${cell.discipline_score}` : ""
                        }`}
                        className={cn(
                          "aspect-square rounded-lg border flex flex-col items-center justify-center p-1 transition-all",
                          heatColor(cell.completion_pct, hasRoutine),
                          isSelected && "ring-2 ring-accent ring-offset-1 ring-offset-surface"
                        )}
                      >
                        <span className="text-[10px] font-mono font-bold leading-none">{cell.date.slice(-2)}</span>
                        <div className="flex items-center gap-0.5 mt-1">
                          {cell.has_start && <span className="h-1 w-1 rounded-full bg-[#00D9C0]" />}
                          {cell.has_report && <span className="h-1 w-1 rounded-full bg-[#F59E0B]" />}
                          {cell.has_eod && <span className="h-1 w-1 rounded-full bg-[#22C55E]" />}
                        </div>
                      </button>
                    );
                  })}
                </div>
                <div className="flex items-center justify-between text-[10px] text-muted pt-2 border-t border-border">
                  <div className="flex items-center gap-2">
                    <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-[#00D9C0]" /> Start</span>
                    <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-[#F59E0B]" /> Report</span>
                    <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-[#22C55E]" /> EOD</span>
                  </div>
                  <span>Darker green = higher %</span>
                </div>
              </CardContent>
            </Card>
          </div>
        </div>
      )}

      {tab === "analytics" && (
        <div className="space-y-4">
          <div className="flex items-center gap-2 flex-wrap">
            <Select value={String(days)} onChange={(e) => setDays(Number(e.target.value))} className="h-8 text-xs w-[140px]">
              <option value="30">Last 30 Days</option>
              <option value="60">Last 60 Days</option>
              <option value="90">Last 90 Days</option>
              <option value="180">Last 180 Days</option>
            </Select>
            <Select value={accountId} onChange={(e) => setAccountId(e.target.value)} className="h-8 text-xs w-[200px]">
              <option value="">All Trading Accounts</option>
              {accounts.map((a: any) => (
                <option key={a.id} value={a.id}>{a.name} ({a.currency})</option>
              ))}
            </Select>
            {analytics && (
              <span className="text-[11px] text-muted ml-auto">
                Timezone: {analytics.timezone} · Currency: {repCcy}
              </span>
            )}
          </div>

          {analyticsLoading ? (
            <Card className="p-8 text-center text-xs text-muted">Calculating progress analytics…</Card>
          ) : !analytics ? (
            <Card className="p-8 text-center text-xs text-muted">No analytics available.</Card>
          ) : (
            <>
              {/* Analytics KPI Strip */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <Card className="p-3.5">
                  <div className="text-[11px] text-muted">Habit Consistency ({days}d)</div>
                  <div className="text-2xl font-bold font-mono mt-1 text-emerald-400">
                    {analytics.habit_consistency_pct}%
                  </div>
                </Card>
                <Card className="p-3.5">
                  <div className="text-[11px] text-muted flex items-center gap-1">
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-400" /> Top Mistake
                  </div>
                  <div className="text-base font-bold mt-1 truncate">
                    {analytics.mistake_frequency?.[0]?.mistake || "None logged"}
                  </div>
                  <div className="text-[10px] text-muted">
                    {analytics.mistake_frequency?.[0] ? `${analytics.mistake_frequency[0].count} occurrences` : "Keep tracking EOD reviews"}
                  </div>
                </Card>
                <Card className="p-3.5">
                  <div className="text-[11px] text-muted">High Adherence Bucket Net P&amp;L</div>
                  <div className={cn("text-2xl font-bold font-mono mt-1", pnlClass(analytics.adherence_vs_profitability?.[0]?.net_pnl))}>
                    {formatCurrency(analytics.adherence_vs_profitability?.[0]?.net_pnl || 0, repCcy, true)}
                  </div>
                  <div className="text-[10px] text-muted">
                    {analytics.adherence_vs_profitability?.[0]?.trades || 0} trades · {analytics.adherence_vs_profitability?.[0]?.win_rate || 0}% WR
                  </div>
                </Card>
              </div>

              {/* Charts */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <Card>
                  <CardHeader><CardTitle>Discipline &amp; Habit Trend</CardTitle></CardHeader>
                  <CardContent className="h-64">
                    {analytics.discipline_trend?.length > 0 ? (
                      <ResponsiveContainer width="100%" height="100%">
                        <LineChart data={analytics.discipline_trend}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#293548" strokeOpacity={0.5} />
                          <XAxis dataKey="date" tick={{ fontSize: 10, fill: "#94A3B8" }} tickFormatter={(v) => v.slice(5)} />
                          <YAxis domain={[0, 100]} tick={{ fontSize: 10, fill: "#94A3B8" }} />
                          <Tooltip contentStyle={{ backgroundColor: "var(--bg-surface)", border: "1px solid var(--border-subtle)", borderRadius: "8px", fontSize: "12px", color: "var(--text-primary)" }} />
                          <Line type="monotone" dataKey="discipline_score" name="Discipline" stroke="#00D9C0" strokeWidth={2} dot={false} />
                          <Line type="monotone" dataKey="habit_pct" name="Habits %" stroke="#22C55E" strokeWidth={2} dot={false} />
                        </LineChart>
                      </ResponsiveContainer>
                    ) : (
                      <p className="text-xs text-muted text-center pt-20">Complete habits or daily routines to see trends.</p>
                    )}
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader><CardTitle>Rule Adherence vs Profitability</CardTitle></CardHeader>
                  <CardContent className="h-64">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={analytics.adherence_vs_profitability || []}>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
                        <XAxis dataKey="bucket" tick={{ fontSize: 9 }} />
                        <YAxis tick={{ fontSize: 10 }} />
                        <Tooltip formatter={(val: any) => formatCurrency(Number(val), repCcy, true)} />
                        <Bar dataKey="net_pnl" name="Net P&L" radius={[6, 6, 0, 0]}>
                          {(analytics.adherence_vs_profitability || []).map((entry: any, i: number) => (
                            <Cell key={i} fill={entry.net_pnl >= 0 ? "#10B981" : "#EF4444"} />
                          ))}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </CardContent>
                </Card>
              </div>

              {/* Mistakes + Weekly/Monthly Tables */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
                <Card className="lg:col-span-5">
                  <CardHeader><CardTitle>Mistake Frequency</CardTitle></CardHeader>
                  <CardContent className="h-60">
                    {analytics.mistake_frequency?.length > 0 ? (
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={analytics.mistake_frequency} layout="vertical">
                          <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
                          <XAxis type="number" tick={{ fontSize: 10 }} allowDecimals={false} />
                          <YAxis type="category" dataKey="mistake" width={110} tick={{ fontSize: 10 }} />
                          <Tooltip />
                          <Bar dataKey="count" fill="#F59E0B" radius={[0, 6, 6, 0]} />
                        </BarChart>
                      </ResponsiveContainer>
                    ) : (
                      <p className="text-xs text-muted text-center pt-20">No mistakes logged in this period.</p>
                    )}
                  </CardContent>
                </Card>

                <Card className="lg:col-span-7">
                  <CardHeader><CardTitle>Weekly &amp; Monthly Review Summaries</CardTitle></CardHeader>
                  <CardContent className="space-y-4 text-xs overflow-x-auto">
                    <div>
                      <div className="text-[11px] font-semibold text-muted mb-1.5">Weekly Summary</div>
                      <table className="w-full text-left border-collapse">
                        <thead>
                          <tr className="border-b border-border text-[10px] text-muted">
                            <th className="py-1.5 pr-2">Week</th>
                            <th className="py-1.5 px-2 text-right">Trades</th>
                            <th className="py-1.5 px-2 text-right">Win Rate</th>
                            <th className="py-1.5 px-2 text-right">Net P&amp;L</th>
                            <th className="py-1.5 pl-2 text-right">Avg Disc.</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(analytics.weekly_summaries || []).map((w: any) => (
                            <tr key={w.period} className="border-b border-border">
                              <td className="py-1.5 pr-2 font-mono">{w.period}</td>
                              <td className="py-1.5 px-2 text-right font-mono">{w.trades}</td>
                              <td className="py-1.5 px-2 text-right font-mono">{w.win_rate}%</td>
                              <td className={cn("py-1.5 px-2 text-right font-mono font-semibold", pnlClass(w.net_pnl))}>
                                {formatCurrency(w.net_pnl, repCcy, true)}
                              </td>
                              <td className="py-1.5 pl-2 text-right font-mono">{w.avg_discipline ?? "—"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    <div>
                      <div className="text-[11px] font-semibold text-muted mb-1.5">Monthly Summary</div>
                      <table className="w-full text-left border-collapse">
                        <thead>
                          <tr className="border-b border-border text-[10px] text-muted">
                            <th className="py-1.5 pr-2">Month</th>
                            <th className="py-1.5 px-2 text-right">Trades</th>
                            <th className="py-1.5 px-2 text-right">Win Rate</th>
                            <th className="py-1.5 px-2 text-right">Net P&amp;L</th>
                            <th className="py-1.5 pl-2 text-right">Habit %</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(analytics.monthly_summaries || []).map((m: any) => (
                            <tr key={m.period} className="border-b border-border">
                              <td className="py-1.5 pr-2 font-mono">{m.period}</td>
                              <td className="py-1.5 px-2 text-right font-mono">{m.trades}</td>
                              <td className="py-1.5 px-2 text-right font-mono">{m.win_rate}%</td>
                              <td className={cn("py-1.5 px-2 text-right font-mono font-semibold", pnlClass(m.net_pnl))}>
                                {formatCurrency(m.net_pnl, repCcy, true)}
                              </td>
                              <td className="py-1.5 pl-2 text-right font-mono">
                                {m.avg_habit_consistency !== null ? `${m.avg_habit_consistency}%` : "—"}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </CardContent>
                </Card>
              </div>
            </>
          )}
        </div>
      )}

      {/* Habit Create / Edit Modal */}
      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editingHabit ? "Edit Trading Habit" : "Create Trading Habit"}
      >
        <div className="space-y-3 text-xs">
          <div>
            <Label>Habit Title</Label>
            <Input
              value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })}
              placeholder="e.g., Review HTF levels before open"
            />
          </div>
          <div>
            <Label>Description (optional)</Label>
            <Textarea
              rows={2}
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              placeholder="Criteria for marking this habit complete"
            />
          </div>
          <div className="grid grid-cols-3 gap-2">
            <div>
              <Label>Category</Label>
              <Select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
                {CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
              </Select>
            </div>
            <div>
              <Label>Frequency</Label>
              <Select value={form.frequency} onChange={(e) => setForm({ ...form, frequency: e.target.value })}>
                {FREQUENCIES.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
              </Select>
            </div>
            <div>
              <Label>Weight (1–100)</Label>
              <Input
                type="number"
                min={1}
                max={100}
                value={form.weight}
                onChange={(e) => setForm({ ...form, weight: Number(e.target.value) })}
              />
            </div>
          </div>
          <div>
            <Label>Color</Label>
            <div className="flex items-center gap-2 mt-1">
              {PRESET_COLORS.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setForm({ ...form, color: c })}
                  className={cn("h-6 w-6 rounded-full border-2", form.color === c ? "border-white scale-110" : "border-transparent")}
                  style={{ background: c }}
                />
              ))}
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button onClick={() => form.title.trim() && saveHabitMut.mutate()} disabled={saveHabitMut.isPending}>
              {editingHabit ? "Save Changes" : "Create Habit"}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

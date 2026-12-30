"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Sunrise,
  FileBarChart2,
  Moon,
  ChevronLeft,
  ChevronRight,
  Save,
  Plus,
  X,
  CheckCircle2,
  AlertTriangle,
  Star,
  Copy,
  TrendingUp,
  TrendingDown,
  Clock,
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
import { cn, formatCurrency, formatDuration, pnlClass } from "@/lib/utils";

const MOOD_PRESETS = ["Calm", "Focused", "Confident", "Neutral", "Anxious", "Tired", "Impatient"];
const MISTAKE_PRESETS = [
  "Overtrading",
  "FOMO Entry",
  "Moved Stop-Loss",
  "Early Exit",
  "Revenge Trade",
  "Ignored Playbook",
  "Oversized Position",
];
const EMOTION_PRESETS = ["Discipline", "Patience", "Confidence", "Fear", "Greed", "Frustration", "Stress", "FOMO"];

function todayIso(): string {
  const d = new Date();
  const off = d.getTimezoneOffset();
  return new Date(d.getTime() - off * 60000).toISOString().slice(0, 10);
}

function shiftDate(iso: string, delta: number): string {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + delta);
  return d.toISOString().slice(0, 10);
}

export default function DailyRoutinesPage() {
  const qc = useQueryClient();
  const searchParams = useSearchParams();
  const { user, toast } = useAppStore();
  const defaultCcy = user?.preferences?.base_currency || "USD";

  const [day, setDay] = useState(searchParams.get("date") || todayIso());
  const [accountId, setAccountId] = useState("");
  const initialTab = searchParams.get("tab");
  const [tab, setTab] = useState<"start" | "report" | "eod">(
    initialTab === "report" || initialTab === "eod" ? initialTab : "start"
  );

  // Start My Day state
  const [marketOutlook, setMarketOutlook] = useState("");
  const [watchlist, setWatchlist] = useState<string[]>([]);
  const [watchInput, setWatchInput] = useState("");
  const [tradingPlan, setTradingPlan] = useState("");
  const [maxDailyLoss, setMaxDailyLoss] = useState("");
  const [maxTradesLimit, setMaxTradesLimit] = useState("");
  const [riskPerTrade, setRiskPerTrade] = useState("");
  const [readiness, setReadiness] = useState(7);
  const [readinessMood, setReadinessMood] = useState("Focused");
  const [checklist, setChecklist] = useState<{ text: string; done: boolean }[]>([
    { text: "Checked economic calendar & news", done: false },
    { text: "Marked key HTF support/resistance", done: false },
    { text: "Verified max daily loss & size", done: false },
  ]);
  const [newCheckItem, setNewCheckItem] = useState("");

  // Report Card state
  const [reportTemplateId, setReportTemplateId] = useState("");
  const [disciplineScore, setDisciplineScore] = useState("");
  const [lessonsLearned, setLessonsLearned] = useState("");
  const [improvementGoals, setImprovementGoals] = useState("");

  // EOD Review state
  const [plannedVsActual, setPlannedVsActual] = useState("");
  const [eodMistakes, setEodMistakes] = useState<string[]>([]);
  const [customMistake, setCustomMistake] = useState("");
  const [eodEmotions, setEodEmotions] = useState<string[]>([]);
  const [adherenceNotes, setAdherenceNotes] = useState("");
  const [selfRating, setSelfRating] = useState(4);
  const [nextPrep, setNextPrep] = useState("");

  // Template versioning modal
  const [tplModalOpen, setTplModalOpen] = useState(false);
  const [tplName, setTplName] = useState("");
  const [tplType, setTplType] = useState("report_card");
  const [tplBody, setTplBody] = useState("");
  const [tplParentId, setTplParentId] = useState<string | null>(null);

  useEffect(() => {
    const p = searchParams.get("date");
    if (p && /^\d{4}-\d{2}-\d{2}$/.test(p)) setDay(p);
    const t = searchParams.get("tab");
    if (t === "start" || t === "report" || t === "eod") setTab(t);
  }, [searchParams]);

  const { data: accounts = [] } = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiFetch("/api/v1/accounts"),
  });

  const qs = buildQuery({ account_id: accountId });
  const { data, isLoading } = useQuery({
    queryKey: ["daily-routine", day, qs],
    queryFn: () => apiFetch(`/api/v1/routines/daily/${day}${qs}`),
  });

  const { data: templates = [] } = useQuery({
    queryKey: ["versioned-templates"],
    queryFn: () => apiFetch("/api/v1/routines/templates"),
  });

  useEffect(() => {
    if (!data?.routine) return;
    const smd = data.routine.start_my_day;
    setMarketOutlook(smd.market_outlook || "");
    setWatchlist(smd.watchlist_json || []);
    setTradingPlan(smd.trading_plan || "");
    setMaxDailyLoss(smd.max_daily_loss !== null ? String(smd.max_daily_loss) : "");
    setMaxTradesLimit(smd.max_trades_limit !== null ? String(smd.max_trades_limit) : "");
    setRiskPerTrade(smd.risk_per_trade_pct !== null ? String(smd.risk_per_trade_pct) : "");
    setReadiness(smd.emotional_readiness ?? 7);
    setReadinessMood(smd.readiness_mood || "Focused");
    setChecklist(
      smd.pre_market_checklist_json?.length
        ? smd.pre_market_checklist_json
        : [
            { text: "Checked economic calendar & news", done: false },
            { text: "Marked key HTF support/resistance", done: false },
            { text: "Verified max daily loss & size", done: false },
          ]
    );

    const rc = data.routine.report_card;
    setReportTemplateId(rc.report_template_id || "");
    setDisciplineScore(rc.discipline_score !== null ? String(rc.discipline_score) : "");
    setLessonsLearned(rc.lessons_learned || "");
    setImprovementGoals(rc.improvement_goals || "");

    const eod = data.routine.eod_review;
    setPlannedVsActual(eod.planned_vs_actual || "");
    setEodMistakes(eod.eod_mistakes_json || []);
    setEodEmotions(eod.eod_emotions_json || []);
    setAdherenceNotes(eod.playbook_adherence_notes || "");
    setSelfRating(eod.self_assessment_rating ?? 4);
    setNextPrep(eod.next_session_prep || "");
  }, [data]);

  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ["daily-routine", day] });
    qc.invalidateQueries({ queryKey: ["calendar"] });
    qc.invalidateQueries({ queryKey: ["progress-tracker"] });
    qc.invalidateQueries({ queryKey: ["progress-analytics"] });
  };

  const saveStartMut = useMutation({
    mutationFn: (markCompleted: boolean) =>
      apiFetch(`/api/v1/routines/daily/${day}/start`, {
        method: "PUT",
        body: JSON.stringify({
          market_outlook: marketOutlook,
          watchlist_json: watchlist,
          trading_plan: tradingPlan,
          max_daily_loss: maxDailyLoss !== "" ? Number(maxDailyLoss) : null,
          max_trades_limit: maxTradesLimit !== "" ? Number(maxTradesLimit) : null,
          risk_per_trade_pct: riskPerTrade !== "" ? Number(riskPerTrade) : null,
          emotional_readiness: readiness,
          readiness_mood: readinessMood,
          pre_market_checklist_json: checklist,
          mark_completed: markCompleted,
        }),
      }),
    onSuccess: () => {
      toast({ title: "Start My Day saved" });
      invalidateAll();
    },
    onError: (e: any) => toast({ title: "Save failed", description: e?.message, variant: "error" }),
  });

  const saveReportMut = useMutation({
    mutationFn: (markCompleted: boolean) =>
      apiFetch(`/api/v1/routines/daily/${day}/report-card`, {
        method: "PUT",
        body: JSON.stringify({
          report_template_id: reportTemplateId || null,
          discipline_score: disciplineScore !== "" ? Number(disciplineScore) : null,
          best_trade_id: data?.auto_metrics?.best_trade?.id || null,
          worst_trade_id: data?.auto_metrics?.worst_trade?.id || null,
          lessons_learned: lessonsLearned,
          improvement_goals: improvementGoals,
          report_card_json: {},
          mark_completed: markCompleted,
        }),
      }),
    onSuccess: () => {
      toast({ title: "Daily Report Card saved" });
      invalidateAll();
    },
    onError: (e: any) => toast({ title: "Save failed", description: e?.message, variant: "error" }),
  });

  const saveEodMut = useMutation({
    mutationFn: (markCompleted: boolean) =>
      apiFetch(`/api/v1/routines/daily/${day}/eod`, {
        method: "PUT",
        body: JSON.stringify({
          planned_vs_actual: plannedVsActual,
          eod_mistakes_json: eodMistakes,
          eod_emotions_json: eodEmotions,
          playbook_adherence_notes: adherenceNotes,
          self_assessment_rating: selfRating,
          next_session_prep: nextPrep,
          mark_completed: markCompleted,
        }),
      }),
    onSuccess: () => {
      toast({ title: "End-of-Day Review saved" });
      invalidateAll();
    },
    onError: (e: any) => toast({ title: "Save failed", description: e?.message, variant: "error" }),
  });

  const saveTplMut = useMutation({
    mutationFn: () => {
      const payload = {
        name: tplName.trim(),
        template_type: tplType,
        content_markdown: tplBody,
        sections_json: [],
        is_default: false,
      };
      if (tplParentId) {
        return apiFetch(`/api/v1/routines/templates/${tplParentId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
      }
      return apiFetch("/api/v1/routines/templates", {
        method: "POST",
        body: JSON.stringify(payload),
      });
    },
    onSuccess: (res: any) => {
      toast({ title: tplParentId ? `Saved version v${res.version}` : "Template created" });
      setTplModalOpen(false);
      setReportTemplateId(res.id);
      qc.invalidateQueries({ queryKey: ["versioned-templates"] });
    },
  });

  const auto = data?.auto_metrics;
  const ccy = data?.reporting_currency || defaultCcy;
  const rState = data?.routine;

  const toggleChip = (list: string[], setList: (v: string[]) => void, item: string) => {
    setList(list.includes(item) ? list.filter((x) => x !== item) : [...list, item]);
  };

  return (
    <div className="space-y-4 pb-20">
      {/* Header */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Daily Rituals &amp; Report Card</h1>
          <p className="text-xs text-muted">
            Start My Day preparation, auto-populated Daily Report Card from real trades, and End-of-Day Review.
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <Select value={accountId} onChange={(e) => setAccountId(e.target.value)} className="h-8 text-xs w-[180px]">
            <option value="">All Accounts</option>
            {accounts.map((a: any) => (
              <option key={a.id} value={a.id}>{a.name} ({a.currency})</option>
            ))}
          </Select>
          <Button variant="outline" size="icon" className="h-8 w-8" onClick={() => setDay(shiftDate(day, -1))}>
            <ChevronLeft className="h-4 w-4" />
          </Button>
          <Input type="date" value={day} onChange={(e) => setDay(e.target.value)} className="h-8 text-xs w-[145px]" />
          <Button variant="outline" size="icon" className="h-8 w-8" onClick={() => setDay(shiftDate(day, 1))}>
            <ChevronRight className="h-4 w-4" />
          </Button>
          <Button variant="secondary" size="sm" onClick={() => setDay(todayIso())}>Today</Button>
        </div>
      </div>

      {/* Tab Bar */}
      <div className="flex items-center gap-2 flex-wrap border-b border-border pb-2">
        {[
          { id: "start", label: "Start My Day", icon: Sunrise, done: Boolean(rState?.start_my_day?.completed_at), activeCls: "text-cyan-600 dark:text-cyan-400 border-cyan-500" },
          { id: "report", label: "Daily Report Card", icon: FileBarChart2, done: Boolean(rState?.report_card?.completed_at), activeCls: "text-amber-600 dark:text-amber-400 border-amber-500" },
          { id: "eod", label: "End-of-Day Review", icon: Moon, done: Boolean(rState?.eod_review?.completed_at), activeCls: "text-fuchsia-600 dark:text-fuchsia-400 border-fuchsia-500" },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id as any)}
            className={cn(
              "px-3.5 py-2 rounded-lg border text-xs font-semibold inline-flex items-center gap-2 transition-all",
              tab === t.id ? cn("bg-surface", t.activeCls) : "border-transparent text-muted hover:text-foreground hover:bg-surface"
            )}
          >
            <t.icon className="h-3.5 w-3.5" />
            {t.label}
            {t.done && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />}
          </button>
        ))}
        <Link href={`/journal?date=${day}`} className="ml-auto text-xs text-accent hover:underline">
          Open Legacy Daily Journal →
        </Link>
      </div>

      {/* Auto Breach Warning Banners */}
      {auto?.max_daily_loss_breached && (
        <div className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-2.5 text-xs flex items-center gap-2 text-red-400">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span><strong>Risk Alert:</strong> Realized net P&amp;L ({formatCurrency(auto.net_pnl, ccy, true)}) breached your planned max daily loss limit.</span>
        </div>
      )}
      {auto?.max_trades_limit_breached && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-2.5 text-xs flex items-center gap-2 text-amber-400">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span><strong>Overtrading Alert:</strong> {auto.trade_count} trades logged exceeds your planned daily trade limit.</span>
        </div>
      )}

      {isLoading ? (
        <Card className="p-8 text-center text-xs text-muted">Loading routine &amp; real trade metrics…</Card>
      ) : tab === "start" ? (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <Card className="lg:col-span-7">
            <CardHeader><CardTitle>Pre-Market Preparation &amp; Trading Plan</CardTitle></CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div>
                <Label>Market Outlook &amp; Bias</Label>
                <Textarea
                  rows={3}
                  value={marketOutlook}
                  onChange={(e) => setMarketOutlook(e.target.value)}
                  placeholder="Key macro catalysts, higher-timeframe trend, directional bias…"
                />
              </div>
              <div>
                <Label>Watchlist</Label>
                <div className="flex gap-2 mt-1">
                  <Input
                    value={watchInput}
                    onChange={(e) => setWatchInput(e.target.value)}
                    placeholder="Add symbol (e.g., XAUUSD, EURUSD, NVDA)"
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && watchInput.trim()) {
                        e.preventDefault();
                        const s = watchInput.trim().toUpperCase();
                        if (!watchlist.includes(s)) setWatchlist([...watchlist, s]);
                        setWatchInput("");
                      }
                    }}
                  />
                  <Button
                    variant="outline"
                    onClick={() => {
                      const s = watchInput.trim().toUpperCase();
                      if (s && !watchlist.includes(s)) setWatchlist([...watchlist, s]);
                      setWatchInput("");
                    }}
                  >
                    <Plus className="h-3.5 w-3.5" /> Add
                  </Button>
                </div>
                <div className="flex flex-wrap gap-1.5 mt-2">
                  {watchlist.map((sym) => (
                    <Badge key={sym} variant="outline" className="inline-flex items-center gap-1 font-mono">
                      {sym}
                      <button onClick={() => setWatchlist(watchlist.filter((x) => x !== sym))}>
                        <X className="h-3 w-3" />
                      </button>
                    </Badge>
                  ))}
                </div>
              </div>
              <div>
                <Label>Session Trading Plan (A+ Setups Only)</Label>
                <Textarea
                  rows={4}
                  value={tradingPlan}
                  onChange={(e) => setTradingPlan(e.target.value)}
                  placeholder="Exact setups to hunt, invalidation levels, no-trade zones…"
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <Label>Max Daily Loss ({ccy})</Label>
                  <Input type="number" value={maxDailyLoss} onChange={(e) => setMaxDailyLoss(e.target.value)} placeholder="e.g., 250" />
                </div>
                <div>
                  <Label>Max Trades Limit</Label>
                  <Input type="number" min={1} value={maxTradesLimit} onChange={(e) => setMaxTradesLimit(e.target.value)} placeholder="e.g., 3" />
                </div>
                <div>
                  <Label>Risk Per Trade (%)</Label>
                  <Input type="number" step="0.1" value={riskPerTrade} onChange={(e) => setRiskPerTrade(e.target.value)} placeholder="e.g., 1.0" />
                </div>
              </div>
            </CardContent>
          </Card>

          <Card className="lg:col-span-5">
            <CardHeader><CardTitle>Readiness &amp; Pre-Market Checklist</CardTitle></CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div>
                <div className="flex items-center justify-between">
                  <Label>Emotional Readiness</Label>
                  <span className="font-mono font-bold text-cyan-400">{readiness}/10</span>
                </div>
                <input
                  type="range"
                  min={1}
                  max={10}
                  value={readiness}
                  onChange={(e) => setReadiness(Number(e.target.value))}
                  className="w-full accent-indigo-500 mt-1"
                />
              </div>
              <div>
                <Label>Current Mood</Label>
                <div className="flex flex-wrap gap-1.5 mt-1">
                  {MOOD_PRESETS.map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setReadinessMood(m)}
                      className={cn(
                        "px-2.5 py-1 rounded-full border text-[11px] transition-colors",
                        readinessMood === m ? "bg-indigo-500/20 border-indigo-400 text-indigo-700 dark:text-indigo-300" : "border-border text-muted hover:text-foreground"
                      )}
                    >
                      {m}
                    </button>
                  ))}
                </div>
              </div>
              <div className="space-y-2 pt-2 border-t border-border">
                <Label>Custom Checklist</Label>
                {checklist.map((item, i) => (
                  <div key={i} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={item.done}
                      onChange={(e) => {
                        const next = [...checklist];
                        next[i] = { ...next[i], done: e.target.checked };
                        setChecklist(next);
                      }}
                      className="accent-emerald-500 h-4 w-4"
                    />
                    <span className={cn("flex-1", item.done && "line-through text-muted")}>{item.text}</span>
                    <button onClick={() => setChecklist(checklist.filter((_, idx) => idx !== i))} className="text-muted hover:text-loss">
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
                <div className="flex gap-2">
                  <Input
                    value={newCheckItem}
                    onChange={(e) => setNewCheckItem(e.target.value)}
                    placeholder="Add checklist item"
                    className="h-8 text-xs"
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && newCheckItem.trim()) {
                        e.preventDefault();
                        setChecklist([...checklist, { text: newCheckItem.trim(), done: false }]);
                        setNewCheckItem("");
                      }
                    }}
                  />
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      if (newCheckItem.trim()) {
                        setChecklist([...checklist, { text: newCheckItem.trim(), done: false }]);
                        setNewCheckItem("");
                      }
                    }}
                  >
                    Add
                  </Button>
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-3 border-t border-border">
                <Button variant="outline" size="sm" onClick={() => saveStartMut.mutate(false)}>Save Draft</Button>
                <Button size="sm" onClick={() => saveStartMut.mutate(true)}>
                  <Save className="h-3.5 w-3.5" /> Complete Start My Day
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>
      ) : tab === "report" ? (
        <div className="space-y-4">
          {/* Auto-populated KPI strip from real persisted trades */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-7 gap-3">
            {[
              { l: "Net P&L", v: formatCurrency(auto?.net_pnl || 0, ccy, true), cls: pnlClass(auto?.net_pnl) },
              { l: "Gross P&L", v: formatCurrency(auto?.gross_pnl || 0, ccy, true), cls: pnlClass(auto?.gross_pnl) },
              { l: "Trades (W/L)", v: `${auto?.trade_count || 0} (${auto?.wins || 0}/${auto?.losses || 0})${auto?.partial_trades ? ` · ${auto.partial_trades}p` : ""}` },
              { l: "Win Rate", v: `${auto?.win_rate || 0}%` },
              { l: "Comm. & Fees", v: formatCurrency(auto?.commissions_and_fees || 0, ccy) },
              { l: "Swap", v: formatCurrency(auto?.swap_charges || 0, ccy, true), cls: pnlClass(auto?.swap_charges) },
              { l: "Rule Adherence", v: auto?.rule_adherence_pct !== null && auto?.rule_adherence_pct !== undefined ? `${auto.rule_adherence_pct}%` : "—" },
            ].map((k) => (
              <Card key={k.l} className="p-3">
                <div className="text-[10px] text-muted">{k.l}</div>
                <div className={cn("text-sm font-bold font-mono mt-1", k.cls)}>{k.v}</div>
              </Card>
            ))}
          </div>
          {auto && auto.closed_trades > 0 && (
            <div className="flex items-center gap-2 text-[11px] text-muted">
              <Badge variant={auto.pnl_reconciled ? "outline" : "warn"} className={auto.pnl_reconciled ? "text-emerald-600 dark:text-emerald-400 border-emerald-500/40" : ""}>
                {auto.pnl_reconciled ? "Reconciled: Gross - Costs + Swap = Net" : `Reconciliation Δ ${formatCurrency(auto.pnl_reconciliation_diff, ccy, true)}`}
              </Badge>
            </div>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <Card className="lg:col-span-5">
              <CardHeader><CardTitle>Auto-Detected Trade Highlights</CardTitle></CardHeader>
              <CardContent className="space-y-3 text-xs">
                <div className="flex items-center justify-between text-[11px] text-muted">
                  <span className="inline-flex items-center gap-1"><Clock className="h-3.5 w-3.5" /> Total Duration</span>
                  <span className="font-mono text-foreground">{formatDuration(auto?.total_duration_seconds)}</span>
                </div>
                <div className="flex items-center justify-between text-[11px] text-muted">
                  <span>Avg Hold Time</span>
                  <span className="font-mono text-foreground">{formatDuration(auto?.avg_duration_seconds)}</span>
                </div>

                {auto?.best_trade ? (
                  <Link href={`/trades/${auto.best_trade.id}`} className="block rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3 hover:border-emerald-400">
                    <div className="flex items-center justify-between">
                      <span className="inline-flex items-center gap-1 text-emerald-400 font-semibold">
                        <TrendingUp className="h-3.5 w-3.5" /> Best Trade: {auto.best_trade.symbol}
                      </span>
                      <span className="font-mono font-bold text-profit">{formatCurrency(auto.best_trade.net_pnl, ccy, true)}</span>
                    </div>
                    <div className="text-[10px] text-muted mt-1 capitalize">{auto.best_trade.direction} · qty {auto.best_trade.quantity}</div>
                  </Link>
                ) : (
                  <div className="rounded-xl border border-border p-3 text-muted text-center">No closed trades recorded on {day}.</div>
                )}

                {auto?.worst_trade && (
                  <Link href={`/trades/${auto.worst_trade.id}`} className="block rounded-xl border border-red-500/30 bg-red-500/5 p-3 hover:border-red-400">
                    <div className="flex items-center justify-between">
                      <span className="inline-flex items-center gap-1 text-red-400 font-semibold">
                        <TrendingDown className="h-3.5 w-3.5" /> Worst Trade: {auto.worst_trade.symbol}
                      </span>
                      <span className="font-mono font-bold text-loss">{formatCurrency(auto.worst_trade.net_pnl, ccy, true)}</span>
                    </div>
                    <div className="text-[10px] text-muted mt-1 capitalize">{auto.worst_trade.direction} · qty {auto.worst_trade.quantity}</div>
                  </Link>
                )}
                <p className="text-[10px] text-muted pt-1">
                  All figures above are computed directly from persisted trades in {data?.timezone}.
                </p>
              </CardContent>
            </Card>

            <Card className="lg:col-span-7">
              <CardHeader>
                <CardTitle>Report Card Assessment</CardTitle>
                <div className="flex items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      const existing = templates.find((t: any) => t.id === reportTemplateId);
                      setTplParentId(existing ? existing.id : null);
                      setTplName(existing ? existing.name : "Standard Report Card");
                      setTplType("report_card");
                      setTplBody(existing?.content_markdown || "## Daily Review\n- Execution quality:\n- Key lesson:");
                      setTplModalOpen(true);
                    }}
                  >
                    <Copy className="h-3 w-3" /> {reportTemplateId ? "New Version" : "New Template"}
                  </Button>
                </div>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <Label>Report-Card Template (Versioned)</Label>
                    <Select value={reportTemplateId} onChange={(e) => setReportTemplateId(e.target.value)}>
                      <option value="">Default Built-In</option>
                      {templates.map((t: any) => (
                        <option key={t.id} value={t.id}>
                          {t.name} (v{t.version} · {t.template_type})
                        </option>
                      ))}
                    </Select>
                  </div>
                  <div>
                    <Label>Discipline Score (0–100)</Label>
                    <Input
                      type="number"
                      min={0}
                      max={100}
                      value={disciplineScore}
                      onChange={(e) => setDisciplineScore(e.target.value)}
                      placeholder="Auto-computed if blank"
                    />
                  </div>
                </div>
                <div>
                  <Label>Lessons Learned</Label>
                  <Textarea
                    rows={3}
                    value={lessonsLearned}
                    onChange={(e) => setLessonsLearned(e.target.value)}
                    placeholder="What worked today? What mistake cost the most?"
                  />
                </div>
                <div>
                  <Label>Improvement Goals for Tomorrow</Label>
                  <Textarea
                    rows={3}
                    value={improvementGoals}
                    onChange={(e) => setImprovementGoals(e.target.value)}
                    placeholder="Concrete, measurable behaviors to execute next session…"
                  />
                </div>
                <div className="flex justify-end gap-2 pt-2 border-t border-border">
                  <Button variant="outline" size="sm" onClick={() => saveReportMut.mutate(false)}>Save Draft</Button>
                  <Button size="sm" onClick={() => saveReportMut.mutate(true)}>
                    <Save className="h-3.5 w-3.5" /> Complete Report Card
                  </Button>
                </div>
              </CardContent>
            </Card>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <Card className="lg:col-span-7">
            <CardHeader><CardTitle>End-of-Day Reflection</CardTitle></CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div>
                <Label>Planned vs Actual Execution</Label>
                <Textarea
                  rows={3}
                  value={plannedVsActual}
                  onChange={(e) => setPlannedVsActual(e.target.value)}
                  placeholder="Did you wait for your planned levels and honor risk limits?"
                />
              </div>
              <div>
                <Label>Playbook Adherence Notes</Label>
                <Textarea
                  rows={3}
                  value={adherenceNotes}
                  onChange={(e) => setAdherenceNotes(e.target.value)}
                  placeholder="Which rules did you follow strictly or bend?"
                />
              </div>
              <div>
                <Label>Preparation Notes for Next Session</Label>
                <Textarea
                  rows={3}
                  value={nextPrep}
                  onChange={(e) => setNextPrep(e.target.value)}
                  placeholder="Key setups to watch, adjustments to sizing or routine…"
                />
              </div>
            </CardContent>
          </Card>

          <Card className="lg:col-span-5">
            <CardHeader><CardTitle>Mistakes, Emotions &amp; Rating</CardTitle></CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div>
                <Label>Self-Assessment Rating (1–5)</Label>
                <div className="flex items-center gap-1.5 mt-1">
                  {[1, 2, 3, 4, 5].map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => setSelfRating(n)}
                      className="p-1"
                    >
                      <Star className={cn("h-5 w-5", n <= selfRating ? "fill-amber-400 text-amber-400" : "text-muted")} />
                    </button>
                  ))}
                  <span className="ml-2 font-mono text-muted">{selfRating}/5</span>
                </div>
              </div>
              <div>
                <Label>Mistakes Made</Label>
                <div className="flex flex-wrap gap-1.5 mt-1">
                  {MISTAKE_PRESETS.map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => toggleChip(eodMistakes, setEodMistakes, m)}
                      className={cn(
                        "px-2.5 py-1 rounded-full border text-[11px]",
                        eodMistakes.includes(m) ? "bg-red-500/20 border-red-400 text-red-700 dark:text-red-300" : "border-border text-muted hover:text-foreground"
                      )}
                    >
                      {m}
                    </button>
                  ))}
                </div>
                <div className="flex gap-2 mt-2">
                  <Input
                    value={customMistake}
                    onChange={(e) => setCustomMistake(e.target.value)}
                    placeholder="Add custom mistake"
                    className="h-8 text-xs"
                  />
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      const v = customMistake.trim();
                      if (v && !eodMistakes.includes(v)) setEodMistakes([...eodMistakes, v]);
                      setCustomMistake("");
                    }}
                  >
                    Add
                  </Button>
                </div>
              </div>
              <div>
                <Label>Emotions Observed</Label>
                <div className="flex flex-wrap gap-1.5 mt-1">
                  {EMOTION_PRESETS.map((em) => (
                    <button
                      key={em}
                      type="button"
                      onClick={() => toggleChip(eodEmotions, setEodEmotions, em)}
                      className={cn(
                        "px-2.5 py-1 rounded-full border text-[11px]",
                        eodEmotions.includes(em) ? "bg-fuchsia-500/20 border-fuchsia-400 text-fuchsia-700 dark:text-fuchsia-300" : "border-border text-muted hover:text-foreground"
                      )}
                    >
                      {em}
                    </button>
                  ))}
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-3 border-t border-border">
                <Button variant="outline" size="sm" onClick={() => saveEodMut.mutate(false)}>Save Draft</Button>
                <Button size="sm" onClick={() => saveEodMut.mutate(true)}>
                  <Save className="h-3.5 w-3.5" /> Complete EOD Review
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {/* Template Versioning Modal */}
      <Modal
        open={tplModalOpen}
        onClose={() => setTplModalOpen(false)}
        title={tplParentId ? "Create New Template Version" : "Create Report-Card Template"}
      >
        <div className="space-y-3 text-xs">
          <div>
            <Label>Template Name</Label>
            <Input value={tplName} onChange={(e) => setTplName(e.target.value)} />
          </div>
          <div>
            <Label>Template Type</Label>
            <Select value={tplType} onChange={(e) => setTplType(e.target.value)}>
              <option value="report_card">Daily Report Card</option>
              <option value="pre_market">Start My Day / Pre-Market</option>
              <option value="eod">End-of-Day Review</option>
              <option value="daily">Daily Journal</option>
              <option value="weekly">Weekly Review</option>
              <option value="monthly">Monthly Review</option>
              <option value="note">Notebook Note</option>
            </Select>
          </div>
          <div>
            <Label>Markdown Body</Label>
            <Textarea rows={6} value={tplBody} onChange={(e) => setTplBody(e.target.value)} className="font-mono text-xs" />
          </div>
          <p className="text-[10px] text-muted">
            Saving a new version preserves previous template snapshots so older report cards remain reproducible.
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setTplModalOpen(false)}>Cancel</Button>
            <Button onClick={() => tplName.trim() && saveTplMut.mutate()}>
              {tplParentId ? "Save New Version" : "Create Template"}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

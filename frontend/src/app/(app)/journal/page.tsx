"use client";

import React, { useEffect, useState, Suspense } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Save, ChevronLeft, ChevronRight, FileText } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Label, Select, Textarea } from "@/components/ui/primitives";
import { cn, formatCurrency, pnlClass } from "@/lib/utils";

const MOODS = ["focused", "calm", "confident", "neutral", "anxious", "frustrated", "tilted"];

function JournalInner() {
  const sp = useSearchParams();
  const qc = useQueryClient();
  const { user, toast } = useAppStore();
  const currency = user?.preferences?.base_currency || "USD";
  const todayStr = new Date().toISOString().slice(0, 10);
  const [day, setDay] = useState(sp.get("date") || todayStr);

  const { data } = useQuery({
    queryKey: ["daily-journal", day],
    queryFn: () => apiFetch(`/api/v1/journal/daily/${day}`),
  });

  const { data: templates = [] } = useQuery({
    queryKey: ["journal-templates"],
    queryFn: () => apiFetch("/api/v1/journal/templates"),
  });

  const [prePlan, setPrePlan] = useState("");
  const [goals, setGoals] = useState("");
  const [postReview, setPostReview] = useState("");
  const [lessons, setLessons] = useState("");
  const [mood, setMood] = useState("focused");
  const [adherence, setAdherence] = useState(80);
  const [content, setContent] = useState("");
  const [savedAt, setSavedAt] = useState("");

  useEffect(() => {
    const e = data?.entry;
    setPrePlan(e?.pre_market_plan || "");
    setGoals(e?.daily_goals || "");
    setPostReview(e?.post_market_review || "");
    setLessons(e?.lessons_learned || "");
    setMood(e?.mood || "focused");
    setAdherence(e?.adherence_score ?? 80);
    setContent(e?.content || "");
    setSavedAt(e?.updated_at ? new Date(e.updated_at).toLocaleTimeString() : "");
  }, [data, day]);

  const saveMut = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/journal/daily/${day}`, {
        method: "PUT",
        body: JSON.stringify({
          pre_market_plan: prePlan,
          daily_goals: goals,
          post_market_review: postReview,
          lessons_learned: lessons,
          mood,
          adherence_score: Number(adherence),
          content,
        }),
      }),
    onSuccess: (res: any) => {
      setSavedAt(new Date(res.updated_at).toLocaleTimeString());
      toast({ title: "Daily journal saved" });
      qc.invalidateQueries({ queryKey: ["calendar"] });
    },
  });

  const shiftDay = (delta: number) => {
    const d = new Date(`${day}T12:00:00Z`);
    d.setUTCDate(d.getUTCDate() + delta);
    setDay(d.toISOString().slice(0, 10));
  };

  const applyTemplate = (tplId: string) => {
    const t = templates.find((x: any) => x.id === tplId);
    if (t) setContent(t.content_markdown);
  };

  const s = data?.summary;

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Daily Trading Journal</h1>
          <p className="text-xs text-muted">
            {savedAt ? `Last saved at ${savedAt}` : "Document your pre-market plan, emotions, and post-market review."}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="icon" onClick={() => shiftDay(-1)}><ChevronLeft className="h-4 w-4" /></Button>
          <Input type="date" value={day} onChange={(e) => setDay(e.target.value)} className="w-40 h-8 text-xs" />
          <Button variant="outline" size="icon" onClick={() => shiftDay(1)}><ChevronRight className="h-4 w-4" /></Button>
          <Button size="sm" onClick={() => saveMut.mutate()} disabled={saveMut.isPending}>
            <Save className="h-3.5 w-3.5" /> Save Entry
          </Button>
        </div>
      </div>

      {s && (
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
          {[
            { l: "Net P&L", v: formatCurrency(s.net_pnl, currency, true), cls: pnlClass(s.net_pnl) },
            { l: "Gross P&L", v: formatCurrency(s.gross_pnl, currency, true), cls: pnlClass(s.gross_pnl) },
            { l: "Trades", v: `${s.total_trades} (${s.wins}W / ${s.losses}L)` },
            { l: "Win Rate", v: `${s.win_rate}%` },
            { l: "Commissions & Fees", v: formatCurrency(s.total_costs, currency) },
          ].map((k) => (
            <Card key={k.l} className="p-3">
              <div className="text-[11px] text-muted">{k.l}</div>
              <div className={cn("text-sm font-mono font-bold mt-1", k.cls)}>{k.v}</div>
            </Card>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>Journal Entry — {day}</CardTitle>
              <Select onChange={(e) => e.target.value && applyTemplate(e.target.value)} defaultValue="" className="w-48 h-7 text-[11px]">
                <option value="">Apply Template…</option>
                {templates.map((t: any) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </Select>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label>Mood / Mindset</Label>
                  <Select value={mood} onChange={(e) => setMood(e.target.value)}>
                    {MOODS.map((m) => <option key={m} value={m} className="capitalize">{m}</option>)}
                  </Select>
                </div>
                <div>
                  <Label>Strategy Adherence ({adherence}%)</Label>
                  <Input type="range" min={0} max={100} value={adherence} onChange={(e) => setAdherence(Number(e.target.value))} className="h-9" />
                </div>
              </div>
              <div>
                <Label>Pre-Market Trading Plan</Label>
                <Textarea rows={3} value={prePlan} onChange={(e) => setPrePlan(e.target.value)} placeholder="Key levels, catalysts, bias, scenarios…" />
              </div>
              <div>
                <Label>Daily Goals</Label>
                <Textarea rows={2} value={goals} onChange={(e) => setGoals(e.target.value)} placeholder="Max risk, max trades, focus rule…" />
              </div>
              <div>
                <Label>Post-Market Review</Label>
                <Textarea rows={3} value={postReview} onChange={(e) => setPostReview(e.target.value)} placeholder="Did you follow your plan? What stood out?" />
              </div>
              <div>
                <Label>Lessons Learned</Label>
                <Textarea rows={2} value={lessons} onChange={(e) => setLessons(e.target.value)} placeholder="One concrete adjustment for tomorrow…" />
              </div>
              <div>
                <Label>Freeform Notes (Markdown)</Label>
                <Textarea rows={4} value={content} onChange={(e) => setContent(e.target.value)} placeholder="Additional observations, checklists, or pasted template content…" className="font-mono text-xs" />
              </div>
            </CardContent>
          </Card>
        </div>

        {/* Trades of the day */}
        <Card>
          <CardHeader><CardTitle>Trades on {day}</CardTitle></CardHeader>
          <CardContent className="space-y-2 text-xs">
            {(data?.trades || []).length === 0 ? (
              <div className="py-8 text-center text-muted">
                <FileText className="h-6 w-6 mx-auto mb-2 opacity-50" />
                No trades executed on this date.
              </div>
            ) : (
              data.trades.map((t: any) => (
                <Link
                  key={t.id}
                  href={`/trades/${t.id}`}
                  className="flex items-center justify-between rounded-lg border border-border p-2.5 hover:border-accent/50"
                >
                  <div>
                    <div className="font-semibold flex items-center gap-1.5">
                      {t.symbol}
                      <Badge variant={t.direction === "long" ? "profit" : "loss"}>{t.direction}</Badge>
                    </div>
                    <div className="text-[10px] text-muted mt-0.5">{t.entry_price} → {t.exit_price ?? "Open"} · Qty {t.quantity}</div>
                  </div>
                  <div className={cn("font-mono font-bold", pnlClass(t.net_pnl))}>
                    {formatCurrency(t.net_pnl, currency, true)}
                  </div>
                </Link>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

export default function DailyJournalPage() {
  return (
    <Suspense fallback={<div className="text-xs text-muted p-6">Loading journal…</div>}>
      <JournalInner />
    </Suspense>
  );
}

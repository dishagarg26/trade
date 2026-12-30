"use client";

import React, { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, Trophy, ShieldAlert } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Label, Modal, Select } from "@/components/ui/primitives";
import { TradeTargetPlanner } from "@/components/targets/TradeTargetPlanner";
import { cn, formatCurrency, pnlClass } from "@/lib/utils";

export default function GoalsPage() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);
  const [goalOpen, setGoalOpen] = useState(false);
  const [chOpen, setChOpen] = useState(false);
  const [gf, setGf] = useState({ title: "", metric: "net_pnl", target_value: "5000", period: "monthly" });
  const [cf, setCf] = useState({ name: "", starting_balance: "100000", profit_target: "8000", max_total_drawdown: "10000", max_daily_loss: "5000", min_trading_days: "5" });

  const { data } = useQuery({
    queryKey: ["goals"],
    queryFn: () => apiFetch("/api/v1/goals"),
  });

  const addGoalMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/goals/items", { method: "POST", body: JSON.stringify({ ...gf, target_value: Number(gf.target_value) }) }),
    onSuccess: () => { toast({ title: "Goal created" }); setGoalOpen(false); qc.invalidateQueries({ queryKey: ["goals"] }); },
  });
  const addChMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/goals/challenges", {
        method: "POST",
        body: JSON.stringify({
          ...cf,
          starting_balance: Number(cf.starting_balance),
          profit_target: Number(cf.profit_target),
          max_total_drawdown: Number(cf.max_total_drawdown),
          max_daily_loss: Number(cf.max_daily_loss),
          min_trading_days: Number(cf.min_trading_days),
        }),
      }),
    onSuccess: () => { toast({ title: "Challenge added" }); setChOpen(false); qc.invalidateQueries({ queryKey: ["goals"] }); },
  });

  const delGoal = (id: string) => apiFetch(`/api/v1/goals/items/${id}`, { method: "DELETE" }).then(() => qc.invalidateQueries({ queryKey: ["goals"] }));
  const delCh = (id: string) => apiFetch(`/api/v1/goals/challenges/${id}`, { method: "DELETE" }).then(() => qc.invalidateQueries({ queryKey: ["goals"] }));

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Goals &amp; Prop Challenges</h1>
          <p className="text-xs text-muted">Live progress &amp; drawdown rule monitoring synced to persisted trades.</p>
        </div>
        <div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={() => setGoalOpen(true)}><Plus className="h-3.5 w-3.5" /> New Goal</Button>
          <Button size="sm" onClick={() => setChOpen(true)}><Trophy className="h-3.5 w-3.5" /> New Challenge</Button>
        </div>
      </div>

      {/* Trade Target & Progress Planner */}
      <TradeTargetPlanner />

      {/* Challenges */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {(data?.challenges || []).map((c: any) => (
          <Card key={c.id}>
            <CardHeader>
              <div className="flex items-center gap-2">
                <CardTitle>{c.name}</CardTitle>
                <Badge variant={c.status === "passed" ? "profit" : c.status === "failed" ? "loss" : "accent"}>{c.status.replace("_", " ")}</Badge>
              </div>
              <button onClick={() => delCh(c.id)} className="text-muted hover:text-loss"><Trash2 className="h-4 w-4" /></button>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div>
                <div className="flex justify-between mb-1">
                  <span className="text-muted">Profit Target ({formatCurrency(c.profit_target)})</span>
                  <span className={cn("font-mono font-bold", pnlClass(c.current_pnl))}>{formatCurrency(c.current_pnl, "USD", true)} ({c.profit_progress_pct}%)</span>
                </div>
                <div className="h-2 rounded-full bg-elevated overflow-hidden">
                  <div className="h-full bg-profit transition-all" style={{ width: `${c.profit_progress_pct}%` }} />
                </div>
              </div>
              <div>
                <div className="flex justify-between mb-1">
                  <span className="text-muted">Max Drawdown Used ({formatCurrency(c.max_total_drawdown)})</span>
                  <span className={cn("font-mono", c.dd_breached ? "text-loss font-bold" : "")}>{formatCurrency(c.current_drawdown)} ({c.drawdown_used_pct}%)</span>
                </div>
                <div className="h-2 rounded-full bg-elevated overflow-hidden">
                  <div className={cn("h-full transition-all", c.dd_breached ? "bg-loss" : "bg-warn")} style={{ width: `${c.drawdown_used_pct}%` }} />
                </div>
              </div>
              <div className="flex items-center justify-between text-[11px] text-muted pt-1 border-t border-border">
                <span>Trading Days: {c.trading_days_completed} / {c.min_trading_days}</span>
                <span>Worst Day: {formatCurrency(-c.worst_day_loss)} / -{formatCurrency(c.max_daily_loss)}</span>
              </div>
              {(c.dd_breached || c.daily_breached) && (
                <div className="flex items-center gap-1.5 text-[11px] text-loss">
                  <ShieldAlert className="h-3.5 w-3.5" /> Rule violation detected!
                </div>
              )}
            </CardContent>
          </Card>
        ))}
      </div>

      {/* Goals */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {(data?.goals || []).map((g: any) => (
          <Card key={g.id} className="p-4 space-y-2.5 text-xs">
            <div className="flex items-center justify-between">
              <div className="font-semibold text-sm">{g.title}</div>
              <button onClick={() => delGoal(g.id)} className="text-muted hover:text-loss"><Trash2 className="h-3.5 w-3.5" /></button>
            </div>
            <div className="flex items-center justify-between text-[11px] text-muted">
              <span className="capitalize">{g.period} · {g.metric.replace("_", " ")}</span>
              <Badge variant={g.status === "achieved" ? "profit" : "outline"}>{g.status}</Badge>
            </div>
            <div className="h-2 rounded-full bg-elevated overflow-hidden">
              <div className="h-full bg-accent transition-all" style={{ width: `${g.progress_pct}%` }} />
            </div>
            <div className="flex justify-between font-mono text-[11px]">
              <span>{g.current_value}</span>
              <span className="text-muted">Target: {g.target_value} ({g.progress_pct}%)</span>
            </div>
          </Card>
        ))}
      </div>

      <Modal open={goalOpen} onClose={() => setGoalOpen(false)} title="Create Trading Goal">
        <div className="space-y-3 text-xs">
          <div><Label>Title</Label><Input value={gf.title} onChange={(e) => setGf({ ...gf, title: e.target.value })} placeholder="Hit 60% win rate" /></div>
          <div><Label>Metric</Label><Select value={gf.metric} onChange={(e) => setGf({ ...gf, metric: e.target.value })}><option value="net_pnl">Net P&amp;L</option><option value="win_rate">Win Rate (%)</option><option value="profit_factor">Profit Factor</option><option value="avg_r">Average R-Multiple</option><option value="adherence">Rule Adherence (%)</option><option value="trade_count">Trade Count</option></Select></div>
          <div><Label>Target Value</Label><Input type="number" step="any" value={gf.target_value} onChange={(e) => setGf({ ...gf, target_value: e.target.value })} /></div>
          <Button className="w-full" onClick={() => gf.title.trim() && addGoalMut.mutate()}>Save Goal</Button>
        </div>
      </Modal>

      <Modal open={chOpen} onClose={() => setChOpen(false)} title="Add Prop Firm Challenge">
        <div className="space-y-3 text-xs">
          <div><Label>Challenge Name</Label><Input value={cf.name} onChange={(e) => setCf({ ...cf, name: e.target.value })} placeholder="$100K Eval Phase 1" /></div>
          <div className="grid grid-cols-2 gap-3">
            <div><Label>Starting Balance</Label><Input type="number" value={cf.starting_balance} onChange={(e) => setCf({ ...cf, starting_balance: e.target.value })} /></div>
            <div><Label>Profit Target</Label><Input type="number" value={cf.profit_target} onChange={(e) => setCf({ ...cf, profit_target: e.target.value })} /></div>
            <div><Label>Max Total Drawdown</Label><Input type="number" value={cf.max_total_drawdown} onChange={(e) => setCf({ ...cf, max_total_drawdown: e.target.value })} /></div>
            <div><Label>Max Daily Loss</Label><Input type="number" value={cf.max_daily_loss} onChange={(e) => setCf({ ...cf, max_daily_loss: e.target.value })} /></div>
          </div>
          <Button className="w-full" onClick={() => cf.name.trim() && addChMut.mutate()}>Create Challenge</Button>
        </div>
      </Modal>
    </div>
  );
}

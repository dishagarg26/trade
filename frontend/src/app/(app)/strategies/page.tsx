"use client";

import React, { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { ResponsiveContainer, AreaChart, Area, BarChart, Bar, XAxis, YAxis, CartesianGrid, Cell, Tooltip } from "recharts";
import { Plus, Trash2, CheckCircle2, AlertTriangle } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Label, Modal, Textarea } from "@/components/ui/primitives";
import { cn, formatCurrency, pnlClass } from "@/lib/utils";

export default function StrategiesPage() {
  const qc = useQueryClient();
  const { user, toast } = useAppStore();
  const currency = user?.preferences?.base_currency || "USD";
  const [open, setOpen] = useState(false);

  const [form, setForm] = useState({
    name: "",
    description: "",
    market_conditions: "",
    entry_criteria: "",
    exit_criteria: "",
    stop_loss_rules: "",
    target_rules: "",
    risk_management_rules: "",
    color: "#4F6EF7",
    rulesText: "Wait for volume confirmation\nRespect max 1% risk per trade",
  });

  const { data: strategies = [] } = useQuery({
    queryKey: ["strategies"],
    queryFn: () => apiFetch("/api/v1/strategies"),
  });

  const { data: comparison } = useQuery({
    queryKey: ["strategies-comparison"],
    queryFn: () => apiFetch("/api/v1/strategies/comparison"),
  });

  const createMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/strategies", {
        method: "POST",
        body: JSON.stringify({
          name: form.name,
          description: form.description,
          market_conditions: form.market_conditions,
          entry_criteria: form.entry_criteria,
          exit_criteria: form.exit_criteria,
          stop_loss_rules: form.stop_loss_rules,
          target_rules: form.target_rules,
          risk_management_rules: form.risk_management_rules,
          color: form.color,
          rules: form.rulesText
            .split("\n")
            .map((t) => t.trim())
            .filter(Boolean)
            .map((title, i) => ({ category: "entry", title, sort_order: i })),
        }),
      }),
    onSuccess: () => {
      toast({ title: "Playbook created" });
      setOpen(false);
      qc.invalidateQueries({ queryKey: ["strategies"] });
      qc.invalidateQueries({ queryKey: ["strategies-comparison"] });
    },
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/strategies/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      toast({ title: "Strategy deleted" });
      qc.invalidateQueries({ queryKey: ["strategies"] });
      qc.invalidateQueries({ queryKey: ["strategies-comparison"] });
    },
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Strategies &amp; Playbooks</h1>
          <p className="text-xs text-muted">Define repeatable rules, compare edge metrics, and audit historical violations.</p>
        </div>
        <Button size="sm" className="whitespace-nowrap shrink-0" onClick={() => setOpen(true)}>
          <Plus className="h-3.5 w-3.5" /> New Playbook
        </Button>
      </div>

      {comparison?.strategies?.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Setup Performance &amp; Adherence Comparison</CardTitle></CardHeader>
          <CardContent className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div className="lg:col-span-5 h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={comparison.strategies}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
                  <XAxis dataKey="name" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 10 }} />
                  <Tooltip formatter={(val: any) => formatCurrency(Number(val), currency, true)} />
                  <Bar dataKey="net_pnl" name="Net P&L" radius={[6, 6, 0, 0]}>
                    {comparison.strategies.map((entry: any) => (
                      <Cell key={entry.id} fill={entry.net_pnl >= 0 ? "#10B981" : "#EF4444"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="lg:col-span-7 overflow-x-auto text-xs">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-border text-[10px] text-muted">
                    <th className="py-1.5 pr-2">Playbook</th>
                    <th className="py-1.5 px-2 text-right">Trades</th>
                    <th className="py-1.5 px-2 text-right">WR</th>
                    <th className="py-1.5 px-2 text-right">Net P&amp;L</th>
                    <th className="py-1.5 px-2 text-right">PF</th>
                    <th className="py-1.5 px-2 text-right">Avg R</th>
                    <th className="py-1.5 pl-2 text-right">Adherence</th>
                  </tr>
                </thead>
                <tbody>
                  {comparison.strategies.map((row: any) => (
                    <tr key={row.id} className="border-b border-border">
                      <td className="py-1.5 pr-2 font-medium flex items-center gap-2">
                        <span className="h-2.5 w-2.5 rounded-full shrink-0" style={{ background: row.color }} />
                        <span className="truncate max-w-[140px]">{row.name}</span>
                      </td>
                      <td className="py-1.5 px-2 text-right font-mono">{row.closed_trades}</td>
                      <td className="py-1.5 px-2 text-right font-mono">{row.win_rate}%</td>
                      <td className={cn("py-1.5 px-2 text-right font-mono font-semibold", pnlClass(row.net_pnl))}>
                        {formatCurrency(row.net_pnl, currency, true)}
                      </td>
                      <td className="py-1.5 px-2 text-right font-mono">{row.profit_factor ?? "∞"}</td>
                      <td className="py-1.5 px-2 text-right font-mono">{row.avg_r_multiple ?? "—"}</td>
                      <td className="py-1.5 pl-2 text-right font-mono">
                        {row.adherence_pct !== null ? `${row.adherence_pct}%` : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {strategies.map((s: any) => (
          <Card key={s.id}>
            <CardHeader>
              <div className="flex items-center gap-2.5">
                <span className="h-3 w-3 rounded-full" style={{ background: s.color }} />
                <CardTitle>{s.name}</CardTitle>
              </div>
              <button onClick={() => deleteMut.mutate(s.id)} className="text-muted hover:text-loss">
                <Trash2 className="h-4 w-4" />
              </button>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              {s.description && <p className="text-muted">{s.description}</p>}

              <div className="grid grid-cols-4 gap-2 text-center">
                <div className="rounded-lg border border-border p-2">
                  <div className="text-[10px] text-muted">Net P&amp;L</div>
                  <div className={cn("font-mono font-bold mt-0.5", pnlClass(s.stats.net_pnl))}>
                    {formatCurrency(s.stats.net_pnl, currency, true)}
                  </div>
                </div>
                <div className="rounded-lg border border-border p-2">
                  <div className="text-[10px] text-muted">Win Rate</div>
                  <div className="font-mono font-bold mt-0.5">{s.stats.win_rate}%</div>
                </div>
                <div className="rounded-lg border border-border p-2">
                  <div className="text-[10px] text-muted">PF</div>
                  <div className="font-mono font-bold mt-0.5">{s.stats.profit_factor ?? "∞"}</div>
                </div>
                <div className="rounded-lg border border-border p-2">
                  <div className="text-[10px] text-muted">Adherence</div>
                  <div className="font-mono font-bold mt-0.5">{s.stats.adherence_pct !== null ? `${s.stats.adherence_pct}%` : "—"}</div>
                </div>
              </div>

              {s.stats.equity_curve?.length > 1 && (
                <div className="h-24">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={s.stats.equity_curve}>
                      <Tooltip />
                      <Area type="monotone" dataKey="cumulative_pnl" stroke={s.color} fill={s.color} fillOpacity={0.18} />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}

              <div className="space-y-1.5 pt-2 border-t border-border">
                <div className="text-[11px] font-semibold text-muted">Rule Checklist ({s.rules.length})</div>
                {s.rules.map((r: any) => (
                  <div key={r.id} className="flex items-center justify-between text-[11px]">
                    <span className="truncate">{r.title}</span>
                    <div className="flex items-center gap-2 font-mono shrink-0">
                      <span className="text-profit inline-flex items-center gap-0.5"><CheckCircle2 className="h-3 w-3" /> {r.followed_count}</span>
                      <span className="text-loss inline-flex items-center gap-0.5"><AlertTriangle className="h-3 w-3" /> {r.violated_count}</span>
                    </div>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        ))}
      </div>

      <Modal open={open} onClose={() => setOpen(false)} title="Create Strategy / Playbook" wide>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <div><Label>Playbook Name</Label><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Opening Range Breakout" /></div>
          <div><Label>Accent Color</Label><Input type="color" value={form.color} onChange={(e) => setForm({ ...form, color: e.target.value })} className="p-1" /></div>
          <div className="sm:col-span-2"><Label>Description</Label><Textarea rows={2} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></div>
          <div><Label>Market Conditions</Label><Textarea rows={2} value={form.market_conditions} onChange={(e) => setForm({ ...form, market_conditions: e.target.value })} /></div>
          <div><Label>Entry Criteria</Label><Textarea rows={2} value={form.entry_criteria} onChange={(e) => setForm({ ...form, entry_criteria: e.target.value })} /></div>
          <div><Label>Stop-Loss Rules</Label><Textarea rows={2} value={form.stop_loss_rules} onChange={(e) => setForm({ ...form, stop_loss_rules: e.target.value })} /></div>
          <div><Label>Target / Exit Rules</Label><Textarea rows={2} value={form.target_rules} onChange={(e) => setForm({ ...form, target_rules: e.target.value })} /></div>
          <div className="sm:col-span-2">
            <Label>Checklist Rules (one per line)</Label>
            <Textarea rows={4} value={form.rulesText} onChange={(e) => setForm({ ...form, rulesText: e.target.value })} />
          </div>
          <div className="sm:col-span-2 flex justify-end gap-2 pt-2">
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={() => form.name.trim() && createMut.mutate()}>Create Playbook</Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

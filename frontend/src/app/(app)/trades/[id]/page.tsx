"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  PlayCircle,
  Save,
  Trash2,
  Plus,
  Upload,
  Split,
  CheckCircle2,
  XCircle,
} from "lucide-react";
import { apiFetch, API_BASE } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { CandlestickChart } from "@/components/charts/CandlestickChart";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Select,
  Textarea,
} from "@/components/ui/primitives";
import { cn, formatCurrency, formatDateTime, formatDuration, pnlClass } from "@/lib/utils";

const EMOTIONS = ["disciplined", "confident", "calm", "anxious", "fomo", "revenge", "fear", "greed", "impulsive"];
const MISTAKES = ["FOMO Entry", "Moved Stop", "Overtrading", "Early Exit", "Late Entry", "Oversized"];

export default function TradeDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const qc = useQueryClient();
  const { user, toast } = useAppStore();
  const currency = user?.preferences?.base_currency || "USD";

  const { data: trade, isLoading } = useQuery({
    queryKey: ["trade", id],
    queryFn: () => apiFetch(`/api/v1/trades/${id}`),
  });

  const { data: replay } = useQuery({
    queryKey: ["trade-replay", id],
    queryFn: () => apiFetch(`/api/v1/replay/trade/${id}?timeframe=15m&indicators=ema,vwap`),
    enabled: !!id,
  });

  const { data: strategies = [] } = useQuery({
    queryKey: ["strategies"],
    queryFn: () => apiFetch("/api/v1/strategies"),
  });

  const [notes, setNotes] = useState("");
  const [strategyId, setStrategyId] = useState("");
  const [reviewStatus, setReviewStatus] = useState("unreviewed");
  const [rating, setRating] = useState(3);
  const [emotions, setEmotions] = useState<string[]>([]);
  const [mistakes, setMistakes] = useState<string[]>([]);
  const [splitQty, setSplitQty] = useState("");
  const [execForm, setExecForm] = useState({
    side: "sell",
    execution_role: "exit",
    executed_at: new Date().toISOString().slice(0, 16),
    price: "",
    quantity: "",
    commission: "0",
  });

  useEffect(() => {
    if (trade) {
      setNotes(trade.notes || "");
      setStrategyId(trade.strategy_id || "");
      setReviewStatus(trade.review_status || "unreviewed");
      setRating(trade.trade_rating || 3);
      setEmotions(trade.emotions || []);
      setMistakes(trade.mistakes || []);
    }
  }, [trade]);

  const updateMut = useMutation({
    mutationFn: (payload: any) =>
      apiFetch(`/api/v1/trades/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
    onSuccess: () => {
      toast({ title: "Trade updated" });
      qc.invalidateQueries({ queryKey: ["trade", id] });
      qc.invalidateQueries({ queryKey: ["dashboard-summary"] });
    },
  });

  const deleteMut = useMutation({
    mutationFn: () => apiFetch(`/api/v1/trades/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      toast({ title: "Trade deleted" });
      qc.invalidateQueries();
      router.replace("/trades");
    },
  });

  const addExecMut = useMutation({
    mutationFn: (payload: any) =>
      apiFetch(`/api/v1/trades/${id}/executions`, { method: "POST", body: JSON.stringify(payload) }),
    onSuccess: () => {
      toast({ title: "Execution added & trade reconstructed" });
      qc.invalidateQueries({ queryKey: ["trade", id] });
    },
  });

  const splitMut = useMutation({
    mutationFn: (qty: number) =>
      apiFetch(`/api/v1/trades/${id}/split`, { method: "POST", body: JSON.stringify({ split_quantity: qty }) }),
    onSuccess: () => {
      toast({ title: "Trade split into 2 positions" });
      setSplitQty("");
      qc.invalidateQueries();
    },
    onError: (e: any) => toast({ title: "Split failed", description: e.message, variant: "error" }),
  });

  const uploadAttachment = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      await apiFetch(`/api/v1/trades/${id}/attachments`, { method: "POST", body: fd });
      toast({ title: "Screenshot uploaded" });
      qc.invalidateQueries({ queryKey: ["trade", id] });
    } catch (err: any) {
      toast({ title: "Upload failed", description: err.message, variant: "error" });
    }
  };

  const deleteAttachment = async (attId: string) => {
    await apiFetch(`/api/v1/trades/${id}/attachments/${attId}`, { method: "DELETE" });
    toast({ title: "Attachment deleted" });
    qc.invalidateQueries({ queryKey: ["trade", id] });
  };

  if (isLoading) return <div className="text-xs text-muted p-6">Loading trade details…</div>;
  if (!trade) return <div className="text-xs text-loss p-6">Trade not found.</div>;

  const selectedStrategy = strategies.find((s: any) => s.id === (strategyId || trade.strategy_id));
  const ruleResultsMap = new Map((trade.rule_results || []).map((r: any) => [r.rule_id, r.followed]));

  const toggleRule = async (ruleId: string, followed: boolean) => {
    await apiFetch(`/api/v1/trades/${id}/rule-results`, {
      method: "PUT",
      body: JSON.stringify({ results: [{ rule_id: ruleId, followed }] }),
    });
    qc.invalidateQueries({ queryKey: ["trade", id] });
    qc.invalidateQueries({ queryKey: ["strategies"] });
  };

  const priceLines = [
    ...(trade.stop_loss ? [{ price: trade.stop_loss, color: "#EF4444", title: "SL" }] : []),
    ...(trade.profit_target ? [{ price: trade.profit_target, color: "#10B981", title: "TP" }] : []),
  ];

  const overlays = replay?.indicators
    ? [
        { name: "EMA 9", color: "#38BDF8", data: replay.indicators.ema9 || [] },
        { name: "VWAP", color: "#F59E0B", data: replay.indicators.vwap || [] },
      ]
    : [];

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link href="/trades" className="p-2 rounded-lg border border-border hover:bg-elevated">
            <ArrowLeft className="h-4 w-4" />
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-bold">{trade.symbol}</h1>
              <Badge variant={trade.direction === "long" ? "profit" : "loss"}>{trade.direction.toUpperCase()}</Badge>
              <Badge variant="outline">{trade.status}</Badge>
              {trade.is_synthetic_demo && <Badge variant="warn">SYNTHETIC DEMO</Badge>}
            </div>
            <p className="text-xs text-muted">{formatDateTime(trade.entry_time)} → {formatDateTime(trade.exit_time)}</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Link
            href={`/replay?tradeId=${trade.id}`}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border px-3 text-xs font-medium hover:bg-elevated"
          >
            <PlayCircle className="h-3.5 w-3.5 text-accent" /> Replay Trade
          </Link>
          <Button
            size="sm"
            onClick={() =>
              updateMut.mutate({ notes, strategy_id: strategyId || null, review_status: reviewStatus, trade_rating: rating, emotions, mistakes })
            }
          >
            <Save className="h-3.5 w-3.5" /> Save Review
          </Button>
          <Button size="sm" variant="danger" onClick={() => deleteMut.mutate()}>
            <Trash2 className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
        {[
          { k: "Net P&L", v: formatCurrency(trade.net_pnl, currency, true), cls: pnlClass(trade.net_pnl) },
          { k: "Gross P&L", v: formatCurrency(trade.gross_pnl, currency, true), cls: pnlClass(trade.gross_pnl) },
          { k: "Entry / Exit", v: `${trade.entry_price} → ${trade.exit_price ?? "Open"}` },
          { k: "Quantity", v: `${trade.quantity} (x${trade.contract_multiplier})` },
          { k: "R-Multiple", v: trade.r_multiple !== null ? `${trade.r_multiple}R` : "—", cls: pnlClass(trade.r_multiple) },
          { k: "Planned R:R", v: trade.planned_rr ?? "—" },
          { k: "Costs", v: formatCurrency((trade.commissions || 0) + (trade.fees || 0) + (trade.swap_charges || 0), currency) },
          { k: "Duration", v: formatDuration(trade.holding_duration_seconds) },
        ].map((item) => (
          <Card key={item.k} className="p-3">
            <div className="text-[10px] text-muted">{item.k}</div>
            <div className={cn("text-xs font-mono font-bold mt-1 truncate", item.cls)}>{item.v}</div>
          </Card>
        ))}
      </div>

      {/* Execution Chart */}
      <Card>
        <CardHeader>
          <CardTitle>Execution Price Chart (15m)</CardTitle>
          {replay?.is_synthetic && <Badge variant="warn">Synthetic Context Tape</Badge>}
        </CardHeader>
        <CardContent>
          {replay?.candles?.length ? (
            <CandlestickChart
              candles={replay.candles}
              markers={replay.markers}
              overlays={overlays}
              priceLines={priceLines}
              height={340}
            />
          ) : (
            <p className="text-xs text-muted py-8 text-center">Loading chart…</p>
          )}
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* Review & Psychology */}
        <Card className="lg:col-span-2">
          <CardHeader><CardTitle>Trade Review, Notes &amp; Psychology</CardTitle></CardHeader>
          <CardContent className="space-y-4 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div>
                <Label>Strategy / Playbook</Label>
                <Select value={strategyId} onChange={(e) => setStrategyId(e.target.value)}>
                  <option value="">Unassigned</option>
                  {strategies.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </Select>
              </div>
              <div>
                <Label>Review Status</Label>
                <Select value={reviewStatus} onChange={(e) => setReviewStatus(e.target.value)}>
                  <option value="unreviewed">Unreviewed</option>
                  <option value="in_review">In Review</option>
                  <option value="reviewed">Reviewed</option>
                </Select>
              </div>
              <div>
                <Label>Trade Rating (1–5)</Label>
                <Select value={String(rating)} onChange={(e) => setRating(Number(e.target.value))}>
                  {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} / 5</option>)}
                </Select>
              </div>
            </div>

            <div>
              <Label>Emotions</Label>
              <div className="flex flex-wrap gap-1.5">
                {EMOTIONS.map((em) => (
                  <button
                    key={em}
                    type="button"
                    onClick={() => setEmotions((p) => (p.includes(em) ? p.filter((x) => x !== em) : [...p, em]))}
                    className={cn(
                      "px-2.5 py-1 rounded-full border capitalize transition-colors",
                      emotions.includes(em) ? "bg-accent/20 border-accent text-accent font-medium" : "border-border text-muted"
                    )}
                  >
                    {em}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <Label>Mistakes</Label>
              <div className="flex flex-wrap gap-1.5">
                {MISTAKES.map((mk) => (
                  <button
                    key={mk}
                    type="button"
                    onClick={() => setMistakes((p) => (p.includes(mk) ? p.filter((x) => x !== mk) : [...p, mk]))}
                    className={cn(
                      "px-2.5 py-1 rounded-full border transition-colors",
                      mistakes.includes(mk) ? "bg-red-500/20 border-red-500 text-red-400 font-medium" : "border-border text-muted"
                    )}
                  >
                    {mk}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <Label>Journal Notes</Label>
              <Textarea rows={5} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Document thesis, execution quality, and lessons learned…" />
            </div>

            {/* Split trade */}
            <div className="flex items-end gap-2 pt-2 border-t border-border">
              <div className="flex-1 max-w-xs">
                <Label>Split Trade Quantity</Label>
                <Input type="number" step="any" placeholder={`< ${trade.quantity}`} value={splitQty} onChange={(e) => setSplitQty(e.target.value)} />
              </div>
              <Button variant="outline" size="sm" onClick={() => splitQty && splitMut.mutate(Number(splitQty))}>
                <Split className="h-3.5 w-3.5" /> Split
              </Button>
            </div>
          </CardContent>
        </Card>

        {/* Rule Checklist + Screenshots */}
        <div className="space-y-4">
          <Card>
            <CardHeader><CardTitle>Playbook Rule Adherence</CardTitle></CardHeader>
            <CardContent className="space-y-2 text-xs">
              {!selectedStrategy || !selectedStrategy.rules?.length ? (
                <p className="text-muted">Assign a strategy with rules to track adherence.</p>
              ) : (
                selectedStrategy.rules.map((r: any) => {
                  const val = ruleResultsMap.get(r.id);
                  return (
                    <div key={r.id} className="flex items-center justify-between gap-2 rounded-lg border border-border p-2">
                      <span className="truncate">{r.title}</span>
                      <div className="flex gap-1 shrink-0">
                        <button onClick={() => toggleRule(r.id, true)} className={cn("p-1 rounded", val === true ? "bg-emerald-500/20 text-profit" : "text-muted")}>
                          <CheckCircle2 className="h-4 w-4" />
                        </button>
                        <button onClick={() => toggleRule(r.id, false)} className={cn("p-1 rounded", val === false ? "bg-red-500/20 text-loss" : "text-muted")}>
                          <XCircle className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Screenshots &amp; Files</CardTitle>
              <label className="inline-flex h-7 items-center gap-1 rounded-md border border-border px-2.5 text-[11px] cursor-pointer hover:bg-elevated">
                <Upload className="h-3 w-3" /> Upload
                <input type="file" accept="image/*,.pdf" className="hidden" onChange={uploadAttachment} />
              </label>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              {(trade.attachments || []).length === 0 ? (
                <p className="text-muted">No screenshots attached yet.</p>
              ) : (
                trade.attachments.map((att: any) => (
                  <div
                    key={att.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-border p-2 hover:border-accent/50"
                  >
                    <a
                      href={`${API_BASE}${att.url}`}
                      target="_blank"
                      rel="noreferrer"
                      className="truncate flex-1 hover:text-accent"
                    >
                      {att.filename}
                    </a>
                    <span className="text-[10px] text-muted shrink-0">{Math.round(att.size_bytes / 1024)} KB</span>
                    <button
                      onClick={() => deleteAttachment(att.id)}
                      aria-label="Delete attachment"
                      className="text-muted hover:text-loss p-0.5"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      {/* Execution Legs (Scaling In/Out) */}
      <Card>
        <CardHeader><CardTitle>Execution Legs (FIFO Reconstruction)</CardTitle></CardHeader>
        <CardContent className="space-y-3">
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-elevated/50 text-muted">
                <tr>
                  <th className="text-left px-3 py-2">Time</th>
                  <th className="text-left px-3 py-2">Role</th>
                  <th className="text-left px-3 py-2">Side</th>
                  <th className="text-right px-3 py-2">Price</th>
                  <th className="text-right px-3 py-2">Qty</th>
                  <th className="text-right px-3 py-2">Comm</th>
                </tr>
              </thead>
              <tbody>
                {(trade.executions || []).map((ex: any) => (
                  <tr key={ex.id} className="border-t border-border/50 font-mono">
                    <td className="px-3 py-2">{formatDateTime(ex.executed_at)}</td>
                    <td className="px-3 py-2 capitalize">{ex.execution_role}</td>
                    <td className="px-3 py-2 uppercase">{ex.side}</td>
                    <td className="px-3 py-2 text-right">{ex.price}</td>
                    <td className="px-3 py-2 text-right">{ex.quantity}</td>
                    <td className="px-3 py-2 text-right">{ex.commission}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 pt-2 border-t border-border items-end">
            <div><Label>Role</Label><Select value={execForm.execution_role} onChange={(e) => setExecForm({ ...execForm, execution_role: e.target.value })}><option value="entry">Entry</option><option value="exit">Exit</option></Select></div>
            <div><Label>Side</Label><Select value={execForm.side} onChange={(e) => setExecForm({ ...execForm, side: e.target.value })}><option value="buy">Buy</option><option value="sell">Sell</option></Select></div>
            <div><Label>Time</Label><Input type="datetime-local" value={execForm.executed_at} onChange={(e) => setExecForm({ ...execForm, executed_at: e.target.value })} /></div>
            <div><Label>Price</Label><Input type="number" step="any" value={execForm.price} onChange={(e) => setExecForm({ ...execForm, price: e.target.value })} /></div>
            <div><Label>Qty</Label><Input type="number" step="any" value={execForm.quantity} onChange={(e) => setExecForm({ ...execForm, quantity: e.target.value })} /></div>
            <Button
              size="sm"
              onClick={() =>
                execForm.price && execForm.quantity && addExecMut.mutate({
                  ...execForm,
                  executed_at: new Date(execForm.executed_at).toISOString(),
                  price: Number(execForm.price),
                  quantity: Number(execForm.quantity),
                  commission: Number(execForm.commission) || 0,
                })
              }
            >
              <Plus className="h-3.5 w-3.5" /> Add Fill
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

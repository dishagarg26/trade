"use client";

import React, { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, StepForward, FastForward, Trash2, XCircle } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { CandlestickChart } from "@/components/charts/CandlestickChart";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Label, Modal, Select } from "@/components/ui/primitives";
import { cn, formatCurrency, pnlClass } from "@/lib/utils";

export default function BacktestingPage() {
  const qc = useQueryClient();
  const { toast } = useAppStore();
  const [activeId, setActiveId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);

  const [newSess, setNewSess] = useState({
    name: "Momentum Sim #1",
    symbol: "DEMO_NVDA",
    timeframe: "1h",
    initial_balance: "10000",
    base_price: "130",
    commission_per_unit: "0.02",
    spread_bps: "1.5",
    slippage_bps: "0.5",
    fill_policy: "conservative_sl_first",
  });

  const [order, setOrder] = useState({
    side: "buy",
    order_type: "market",
    quantity: "10",
    limit_price: "",
    stop_price: "",
    stop_loss: "",
    take_profit: "",
  });

  const { data: sessions = [] } = useQuery({
    queryKey: ["bt-sessions"],
    queryFn: () => apiFetch("/api/v1/backtesting/sessions"),
  });

  const { data: state } = useQuery({
    queryKey: ["bt-session", activeId],
    queryFn: () => apiFetch(`/api/v1/backtesting/sessions/${activeId}`),
    enabled: !!activeId,
  });

  const createMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/backtesting/sessions", {
        method: "POST",
        body: JSON.stringify({
          ...newSess,
          initial_balance: Number(newSess.initial_balance),
          base_price: Number(newSess.base_price),
          commission_per_unit: Number(newSess.commission_per_unit),
          spread_bps: Number(newSess.spread_bps),
          slippage_bps: Number(newSess.slippage_bps),
        }),
      }),
    onSuccess: (res: any) => {
      toast({ title: "Simulation session created" });
      setCreateOpen(false);
      qc.invalidateQueries({ queryKey: ["bt-sessions"] });
      setActiveId(res.session.id);
    },
  });

  const stepMut = useMutation({
    mutationFn: (bars: number) =>
      apiFetch(`/api/v1/backtesting/sessions/${activeId}/step`, {
        method: "POST",
        body: JSON.stringify({ bars }),
      }),
    onSuccess: (res: any) => qc.setQueryData(["bt-session", activeId], res),
  });

  const orderMut = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/backtesting/sessions/${activeId}/orders`, {
        method: "POST",
        body: JSON.stringify({
          side: order.side,
          order_type: order.order_type,
          quantity: Number(order.quantity),
          limit_price: order.limit_price ? Number(order.limit_price) : null,
          stop_price: order.stop_price ? Number(order.stop_price) : null,
          stop_loss: order.stop_loss ? Number(order.stop_loss) : null,
          take_profit: order.take_profit ? Number(order.take_profit) : null,
        }),
      }),
    onSuccess: (res: any) => {
      toast({ title: `${order.order_type.toUpperCase()} ${order.side.toUpperCase()} order submitted` });
      qc.setQueryData(["bt-session", activeId], res);
    },
  });

  const closeTradeMut = useMutation({
    mutationFn: (tid: string) =>
      apiFetch(`/api/v1/backtesting/sessions/${activeId}/trades/${tid}/close`, { method: "POST" }),
    onSuccess: (res: any) => qc.setQueryData(["bt-session", activeId], res),
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/backtesting/sessions/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setActiveId(null);
      qc.invalidateQueries({ queryKey: ["bt-sessions"] });
    },
  });

  const openTrades = (state?.trades || []).filter((t: any) => t.status === "open");
  const priceLines = openTrades.flatMap((t: any) => [
    { price: t.entry_price, color: "#4F6EF7", title: `${t.direction.toUpperCase()} Entry` },
    ...(t.stop_loss ? [{ price: t.stop_loss, color: "#EF4444", title: "SL" }] : []),
    ...(t.take_profit ? [{ price: t.take_profit, color: "#10B981", title: "TP" }] : []),
  ]);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Backtesting Simulator</h1>
          <p className="text-xs text-muted">Anti-look-ahead bar-by-bar execution simulator isolated from real trading records.</p>
        </div>
        <Button size="sm" onClick={() => setCreateOpen(true)}>
          <Plus className="h-3.5 w-3.5" /> New Session
        </Button>
      </div>

      {/* Session List */}
      <div className="flex flex-wrap gap-2">
        {sessions.map((s: any) => (
          <div
            key={s.id}
            onClick={() => setActiveId(s.id)}
            className={cn(
              "cursor-pointer rounded-xl border px-3.5 py-2 text-xs transition-colors flex items-center gap-3",
              activeId === s.id ? "border-accent bg-accent/10" : "border-border bg-surface hover:border-accent/40"
            )}
          >
            <div>
              <div className="font-semibold">{s.name}</div>
              <div className="text-[10px] text-muted">{s.symbol} · {s.timeframe} · Bar {s.current_bar_index}/{s.total_bars}</div>
            </div>
            <span className={cn("font-mono font-bold", pnlClass(s.net_pnl))}>{formatCurrency(s.net_pnl, "USD", true)}</span>
            <button onClick={(e) => { e.stopPropagation(); deleteMut.mutate(s.id); }} className="text-muted hover:text-loss">
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>

      {!state ? (
        <Card className="p-10 text-center text-xs text-muted">
          Select a backtesting session above or click <strong>New Session</strong> to launch the simulator.
        </Card>
      ) : (
        <>
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-400">
            {state.simulation_policy} Data source: <strong>{state.session.data_source}</strong>.
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
            {/* Chart */}
            <Card className="lg:col-span-3">
              <CardHeader>
                <CardTitle>{state.session.symbol} · {state.session.timeframe}</CardTitle>
                <div className="flex items-center gap-2">
                  <Badge variant="outline" className="font-mono">Px {state.session.current_price?.toFixed(2)}</Badge>
                  <Button size="sm" variant="outline" onClick={() => stepMut.mutate(1)}>
                    <StepForward className="h-3.5 w-3.5" /> +1 Bar
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => stepMut.mutate(5)}>
                    <FastForward className="h-3.5 w-3.5" /> +5 Bars
                  </Button>
                </div>
              </CardHeader>
              <CardContent>
                <CandlestickChart
                  candles={state.candles}
                  priceLines={priceLines}
                  overlays={[{ name: "EMA 20", color: "#38BDF8", data: state.indicators?.ema20 || [] }]}
                  height={420}
                />
              </CardContent>
            </Card>

            {/* Order Ticket & Session Stats */}
            <div className="space-y-4">
              <Card className="p-3.5 space-y-2 text-xs">
                <div className="font-semibold">Simulated Account</div>
                <div className="flex justify-between"><span className="text-muted">Balance</span><span className="font-mono font-bold">{formatCurrency(state.session.current_balance)}</span></div>
                <div className="flex justify-between"><span className="text-muted">Equity</span><span className="font-mono font-bold">{formatCurrency(state.session.equity_with_unrealized)}</span></div>
                <div className="flex justify-between"><span className="text-muted">Unrealized</span><span className={cn("font-mono", pnlClass(state.session.unrealized_pnl))}>{formatCurrency(state.session.unrealized_pnl, "USD", true)}</span></div>
                <div className="flex justify-between"><span className="text-muted">Win Rate</span><span className="font-mono">{state.metrics.win_rate}%</span></div>
                <div className="flex justify-between"><span className="text-muted">Profit Factor</span><span className="font-mono">{state.metrics.profit_factor ?? "—"}</span></div>
              </Card>

              <Card className="p-3.5 space-y-2.5 text-xs">
                <div className="font-semibold">Place Order</div>
                <div className="grid grid-cols-2 gap-1.5">
                  <Button size="sm" variant={order.side === "buy" ? "primary" : "outline"} onClick={() => setOrder({ ...order, side: "buy" })}>Buy</Button>
                  <Button size="sm" variant={order.side === "sell" ? "danger" : "outline"} onClick={() => setOrder({ ...order, side: "sell" })}>Sell</Button>
                </div>
                <Select value={order.order_type} onChange={(e) => setOrder({ ...order, order_type: e.target.value })} className="h-8 text-xs">
                  <option value="market">Market</option>
                  <option value="limit">Limit</option>
                  <option value="stop">Stop</option>
                </Select>
                <div><Label>Quantity</Label><Input type="number" step="any" value={order.quantity} onChange={(e) => setOrder({ ...order, quantity: e.target.value })} className="h-8 text-xs" /></div>
                {order.order_type === "limit" && (
                  <div><Label>Limit Price</Label><Input type="number" step="any" value={order.limit_price} onChange={(e) => setOrder({ ...order, limit_price: e.target.value })} className="h-8 text-xs" /></div>
                )}
                {order.order_type === "stop" && (
                  <div><Label>Stop Trigger Price</Label><Input type="number" step="any" value={order.stop_price} onChange={(e) => setOrder({ ...order, stop_price: e.target.value })} className="h-8 text-xs" /></div>
                )}
                <div className="grid grid-cols-2 gap-2">
                  <div><Label>Stop Loss</Label><Input type="number" step="any" value={order.stop_loss} onChange={(e) => setOrder({ ...order, stop_loss: e.target.value })} className="h-8 text-xs" /></div>
                  <div><Label>Take Profit</Label><Input type="number" step="any" value={order.take_profit} onChange={(e) => setOrder({ ...order, take_profit: e.target.value })} className="h-8 text-xs" /></div>
                </div>
                <Button className="w-full" size="sm" onClick={() => orderMut.mutate()}>
                  Submit {order.order_type.toUpperCase()} {order.side.toUpperCase()}
                </Button>
              </Card>
            </div>
          </div>

          {/* Simulated Trades */}
          <Card className="overflow-hidden">
            <CardHeader><CardTitle>Simulated Trades ({state.trades.length})</CardTitle></CardHeader>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-elevated/50 text-muted">
                  <tr>
                    <th className="text-left px-3 py-2">Side</th>
                    <th className="text-right px-3 py-2">Qty</th>
                    <th className="text-right px-3 py-2">Entry</th>
                    <th className="text-right px-3 py-2">Exit</th>
                    <th className="text-left px-3 py-2">Reason</th>
                    <th className="text-right px-3 py-2">Net P&amp;L</th>
                    <th className="text-right px-3 py-2">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {state.trades.map((t: any) => (
                    <tr key={t.id} className="border-t border-border/50 font-mono">
                      <td className="px-3 py-2"><Badge variant={t.direction === "long" ? "profit" : "loss"}>{t.direction}</Badge></td>
                      <td className="px-3 py-2 text-right">{t.quantity}</td>
                      <td className="px-3 py-2 text-right">{t.entry_price}</td>
                      <td className="px-3 py-2 text-right">{t.exit_price ?? "Open"}</td>
                      <td className="px-3 py-2 font-sans text-muted">{t.exit_reason || t.status}</td>
                      <td className={cn("px-3 py-2 text-right font-bold", pnlClass(t.status === "open" ? t.unrealized_pnl : t.net_pnl))}>
                        {formatCurrency(t.status === "open" ? t.unrealized_pnl : t.net_pnl, "USD", true)}
                      </td>
                      <td className="px-3 py-2 text-right">
                        {t.status === "open" && (
                          <button onClick={() => closeTradeMut.mutate(t.id)} className="text-loss hover:underline inline-flex items-center gap-1 font-sans">
                            <XCircle className="h-3 w-3" /> Close
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}

      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Create Backtesting Session">
        <div className="space-y-3 text-xs">
          <div><Label>Session Name</Label><Input value={newSess.name} onChange={(e) => setNewSess({ ...newSess, name: e.target.value })} /></div>
          <div className="grid grid-cols-2 gap-3">
            <div><Label>Symbol</Label><Input value={newSess.symbol} onChange={(e) => setNewSess({ ...newSess, symbol: e.target.value.toUpperCase() })} /></div>
            <div><Label>Timeframe</Label><Select value={newSess.timeframe} onChange={(e) => setNewSess({ ...newSess, timeframe: e.target.value })}><option>5m</option><option>15m</option><option>1h</option><option>4h</option><option>1d</option></Select></div>
            <div><Label>Virtual Balance</Label><Input type="number" value={newSess.initial_balance} onChange={(e) => setNewSess({ ...newSess, initial_balance: e.target.value })} /></div>
            <div><Label>Start Base Price (Synthetic)</Label><Input type="number" value={newSess.base_price} onChange={(e) => setNewSess({ ...newSess, base_price: e.target.value })} /></div>
            <div><Label>Commission / Unit</Label><Input type="number" step="0.01" value={newSess.commission_per_unit} onChange={(e) => setNewSess({ ...newSess, commission_per_unit: e.target.value })} /></div>
            <div><Label>Slippage (bps)</Label><Input type="number" step="0.1" value={newSess.slippage_bps} onChange={(e) => setNewSess({ ...newSess, slippage_bps: e.target.value })} /></div>
          </div>
          <div>
            <Label>Ambiguous Same-Bar SL/TP Policy</Label>
            <Select value={newSess.fill_policy} onChange={(e) => setNewSess({ ...newSess, fill_policy: e.target.value })}>
              <option value="conservative_sl_first">Conservative (Stop-Loss fills first)</option>
              <option value="tp_first">Optimistic (Take-Profit fills first)</option>
            </Select>
          </div>
          <Button className="w-full" onClick={() => createMut.mutate()}>Launch Simulation</Button>
        </div>
      </Modal>
    </div>
  );
}

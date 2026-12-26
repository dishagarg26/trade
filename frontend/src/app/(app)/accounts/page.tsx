"use client";

import React, { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2, ArrowDownCircle, ArrowUpCircle } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Label, Modal, Select } from "@/components/ui/primitives";
import { cn, formatCurrency, pnlClass } from "@/lib/utils";

export default function AccountsPage() {
  const qc = useQueryClient();
  const { toast } = useAppStore();
  const [open, setOpen] = useState(false);
  const [txAccount, setTxAccount] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", broker_name: "Manual", account_type: "live", currency: "USD", initial_balance: "25000", profit_target: "", max_drawdown_limit: "", daily_loss_limit: "" });
  const [tx, setTx] = useState({ tx_type: "deposit", amount: "1000", description: "" });

  const { data: accounts = [] } = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiFetch("/api/v1/accounts"),
  });

  const createMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/accounts", {
        method: "POST",
        body: JSON.stringify({
          ...form,
          initial_balance: Number(form.initial_balance),
          profit_target: form.profit_target ? Number(form.profit_target) : null,
          max_drawdown_limit: form.max_drawdown_limit ? Number(form.max_drawdown_limit) : null,
          daily_loss_limit: form.daily_loss_limit ? Number(form.daily_loss_limit) : null,
        }),
      }),
    onSuccess: () => { toast({ title: "Trading account created" }); setOpen(false); qc.invalidateQueries({ queryKey: ["accounts"] }); },
  });

  const txMut = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/accounts/${txAccount}/transactions`, {
        method: "POST",
        body: JSON.stringify({ tx_type: tx.tx_type, amount: Number(tx.amount), description: tx.description }),
      }),
    onSuccess: () => {
      toast({ title: "Cash flow recorded", description: "Account balance updated." });
      setTxAccount(null);
      qc.invalidateQueries();
    },
  });

  const delMut = (id: string) =>
    apiFetch(`/api/v1/accounts/${id}`, { method: "DELETE" }).then(() => {
      toast({ title: "Account deleted" });
      qc.invalidateQueries();
    });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Trading Accounts</h1>
          <p className="text-xs text-muted">Manage live, demo, paper, funded, and prop evaluation accounts with cash flows.</p>
        </div>
        <Button size="sm" onClick={() => setOpen(true)}><Plus className="h-3.5 w-3.5" /> Add Account</Button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {accounts.map((a: any) => (
          <Card key={a.id}>
            <CardHeader>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="h-2.5 w-2.5 rounded-full shrink-0" style={{ background: a.color }} />
                  <CardTitle className="truncate">{a.name}</CardTitle>
                </div>
                <div className="flex items-center gap-1.5 mt-1">
                  <Badge variant="outline">{a.account_type.replace("_", " ")}</Badge>
                  <Badge variant="outline">{a.broker_name}</Badge>
                  {a.is_synthetic_demo && <Badge variant="warn">DEMO</Badge>}
                </div>
              </div>
              <button onClick={() => delMut(a.id)} className="text-muted hover:text-loss"><Trash2 className="h-4 w-4" /></button>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <div className="text-[10px] text-muted">Current Balance</div>
                  <div className="text-base font-mono font-bold">{formatCurrency(a.current_balance, a.currency)}</div>
                </div>
                <div>
                  <div className="text-[10px] text-muted">Realized Net P&amp;L</div>
                  <div className={cn("text-base font-mono font-bold", pnlClass(a.stats?.net_pnl))}>
                    {formatCurrency(a.stats?.net_pnl || 0, a.currency, true)}
                  </div>
                </div>
              </div>
              <div className="flex justify-between text-[11px] text-muted pt-2 border-t border-border font-mono">
                <span>{a.stats?.total_trades || 0} trades</span>
                <span>{a.stats?.win_rate || 0}% WR</span>
                <span>PF {a.stats?.profit_factor ?? "—"}</span>
              </div>
              <div className="flex gap-2 pt-1">
                <Button size="sm" variant="outline" className="flex-1" onClick={() => { setTxAccount(a.id); setTx({ ...tx, tx_type: "deposit" }); }}>
                  <ArrowDownCircle className="h-3.5 w-3.5 text-profit" /> Deposit
                </Button>
                <Button size="sm" variant="outline" className="flex-1" onClick={() => { setTxAccount(a.id); setTx({ ...tx, tx_type: "withdrawal" }); }}>
                  <ArrowUpCircle className="h-3.5 w-3.5 text-loss" /> Withdraw
                </Button>
              </div>
              <Button
                size="sm"
                variant="ghost"
                className="w-full h-7 text-[11px]"
                onClick={async () => {
                  const r = await apiFetch(`/api/v1/accounts/${a.id}/reconcile`);
                  toast({
                    title: r.is_reconciled ? "Balance Reconciled" : "Discrepancy Found",
                    description: `Expected ${formatCurrency(r.expected_balance, r.currency)} · Recorded ${formatCurrency(r.recorded_balance, r.currency)} (Δ ${formatCurrency(r.discrepancy, r.currency)})`,
                    variant: r.is_reconciled ? "success" : "error",
                  });
                }}
              >
                Audit / Reconcile Balance
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>

      <Modal open={open} onClose={() => setOpen(false)} title="Create Trading Account">
        <div className="space-y-3 text-xs">
          <div><Label>Account Name</Label><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="IBKR Live Equities" /></div>
          <div className="grid grid-cols-2 gap-3">
            <div><Label>Broker</Label><Input value={form.broker_name} onChange={(e) => setForm({ ...form, broker_name: e.target.value })} /></div>
            <div><Label>Account Type</Label><Select value={form.account_type} onChange={(e) => setForm({ ...form, account_type: e.target.value })}><option value="live">Live</option><option value="demo">Demo</option><option value="paper">Paper</option><option value="funded">Funded</option><option value="prop_eval">Prop Firm Eval</option></Select></div>
            <div><Label>Currency</Label><Select value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value })}><option>USD</option><option>INR</option><option>EUR</option><option>GBP</option></Select></div>
            <div><Label>Initial Balance</Label><Input type="number" step="0.01" value={form.initial_balance} onChange={(e) => setForm({ ...form, initial_balance: e.target.value })} /></div>
            <div><Label>Profit Target (Optional)</Label><Input type="number" value={form.profit_target} onChange={(e) => setForm({ ...form, profit_target: e.target.value })} /></div>
            <div><Label>Max Drawdown Limit</Label><Input type="number" value={form.max_drawdown_limit} onChange={(e) => setForm({ ...form, max_drawdown_limit: e.target.value })} /></div>
          </div>
          <Button className="w-full" onClick={() => form.name.trim() && createMut.mutate()}>Create Account</Button>
        </div>
      </Modal>

      <Modal open={!!txAccount} onClose={() => setTxAccount(null)} title="Record Deposit / Withdrawal">
        <div className="space-y-3 text-xs">
          <div><Label>Type</Label><Select value={tx.tx_type} onChange={(e) => setTx({ ...tx, tx_type: e.target.value })}><option value="deposit">Deposit</option><option value="withdrawal">Withdrawal</option><option value="fee">Fee</option><option value="adjustment">Adjustment</option></Select></div>
          <div><Label>Amount</Label><Input type="number" step="0.01" value={tx.amount} onChange={(e) => setTx({ ...tx, amount: e.target.value })} /></div>
          <div><Label>Description</Label><Input value={tx.description} onChange={(e) => setTx({ ...tx, description: e.target.value })} placeholder="Wire transfer" /></div>
          <Button className="w-full" onClick={() => txMut.mutate()}>Record Cash Flow</Button>
        </div>
      </Modal>
    </div>
  );
}

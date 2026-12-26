"use client";

import React, { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Users, Shield, Copy, Ban, Eye, KeyRound } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Label, Select } from "@/components/ui/primitives";
import { formatCurrency, pnlClass } from "@/lib/utils";

export default function SharingPage() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);

  const [inviteEmail, setInviteEmail] = useState("");
  const [scopeType, setScopeType] = useState<"full_readonly" | "account" | "trades" | "journal">("account");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [message, setMessage] = useState("");
  const [acceptToken, setAcceptToken] = useState("");
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [viewingShareId, setViewingShareId] = useState<string | null>(null);

  const { data: invites } = useQuery({
    queryKey: ["sharing-invitations"],
    queryFn: () => apiFetch("/api/v1/sharing/invitations"),
  });
  const { data: sharedWithMe = [] } = useQuery({
    queryKey: ["shared-with-me"],
    queryFn: () => apiFetch("/api/v1/sharing/shared-with-me"),
  });
  const { data: accounts = [] } = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiFetch("/api/v1/accounts"),
  });
  const { data: recentTradesResp } = useQuery({
    queryKey: ["trades-for-share"],
    queryFn: () => apiFetch("/api/v1/trades?page_size=20"),
    enabled: scopeType === "trades",
  });
  const { data: viewSummary } = useQuery({
    queryKey: ["share-view-summary", viewingShareId],
    queryFn: () => apiFetch(`/api/v1/sharing/view/${viewingShareId}/summary`),
    enabled: !!viewingShareId,
  });
  const { data: viewTrades = [] } = useQuery({
    queryKey: ["share-view-trades", viewingShareId],
    queryFn: () => apiFetch(`/api/v1/sharing/view/${viewingShareId}/trades`),
    enabled: !!viewingShareId && viewSummary?.scope_type !== "journal",
  });

  const createMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/sharing/invitations", {
        method: "POST",
        body: JSON.stringify({
          invitee_email: inviteEmail,
          scope_type: scopeType,
          resource_ids: scopeType === "full_readonly" ? [] : selectedIds,
          message,
        }),
      }),
    onSuccess: (res: any) => {
      setCreatedToken(res.invite_token);
      setInviteEmail("");
      setSelectedIds([]);
      setMessage("");
      toast({ title: "Invitation created", description: "Copy the one-time token and share it securely with your mentor." });
      qc.invalidateQueries({ queryKey: ["sharing-invitations"] });
    },
    onError: (e: any) => toast({ title: "Failed to invite", description: e.message, variant: "error" }),
  });

  const acceptMut = useMutation({
    mutationFn: () => apiFetch("/api/v1/sharing/invitations/accept", { method: "POST", body: JSON.stringify({ token: acceptToken }) }),
    onSuccess: () => {
      setAcceptToken("");
      toast({ title: "Invitation accepted", description: "Read-only mentor workspace unlocked." });
      qc.invalidateQueries({ queryKey: ["sharing-invitations"] });
      qc.invalidateQueries({ queryKey: ["shared-with-me"] });
    },
    onError: (e: any) => toast({ title: "Accept failed", description: e.message, variant: "error" }),
  });

  const revokeMut = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/sharing/invitations/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      toast({ title: "Access revoked immediately" });
      qc.invalidateQueries({ queryKey: ["sharing-invitations"] });
    },
  });

  const toggleId = (id: string) =>
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  return (
    <div className="space-y-5 max-w-5xl">
      <div>
        <h1 className="text-xl font-bold tracking-tight flex items-center gap-2">
          <Users className="h-5 w-5 text-accent" /> Collaboration &amp; Mentor Sharing
        </h1>
        <p className="text-xs text-muted">
          Grant strictly read-only, revocable access using 256-bit hashed invitation tokens.
        </p>
      </div>

      {createdToken && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-4 text-xs space-y-2">
          <div className="font-semibold text-emerald-400">One-Time Invitation Token (shown only once)</div>
          <div className="flex items-center gap-2">
            <code className="flex-1 rounded bg-canvas px-3 py-1.5 font-mono text-[11px] break-all border border-border">
              {createdToken}
            </code>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                navigator.clipboard.writeText(createdToken);
                toast({ title: "Token copied" });
              }}
            >
              <Copy className="h-3.5 w-3.5" /> Copy
            </Button>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card>
          <CardHeader><CardTitle className="flex items-center gap-2"><Shield className="h-4 w-4 text-accent" /> Invite Mentor (Read-Only)</CardTitle></CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div>
              <Label>Mentor Email</Label>
              <Input value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)} placeholder="mentor@example.com" />
            </div>
            <div>
              <Label>Share Scope</Label>
              <Select
                value={scopeType}
                onChange={(e) => {
                  setScopeType(e.target.value as any);
                  setSelectedIds([]);
                }}
              >
                <option value="account">Selected Trading Account(s)</option>
                <option value="trades">Selected Trade(s)</option>
                <option value="full_readonly">Full Workspace (Read-Only)</option>
                <option value="journal">Selected Journal Entries</option>
              </Select>
            </div>
            {scopeType === "account" && (
              <div className="space-y-1">
                <Label>Choose Accounts</Label>
                {accounts.map((a: any) => (
                  <label key={a.id} className="flex items-center gap-2 rounded border border-border px-2.5 py-1.5 cursor-pointer">
                    <input type="checkbox" checked={selectedIds.includes(a.id)} onChange={() => toggleId(a.id)} />
                    <span>{a.name} ({a.currency})</span>
                  </label>
                ))}
              </div>
            )}
            {scopeType === "trades" && (
              <div className="space-y-1 max-h-40 overflow-y-auto">
                <Label>Choose Trades</Label>
                {(recentTradesResp?.items || []).map((t: any) => (
                  <label key={t.id} className="flex items-center gap-2 rounded border border-border px-2.5 py-1 cursor-pointer">
                    <input type="checkbox" checked={selectedIds.includes(t.id)} onChange={() => toggleId(t.id)} />
                    <span>{t.symbol} · {t.direction} · ${t.net_pnl}</span>
                  </label>
                ))}
              </div>
            )}
            <div>
              <Label>Note (optional)</Label>
              <Input value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Review my breakout setups this week" />
            </div>
            <Button className="w-full" onClick={() => createMut.mutate()} disabled={!inviteEmail || createMut.isPending}>
              Create Secure Invitation
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle className="flex items-center gap-2"><KeyRound className="h-4 w-4 text-accent" /> Accept Invitation Token</CardTitle></CardHeader>
          <CardContent className="space-y-3 text-xs">
            <p className="text-muted">Paste a token sent to your account email to view a trader&apos;s shared performance (read-only).</p>
            <Input value={acceptToken} onChange={(e) => setAcceptToken(e.target.value)} placeholder="el_sh_..." />
            <Button variant="secondary" onClick={() => acceptMut.mutate()} disabled={!acceptToken.trim()}>
              Accept Read-Only Share
            </Button>
            <div className="pt-3 border-t border-border space-y-2">
              <div className="font-semibold">Shared With Me ({sharedWithMe.length})</div>
              {sharedWithMe.length === 0 ? (
                <p className="text-muted">No active shared workspaces yet.</p>
              ) : (
                sharedWithMe.map((s: any) => (
                  <div key={s.id} className="flex items-center justify-between rounded-lg border border-border p-2.5">
                    <div>
                      <div className="font-semibold">{s.owner_name || s.owner_email}</div>
                      <div className="text-[10px] text-muted uppercase">{s.scope_type} · read-only</div>
                    </div>
                    <Button size="sm" variant="outline" onClick={() => setViewingShareId(s.id)}>
                      <Eye className="h-3.5 w-3.5" /> View
                    </Button>
                  </div>
                ))
              )}
            </div>
          </CardContent>
        </Card>
      </div>

      {viewingShareId && viewSummary && (
        <Card className="p-4 space-y-3">
          <div className="flex items-center justify-between">
            <CardTitle>Read-Only Mentor View <Badge variant="accent" className="ml-2">{viewSummary.scope_type}</Badge></CardTitle>
            <Button size="sm" variant="outline" onClick={() => setViewingShareId(null)}>Close</Button>
          </div>
          {viewSummary.metrics && (
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs font-mono">
              <div className="rounded border border-border p-2.5"><div className="text-muted font-sans text-[10px]">Net P&amp;L</div><div className={pnlClass(viewSummary.metrics.net_pnl)}>{formatCurrency(viewSummary.metrics.net_pnl)}</div></div>
              <div className="rounded border border-border p-2.5"><div className="text-muted font-sans text-[10px]">Closed Trades</div><div>{viewSummary.metrics.closed_trades}</div></div>
              <div className="rounded border border-border p-2.5"><div className="text-muted font-sans text-[10px]">Win Rate</div><div>{viewSummary.metrics.win_rate}%</div></div>
              <div className="rounded border border-border p-2.5"><div className="text-muted font-sans text-[10px]">Profit Factor</div><div>{viewSummary.metrics.profit_factor ?? "∞"}</div></div>
            </div>
          )}
          {Array.isArray(viewTrades) && viewTrades.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-elevated/50 text-muted"><tr><th className="text-left px-3 py-1.5">Symbol</th><th className="text-left px-3 py-1.5">Side</th><th className="text-right px-3 py-1.5">Entry</th><th className="text-right px-3 py-1.5">Net P&amp;L</th></tr></thead>
                <tbody>
                  {viewTrades.map((t: any) => (
                    <tr key={t.id} className="border-t border-border/50 font-mono">
                      <td className="px-3 py-1.5 font-sans font-medium">{t.symbol}</td>
                      <td className="px-3 py-1.5 uppercase">{t.direction}</td>
                      <td className="px-3 py-1.5 text-right">{t.entry_price}</td>
                      <td className={`px-3 py-1.5 text-right ${pnlClass(t.net_pnl)}`}>{formatCurrency(t.net_pnl)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      <Card className="overflow-hidden">
        <CardHeader><CardTitle>Sent Invitations ({invites?.sent?.length || 0})</CardTitle></CardHeader>
        <table className="w-full text-xs">
          <thead className="bg-elevated/50 text-muted">
            <tr>
              <th className="text-left px-4 py-2">Invitee</th>
              <th className="text-left px-3 py-2">Scope</th>
              <th className="text-left px-3 py-2">Status</th>
              <th className="text-right px-4 py-2">Action</th>
            </tr>
          </thead>
          <tbody>
            {(invites?.sent || []).map((inv: any) => (
              <tr key={inv.id} className="border-t border-border/50">
                <td className="px-4 py-2">{inv.invitee_email}</td>
                <td className="px-3 py-2 uppercase text-[10px] text-muted">{inv.scope_type}</td>
                <td className="px-3 py-2">
                  <Badge variant={inv.status === "accepted" ? "profit" : inv.status === "revoked" ? "loss" : "warn"}>{inv.status}</Badge>
                </td>
                <td className="px-4 py-2 text-right">
                  {inv.status !== "revoked" && (
                    <Button size="sm" variant="danger" onClick={() => revokeMut.mutate(inv.id)}>
                      <Ban className="h-3 w-3" /> Revoke
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

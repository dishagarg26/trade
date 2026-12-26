"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plug, ShieldCheck, RefreshCw, Trash2, History, DownloadCloud } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Label, Modal, Select } from "@/components/ui/primitives";

export default function BrokersPage() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);
  const [selected, setSelected] = useState<any>(null);
  const [displayName, setDisplayName] = useState("");
  const [accountId, setAccountId] = useState("");
  const [defaultSymbol, setDefaultSymbol] = useState("");
  const [creds, setCreds] = useState<Record<string, string>>({});
  const [logsConnId, setLogsConnId] = useState<string | null>(null);

  const { data: catalog = [] } = useQuery({
    queryKey: ["broker-catalog"],
    queryFn: () => apiFetch("/api/v1/brokers/catalog"),
  });
  const { data: connections = [] } = useQuery({
    queryKey: ["broker-conns"],
    queryFn: () => apiFetch("/api/v1/brokers/connections"),
  });
  const { data: accounts = [] } = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiFetch("/api/v1/accounts"),
  });
  const { data: syncLogs = [] } = useQuery({
    queryKey: ["broker-logs", logsConnId],
    queryFn: () => apiFetch(`/api/v1/brokers/connections/${logsConnId}/logs`),
    enabled: !!logsConnId,
  });

  const connectMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/brokers/connections", {
        method: "POST",
        body: JSON.stringify({
          broker_code: selected.code,
          display_name: displayName || selected.name,
          account_id: accountId || null,
          credentials: creds,
          settings: defaultSymbol ? { default_symbol: defaultSymbol.toUpperCase() } : {},
          read_only_confirmed: true,
        }),
      }),
    onSuccess: () => {
      toast({ title: "Broker credentials encrypted & saved", description: "Use Test or Sync to verify live API handshake." });
      setSelected(null);
      setCreds({});
      setAccountId("");
      setDefaultSymbol("");
      qc.invalidateQueries({ queryKey: ["broker-conns"] });
    },
  });

  const testConn = async (id: string) => {
    const res = await apiFetch(`/api/v1/brokers/connections/${id}/test`, { method: "POST" });
    toast({ title: res.ok ? "Connection Verified" : "Connection Status", description: res.message, variant: res.ok ? "success" : "default" });
    qc.invalidateQueries({ queryKey: ["broker-conns"] });
  };

  const syncConn = async (id: string, asyncJob = false) => {
    const res = await apiFetch(`/api/v1/brokers/connections/${id}/sync?async_job=${asyncJob}`, { method: "POST" });
    toast({
      title: res.queued ? "Background Sync Queued" : res.ok ? "Sync Completed" : "Sync Status",
      description: res.queued ? `Job ${res.job_id.slice(0, 8)} queued.` : `${res.message} (imported: ${res.imported_count ?? 0}, skipped dupes: ${res.skipped_duplicates ?? 0})`,
      variant: res.ok || res.queued ? "success" : "default",
    });
    qc.invalidateQueries({ queryKey: ["broker-conns"] });
    if (logsConnId === id) qc.invalidateQueries({ queryKey: ["broker-logs", id] });
  };

  const delConn = (id: string) =>
    apiFetch(`/api/v1/brokers/connections/${id}`, { method: "DELETE" }).then(() => qc.invalidateQueries({ queryKey: ["broker-conns"] }));

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Broker Integrations</h1>
          <p className="text-xs text-muted">Modular read-only adapters with Fernet encryption. Zero fake syncs.</p>
        </div>
        <Link href="/import" className="text-xs text-accent hover:underline">Prefer CSV/Excel upload? Open Importer →</Link>
      </div>

      {/* Connected */}
      {connections.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Configured Connections ({connections.length})</CardTitle></CardHeader>
          <CardContent className="space-y-2.5 text-xs">
            {connections.map((c: any) => (
              <div key={c.id} className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 rounded-lg border border-border p-3">
                <div>
                  <div className="font-semibold flex items-center gap-2">
                    {c.display_name}
                    <Badge variant={c.status === "verified" ? "profit" : c.status === "error" ? "loss" : "warn"}>{c.status}</Badge>
                  </div>
                  {c.last_error && <p className="text-[11px] text-muted mt-1 max-w-2xl">{c.last_error}</p>}
                </div>
                <div className="flex items-center gap-2 shrink-0 flex-wrap">
                  <Button size="sm" variant="outline" onClick={() => testConn(c.id)}>
                    <RefreshCw className="h-3.5 w-3.5" /> Test
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => syncConn(c.id, false)}>
                    <DownloadCloud className="h-3.5 w-3.5" /> Sync
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => setLogsConnId(c.id)}>
                    <History className="h-3.5 w-3.5" /> Logs
                  </Button>
                  <Button size="icon" variant="danger" onClick={() => delConn(c.id)}>
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      {/* Catalog */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {catalog.map((b: any) => (
          <Card key={b.code} className="p-4 flex flex-col justify-between gap-3">
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold">{b.name}</h3>
                <Badge variant={b.supports_live_api_sync ? "accent" : "outline"}>
                  {b.supports_live_api_sync ? "API + CSV" : "CSV / Bridge"}
                </Badge>
              </div>
              <div className="flex flex-wrap gap-1">
                {b.asset_classes.map((ac: string) => <Badge key={ac} variant="outline" className="text-[10px]">{ac}</Badge>)}
              </div>
              <p className="text-[11px] text-muted leading-relaxed">{b.docs_note}</p>
              <div className="flex items-center gap-1.5 text-[10px] text-profit">
                <ShieldCheck className="h-3 w-3 shrink-0" /> {b.read_only_scope}
              </div>
              {b.requires_external_subscription && (
                <Badge variant="warn" className="text-[10px]">Broker API subscription required</Badge>
              )}
            </div>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                setSelected(b);
                setDisplayName(b.name);
                setCreds({});
              }}
            >
              <Plug className="h-3.5 w-3.5" /> Configure Adapter
            </Button>
          </Card>
        ))}
      </div>

      <Modal open={!!selected} onClose={() => setSelected(null)} title={`Configure ${selected?.name || ""} (Read-Only)`}>
        {selected && (
          <div className="space-y-3 text-xs">
            <p className="text-muted text-[11px]">{selected.docs_note}</p>
            <div><Label>Connection Label</Label><Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} /></div>
            <div>
              <Label>Target Trading Account (for synced executions)</Label>
              <Select value={accountId} onChange={(e) => setAccountId(e.target.value)}>
                <option value="">— Link later —</option>
                {accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name} ({a.currency})</option>)}
              </Select>
            </div>
            <div>
              <Label>Default Symbol (optional, e.g. BTCUSDT)</Label>
              <Input value={defaultSymbol} onChange={(e) => setDefaultSymbol(e.target.value)} placeholder="BTCUSDT" />
            </div>
            {selected.required_fields.map((f: any) => (
              <div key={f.key}>
                <Label>{f.label}</Label>
                <Input
                  type={f.type === "password" ? "password" : "text"}
                  value={creds[f.key] || ""}
                  onChange={(e) => setCreds({ ...creds, [f.key]: e.target.value })}
                />
              </div>
            ))}
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-[11px] text-emerald-400">
              Credentials are encrypted at rest with Fernet and masked in all responses. Never use trading/withdrawal keys.
            </div>
            <Button className="w-full" onClick={() => connectMut.mutate()}>Save Encrypted Connection</Button>
          </div>
        )}
      </Modal>

      <Modal open={!!logsConnId} onClose={() => setLogsConnId(null)} title="Broker Synchronization Logs">
        <div className="space-y-2 text-xs max-h-80 overflow-y-auto">
          {syncLogs.length === 0 ? (
            <p className="text-muted">No sync runs logged for this connection yet.</p>
          ) : (
            syncLogs.map((l: any) => (
              <div key={l.id} className="rounded border border-border p-2.5 space-y-1">
                <div className="flex items-center justify-between">
                  <Badge variant={l.status === "completed" ? "profit" : l.status === "failed" ? "loss" : "warn"}>{l.status}</Badge>
                  <span className="text-[10px] font-mono text-muted">{l.started_at?.slice(0, 19).replace("T", " ")}</span>
                </div>
                <div className="font-mono text-[11px]">fetched: {l.fetched_count} · imported: {l.imported_count} · dupes skipped: {l.skipped_duplicates}</div>
                {l.error_message && <p className="text-[11px] text-loss">{l.error_message}</p>}
              </div>
            ))
          )}
        </div>
      </Modal>
    </div>
  );
}

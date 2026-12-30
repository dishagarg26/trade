"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Plug,
  ShieldCheck,
  RefreshCw,
  Trash2,
  History,
  DownloadCloud,
  Pencil,
  KeyRound,
  Copy,
  Upload,
  Radio,
  Download,
} from "lucide-react";
import { apiFetch, API_BASE } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Label, Modal, Select } from "@/components/ui/primitives";

const VANTAGE_SERVERS = [
  "VantageMarkets-Live 15",
  "VantageMarkets-Live",
  "VantageMarkets-Demo",
  "VantageInternational-Demo",
  "VantageInternational-Live 15",
  "VantageInternational-Live",
  "VantageGlobal-Demo",
];

const STATUS_META: Record<string, { label: string; variant: "profit" | "loss" | "warn" | "accent" | "outline" }> = {
  pending_credentials: { label: "Pending credentials", variant: "outline" },
  configured: { label: "Configured", variant: "warn" },
  connecting: { label: "Connecting", variant: "accent" },
  verified: { label: "Connected and verified", variant: "profit" },
  synchronizing: { label: "Synchronizing", variant: "accent" },
  disconnected: { label: "Disconnected", variant: "loss" },
  auth_failed: { label: "Authentication failed", variant: "loss" },
  error: { label: "Disconnected", variant: "loss" },
};

function fmtUtc(ts: string | null | undefined): string {
  if (!ts) return "Never";
  return `${ts.slice(0, 19).replace("T", " ")} UTC`;
}

export default function BrokersPage() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);
  const [selected, setSelected] = useState<any>(null);
  const [editing, setEditing] = useState<any>(null);
  const [displayName, setDisplayName] = useState("");
  const [accountId, setAccountId] = useState("");
  const [defaultSymbol, setDefaultSymbol] = useState("");
  const [creds, setCreds] = useState<Record<string, string>>({});
  const [logsConnId, setLogsConnId] = useState<string | null>(null);
  const [bridgeConn, setBridgeConn] = useState<any>(null);
  const [generatedKey, setGeneratedKey] = useState<string | null>(null);
  const [ingestUrl, setIngestUrl] = useState<string>("");
  const [eaCode, setEaCode] = useState<string>("");
  const [autoSyncSec, setAutoSyncSec] = useState<number>(0);

  const { data: catalog = [] } = useQuery({
    queryKey: ["broker-catalog"],
    queryFn: () => apiFetch("/api/v1/brokers/catalog"),
  });
  const { data: connections = [] } = useQuery({
    queryKey: ["broker-conns"],
    queryFn: () => apiFetch("/api/v1/brokers/connections"),
    refetchInterval: 15000,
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

  // Real-time auto-sync polling loop for active API-connected brokers
  useEffect(() => {
    if (!autoSyncSec || connections.length === 0) return;
    const timer = setInterval(() => {
      for (const c of connections) {
        if (c.status === "verified" && c.account_id) {
          apiFetch(`/api/v1/brokers/connections/${c.id}/sync`, { method: "POST" })
            .then(() => {
              qc.invalidateQueries({ queryKey: ["broker-conns"] });
              qc.invalidateQueries({ queryKey: ["dashboard-summary"] });
            })
            .catch(() => {});
        }
      }
    }, autoSyncSec * 1000);
    return () => clearInterval(timer);
  }, [autoSyncSec, connections, qc]);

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
    onSuccess: (res: any) => {
      toast({ title: "Broker saved securely", description: res.broker_code.startsWith("mt") ? "Open 'Bridge & Setup' to connect MT4/MT5 in real time." : "Click Test or Sync to verify live API handshake." });
      setSelected(null);
      setCreds({});
      setAccountId("");
      setDefaultSymbol("");
      qc.invalidateQueries({ queryKey: ["broker-conns"] });
      if (res.broker_code === "mt4" || res.broker_code === "mt5") {
        setBridgeConn(res);
        setGeneratedKey(null);
        setEaCode("");
      }
    },
    onError: (e: any) => toast({ title: "Save failed", description: e.message, variant: "error" }),
  });

  const updateMut = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/brokers/connections/${editing.id}`, {
        method: "PUT",
        body: JSON.stringify({
          display_name: displayName,
          account_id: accountId || "",
          credentials: Object.keys(creds).length > 0 ? creds : undefined,
          settings: { default_symbol: defaultSymbol.toUpperCase() },
        }),
      }),
    onSuccess: () => {
      toast({ title: "Connection updated" });
      setEditing(null);
      setCreds({});
      qc.invalidateQueries({ queryKey: ["broker-conns"] });
    },
    onError: (e: any) => toast({ title: "Update failed", description: e.message, variant: "error" }),
  });

  const testConn = async (id: string) => {
    try {
      const res = await apiFetch(`/api/v1/brokers/connections/${id}/test`, { method: "POST" });
      toast({ title: res.ok ? "Connection Verified" : "Connection Status", description: res.message, variant: res.ok ? "success" : "default" });
      qc.invalidateQueries({ queryKey: ["broker-conns"] });
    } catch (e: any) {
      toast({ title: "Test failed", description: e.message, variant: "error" });
    }
  };

  const syncConn = async (id: string) => {
    try {
      const res = await apiFetch(`/api/v1/brokers/connections/${id}/sync`, { method: "POST" });
      toast({
        title: res.ok ? "Sync Completed" : "Sync Status",
        description: `${res.message} (imported: ${res.imported_count ?? 0}, skipped dupes: ${res.skipped_duplicates ?? 0})`,
        variant: res.ok ? "success" : "default",
      });
      qc.invalidateQueries({ queryKey: ["broker-conns"] });
      qc.invalidateQueries({ queryKey: ["trades"] });
      qc.invalidateQueries({ queryKey: ["accounts"] });
      if (logsConnId === id) qc.invalidateQueries({ queryKey: ["broker-logs", id] });
    } catch (e: any) {
      toast({ title: "Sync failed", description: e.message, variant: "error" });
    }
  };

  const generateKey = async (connId: string) => {
    try {
      const res = await apiFetch(`/api/v1/brokers/connections/${connId}/bridge-key`, { method: "POST" });
      setGeneratedKey(res.bridge_key);
      setIngestUrl(res.ingest_url);
      qc.invalidateQueries({ queryKey: ["broker-conns"] });
      toast({ title: "Real-Time Bridge Key Generated", description: "Copy this key now — it is shown only once.", variant: "success" });
    } catch (e: any) {
      toast({ title: "Key generation failed", description: e.message, variant: "error" });
    }
  };

  const downloadAgent = async (connId: string) => {
    const token = typeof window !== "undefined" ? localStorage.getItem("edgeledger_token") : "";
    const url = `${API_BASE}/api/v1/brokers/connections/${connId}/mt5-agent`;
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ bridge_key: generatedKey || "PASTE_YOUR_BRIDGE_KEY_HERE" }),
    });
    const text = await res.text();
    const blob = new Blob([text], { type: "text/x-python" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "edgeledger_mt5_agent.py";
    a.click();
    toast({ title: "Downloaded edgeledger_mt5_agent.py", description: "Run alongside MT5 Desktop on Windows." });
  };

  const loadEaCode = async (connId: string) => {
    const token = typeof window !== "undefined" ? localStorage.getItem("edgeledger_token") : "";
    const url = `${API_BASE}/api/v1/brokers/connections/${connId}/mt-ea`;
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ bridge_key: generatedKey || "PASTE_YOUR_BRIDGE_KEY_HERE" }),
    });
    setEaCode(await res.text());
  };

  const uploadStatement = async (connId: string, e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await apiFetch(`/api/v1/brokers/connections/${connId}/import-statement`, { method: "POST", body: fd });
      toast({ title: res.ok ? "Statement Imported" : "Import Warning", description: res.message, variant: res.ok ? "success" : "default" });
      qc.invalidateQueries({ queryKey: ["broker-conns"] });
      qc.invalidateQueries({ queryKey: ["trades"] });
      qc.invalidateQueries({ queryKey: ["accounts"] });
    } catch (err: any) {
      toast({ title: "Statement import failed", description: err.message, variant: "error" });
    }
  };

  const delConn = (id: string) =>
    apiFetch(`/api/v1/brokers/connections/${id}`, { method: "DELETE" }).then(() => qc.invalidateQueries({ queryKey: ["broker-conns"] }));

  const openEditModal = (c: any) => {
    setEditing(c);
    setDisplayName(c.display_name || "");
    setAccountId(c.account_id || "");
    setDefaultSymbol(c.settings?.default_symbol || "");
    setCreds({});
  };

  const acctName = (id: string | null) => accounts.find((a: any) => a.id === id)?.name;

  return (
    <div className="space-y-5">
      {/* Vibrant Hero Banner */}
      <div className="relative overflow-hidden rounded-2xl border border-indigo-400/25 bg-gradient-to-r from-indigo-500/12 via-cyan-500/10 to-emerald-500/12 p-4 sm:p-5 glass-surface">
        <div className="absolute -right-10 -top-10 h-36 w-36 rounded-full bg-emerald-400/15 blur-3xl pointer-events-none" />
        <div className="relative flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h1 className="text-xl font-extrabold tracking-tight">
              <span className="text-gradient">Broker Integrations</span>
            </h1>
            <p className="text-xs text-muted mt-0.5">Real-time read-only sync via Broker APIs, MT4/MT5 Bridge Agent, MQL EA, or Statement Upload.</p>
          </div>
          <div className="flex items-center gap-3 flex-wrap">
            <div className="flex items-center gap-1.5 text-xs">
              <Radio className={`h-3.5 w-3.5 ${autoSyncSec ? "text-profit animate-pulse" : "text-muted"}`} />
              <Select value={String(autoSyncSec)} onChange={(e) => setAutoSyncSec(Number(e.target.value))} className="h-8 w-36 text-xs">
                <option value="0">Auto-Sync: Off</option>
                <option value="30">Auto-Sync: 30s</option>
                <option value="60">Auto-Sync: 60s</option>
                <option value="300">Auto-Sync: 5m</option>
              </Select>
            </div>
            <Link href="/import" className="text-xs font-medium text-cyan-600 dark:text-cyan-300 hover:underline">Open CSV Importer →</Link>
          </div>
        </div>
      </div>

      {/* Connected */}
      {connections.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Configured Connections ({connections.length})</CardTitle></CardHeader>
          <CardContent className="space-y-2.5 text-xs">
            {connections.map((c: any) => {
              const sm = STATUS_META[c.status] || { label: c.status_label || c.status, variant: "outline" as const };
              const metrics = c.account_metrics;
              const isErrStatus = c.status === "auth_failed" || c.status === "disconnected" || c.status === "error";
              return (
              <div key={c.id} className="flex flex-col sm:flex-row sm:items-start justify-between gap-3 rounded-lg border border-border p-3">
                <div className="space-y-1.5 min-w-0 flex-1">
                  <div className="font-semibold flex items-center gap-2 flex-wrap">
                    {c.display_name}
                    <Badge variant={sm.variant}>{c.status_label || sm.label}</Badge>
                    {c.account_id ? (
                      <Badge variant="outline">Account: {acctName(c.account_id) || "Linked"}</Badge>
                    ) : (
                      <Badge variant="loss">Unlinked — click Edit</Badge>
                    )}
                    {c.bridge_alive ? (
                      <Badge variant="profit">
                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
                        Bridge Active
                      </Badge>
                    ) : c.has_bridge_key && c.last_heartbeat_at ? (
                      <Badge variant="loss">Bridge Disconnected</Badge>
                    ) : c.has_bridge_key ? (
                      <Badge variant="outline">Awaiting Heartbeat</Badge>
                    ) : null}
                    <Badge variant="outline" className="text-[10px]">Read-Only</Badge>
                  </div>
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-[10px] text-muted font-mono">
                    <span>Last sync: {fmtUtc(c.last_sync_at)}</span>
                    <span>Heartbeat: {fmtUtc(c.last_heartbeat_at)}</span>
                    <span>Imported trades: {c.imported_trade_count ?? 0}</span>
                    {c.agent_version && <span>Agent v{c.agent_version}</span>}
                  </div>
                  {metrics && (
                    <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] font-mono bg-elevated border border-border rounded px-2 py-1 w-fit">
                      <span>Balance: <strong>{Number(metrics.balance ?? 0).toLocaleString()} {metrics.currency || ""}</strong></span>
                      <span>Equity: <strong>{Number(metrics.equity ?? 0).toLocaleString()} {metrics.currency || ""}</strong></span>
                      <span>Open positions: <strong>{metrics.open_positions_count ?? (c.open_positions?.length || 0)}</strong></span>
                      {metrics.server && <span className="text-muted">({metrics.server})</span>}
                    </div>
                  )}
                  {c.last_error && (
                    <p className={`text-[11px] max-w-2xl break-words ${isErrStatus ? "text-loss" : "text-muted"}`}>
                      {c.last_error}
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-1.5 shrink-0 flex-wrap">
                  {(c.broker_code === "mt4" || c.broker_code === "mt5") && (
                    <Button size="sm" variant="primary" onClick={() => { setBridgeConn(c); setGeneratedKey(null); setEaCode(""); }}>
                      <KeyRound className="h-3.5 w-3.5" /> Bridge &amp; Setup
                    </Button>
                  )}
                  <Button size="sm" variant="outline" onClick={() => openEditModal(c)}>
                    <Pencil className="h-3.5 w-3.5" /> Edit
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => testConn(c.id)}>
                    <RefreshCw className="h-3.5 w-3.5" /> Test
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => syncConn(c.id)}>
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
              );
            })}
          </CardContent>
        </Card>
      )}

      {/* Catalog */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {catalog.map((b: any) => {
          const stripe =
            b.code === "mt4" || b.code === "mt5"
              ? "from-indigo-500 via-violet-500 to-cyan-400"
              : b.code === "binance" || b.code === "bybit"
              ? "from-amber-400 via-orange-500 to-yellow-400"
              : b.code === "ibkr"
              ? "from-rose-500 via-fuchsia-500 to-violet-500"
              : "from-emerald-500 via-teal-400 to-cyan-400";
          return (
          <Card key={b.code} className="relative overflow-hidden p-4 flex flex-col justify-between gap-3 hover:-translate-y-0.5 transition-all">
            <div className={`absolute top-0 left-0 right-0 h-[3px] bg-gradient-to-r ${stripe}`} />
            <div className="space-y-2 pt-0.5">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold">{b.name}</h3>
                <Badge variant={b.auth_type === "bridge" ? "cyan" : "violet"}>
                  {b.auth_type === "bridge" ? "Live Bridge + Cloud" : "API + CSV"}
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
                setAccountId(accounts[0]?.id || "");
                setDefaultSymbol("");
                setCreds({});
              }}
            >
              <Plug className="h-3.5 w-3.5" /> Configure Adapter
            </Button>
          </Card>
          );
        })}
      </div>

      {/* Add Connection Modal */}
      <Modal open={!!selected} onClose={() => setSelected(null)} title={`Configure ${selected?.name || ""} (Read-Only)`}>
        {selected && (
          <div className="space-y-3 text-xs">
            <p className="text-muted text-[11px]">{selected.docs_note}</p>
            <div><Label>Connection Label</Label><Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} /></div>
            <div>
              <Label>Target Trading Account (required to import trades)</Label>
              <Select value={accountId} onChange={(e) => setAccountId(e.target.value)}>
                <option value="">— Select an account —</option>
                {accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name} ({a.currency})</option>)}
              </Select>
            </div>
            <div>
              <Label>Default Symbol(s) (optional, e.g. BTCUSDT,ETHUSDT — blank auto-discovers Binance)</Label>
              <Input value={defaultSymbol} onChange={(e) => setDefaultSymbol(e.target.value)} placeholder="Auto-discover or BTCUSDT,ETHUSDT" />
            </div>
            {selected.code === "mt5" && (
              <div className="space-y-1.5 rounded-lg border border-border bg-elevated p-2.5">
                <div className="flex items-center justify-between">
                  <Label className="mb-0">Vantage Markets Server Preset</Label>
                  <Badge variant={selected.metaapi_configured ? "profit" : "warn"} className="text-[10px]">
                    {selected.metaapi_configured ? "MetaApi Cloud Ready" : "MetaApi Token Not Set"}
                  </Badge>
                </div>
                <Select
                  value={VANTAGE_SERVERS.includes(creds.server || "") ? creds.server : ""}
                  onChange={(e) => { if (e.target.value) setCreds({ ...creds, server: e.target.value }); }}
                >
                  <option value="">— Select Vantage server or type custom below —</option>
                  {VANTAGE_SERVERS.map((sv) => <option key={sv} value={sv}>{sv}</option>)}
                </Select>
              </div>
            )}
            {selected.required_fields.map((f: any) => (
              <div key={f.key}>
                <Label>{f.label}</Label>
                <Input
                  type={f.type === "password" ? "password" : "text"}
                  name={`broker_${selected.code}_${f.key}`}
                  autoComplete={f.type === "password" ? "new-password" : "off"}
                  value={creds[f.key] || ""}
                  onChange={(e) => setCreds({ ...creds, [f.key]: e.target.value })}
                />
              </div>
            ))}
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-[11px] text-emerald-400">
              Credentials are encrypted at rest with Fernet and masked in all responses. Never enter trading/withdrawal keys.
            </div>
            <Button className="w-full" onClick={() => connectMut.mutate()} disabled={connectMut.isPending}>
              Save Encrypted Connection
            </Button>
          </div>
        )}
      </Modal>

      {/* Edit Connection Modal */}
      <Modal open={!!editing} onClose={() => setEditing(null)} title={`Edit ${editing?.display_name || ""}`}>
        {editing && (
          <div className="space-y-3 text-xs">
            <div><Label>Connection Label</Label><Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} /></div>
            <div>
              <Label>Target Trading Account</Label>
              <Select value={accountId} onChange={(e) => setAccountId(e.target.value)}>
                <option value="">— Unlinked —</option>
                {accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name} ({a.currency})</option>)}
              </Select>
            </div>
            <div>
              <Label>Default Symbol(s) (comma-separated)</Label>
              <Input value={defaultSymbol} onChange={(e) => setDefaultSymbol(e.target.value)} placeholder="BTCUSDT,ETHUSDT" />
            </div>
            <div className="border-t border-border pt-2 space-y-2">
              <div className="text-[11px] text-muted">Update credentials (leave blank to keep existing):</div>
              {editing.broker_code === "mt5" && (
                <div>
                  <Label>Vantage Markets Server Preset</Label>
                  <Select
                    value={VANTAGE_SERVERS.includes(creds.server || "") ? creds.server : ""}
                    onChange={(e) => { if (e.target.value) setCreds({ ...creds, server: e.target.value }); }}
                  >
                    <option value="">— Keep existing or select preset —</option>
                    {VANTAGE_SERVERS.map((sv) => <option key={sv} value={sv}>{sv}</option>)}
                  </Select>
                </div>
              )}
              {(catalog.find((b: any) => b.code === editing.broker_code)?.required_fields || []).map((f: any) => (
                <div key={f.key}>
                  <Label>{f.label}</Label>
                  <Input
                    type={f.type === "password" ? "password" : "text"}
                    name={`edit_${editing.broker_code}_${f.key}`}
                    autoComplete={f.type === "password" ? "new-password" : "off"}
                    placeholder={editing.masked_credentials?.[f.key] || "Not set"}
                    value={creds[f.key] || ""}
                    onChange={(e) => setCreds({ ...creds, [f.key]: e.target.value })}
                  />
                </div>
              ))}
            </div>
            <Button className="w-full" onClick={() => updateMut.mutate()} disabled={updateMut.isPending}>
              Save Changes
            </Button>
          </div>
        )}
      </Modal>

      {/* MT4 / MT5 Real-Time Bridge & Setup Modal */}
      <Modal open={!!bridgeConn} onClose={() => setBridgeConn(null)} title={`Real-Time ${bridgeConn?.broker_code?.toUpperCase()} Bridge & Setup`}>
        {bridgeConn && (
          <div className="space-y-3.5 text-xs">
            {!bridgeConn.account_id && (
              <div className="rounded border border-rose-500/40 bg-rose-500/10 p-2.5 text-[11px] text-rose-400">
                Link a target Trading Account first (click <strong>Edit</strong>) so synced deals are saved to your journal.
              </div>
            )}

            <div className="rounded-lg border border-border p-3 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <div className="font-semibold">Mode 2 (Self-Hosted Windows / VPS): MT5 Bridge Agent</div>
                <Badge variant={bridgeConn.bridge_alive ? "profit" : "outline"} className="text-[10px]">
                  {bridgeConn.bridge_alive ? "Heartbeat Alive" : "No Recent Heartbeat"}
                </Badge>
              </div>
              <p className="text-[11px] text-muted">
                Uses the official <code>MetaTrader5</code> Python library (strictly read-only: <code>account_info()</code>, <code>positions_get()</code>, <code>history_deals_get()</code>) to send heartbeats and deduplicated deals every 15s.
              </p>
              <Button size="sm" onClick={() => generateKey(bridgeConn.id)}>
                <KeyRound className="h-3.5 w-3.5" /> {bridgeConn.has_bridge_key ? "Rotate Bridge Key" : "Generate Bridge Key"}
              </Button>
              {generatedKey && (
                <div className="space-y-2 pt-2">
                  <div className="flex items-center gap-2">
                    <code className="flex-1 rounded bg-canvas px-2 py-1 text-[10px] font-mono break-all border border-border">{generatedKey}</code>
                    <Button size="sm" variant="outline" onClick={() => { navigator.clipboard.writeText(generatedKey); toast({ title: "Bridge key copied" }); }}>
                      <Copy className="h-3 w-3" />
                    </Button>
                  </div>
                  <div className="text-[10px] text-muted font-mono break-all">Webhook: {ingestUrl}</div>
                </div>
              )}
              <div className="flex flex-wrap gap-2 pt-1">
                {bridgeConn.broker_code === "mt5" && (
                  <Button size="sm" variant="secondary" onClick={() => downloadAgent(bridgeConn.id)}>
                    <Download className="h-3.5 w-3.5" /> Download MT5 Python Agent
                  </Button>
                )}
                <Button size="sm" variant="outline" onClick={() => loadEaCode(bridgeConn.id)}>
                  Show {bridgeConn.broker_code.toUpperCase()} EA Code
                </Button>
              </div>
              <div className="rounded bg-canvas border border-border p-2 text-[10px] text-muted font-mono space-y-0.5">
                <div>1. pip install MetaTrader5 httpx</div>
                <div>2. python edgeledger_mt5_agent.py --once  # test connection</div>
                <div>3. python edgeledger_mt5_agent.py         # live 15s sync</div>
                <div className="pt-1 text-foreground/80">Tip: set MT5_TERMINAL_PATH if Vantage MT5 is in a custom folder.</div>
              </div>
              {eaCode && (
                <div className="space-y-1 pt-2">
                  <div className="flex justify-between items-center">
                    <span className="text-[10px] text-muted">MQL Expert Advisor</span>
                    <Button size="sm" variant="outline" onClick={() => { navigator.clipboard.writeText(eaCode); toast({ title: "EA code copied" }); }}>
                      <Copy className="h-3 w-3" /> Copy
                    </Button>
                  </div>
                  <pre className="max-h-40 overflow-auto rounded bg-canvas border border-border p-2 text-[10px] font-mono">{eaCode}</pre>
                </div>
              )}
            </div>

            <div className="rounded-lg border border-border p-3 space-y-1.5 text-[11px] text-muted">
              <div className="flex items-center justify-between gap-2">
                <div className="font-semibold text-foreground">Mode 1 (Cloud Zero-PC): MetaApi Cloud</div>
                <Badge variant={bridgeConn.metaapi_configured ? "profit" : "warn"} className="text-[10px]">
                  {bridgeConn.metaapi_configured ? "Server Configured" : "METAAPI_TOKEN Missing"}
                </Badge>
              </div>
              <p>
                Provisions and deploys your Vantage MT5 account in MetaApi Cloud using only your Server + Login ID + Investor Password (read-only). Set <code>METAAPI_TOKEN</code> in Vercel Environment Variables to enable Mode 1.
              </p>
            </div>

            <div className="rounded-lg border border-border p-3 space-y-2">
              <div className="font-semibold">Option 3 (Instant Fallback): Upload Detailed Statement (HTML)</div>
              <p className="text-[11px] text-muted">
                In MT4/MT5: Account History → Right-click → <strong>Report → HTML</strong>, then upload here.
              </p>
              <label className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border px-3 text-xs font-medium cursor-pointer hover:bg-elevated">
                <Upload className="h-3.5 w-3.5" /> Upload MT HTML Statement
                <input type="file" accept=".htm,.html" className="hidden" onChange={(e) => uploadStatement(bridgeConn.id, e)} />
              </label>
            </div>
          </div>
        )}
      </Modal>

      {/* Sync Logs Modal */}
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
                <div className="font-mono text-[11px]">mode: {l.sync_mode} · fetched: {l.fetched_count} · imported: {l.imported_count} · dupes: {l.skipped_duplicates}</div>
                {l.error_message && <p className="text-[11px] text-loss">{l.error_message}</p>}
              </div>
            ))
          )}
        </div>
      </Modal>
    </div>
  );
}

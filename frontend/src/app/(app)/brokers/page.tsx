"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plug, ShieldCheck, RefreshCw, Trash2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Label, Modal } from "@/components/ui/primitives";

export default function BrokersPage() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);
  const [selected, setSelected] = useState<any>(null);
  const [displayName, setDisplayName] = useState("");
  const [creds, setCreds] = useState<Record<string, string>>({});

  const { data: catalog = [] } = useQuery({
    queryKey: ["broker-catalog"],
    queryFn: () => apiFetch("/api/v1/brokers/catalog"),
  });
  const { data: connections = [] } = useQuery({
    queryKey: ["broker-conns"],
    queryFn: () => apiFetch("/api/v1/brokers/connections"),
  });

  const connectMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/brokers/connections", {
        method: "POST",
        body: JSON.stringify({
          broker_code: selected.code,
          display_name: displayName || selected.name,
          credentials: creds,
          read_only_confirmed: true,
        }),
      }),
    onSuccess: () => {
      toast({ title: "Broker credentials encrypted & saved", description: "Use Test Connection to verify live API handshake." });
      setSelected(null);
      setCreds({});
      qc.invalidateQueries({ queryKey: ["broker-conns"] });
    },
  });

  const testConn = async (id: string) => {
    const res = await apiFetch(`/api/v1/brokers/connections/${id}/test`, { method: "POST" });
    toast({ title: res.ok ? "Connection Verified" : "Connection Status", description: res.message, variant: res.ok ? "success" : "default" });
    qc.invalidateQueries({ queryKey: ["broker-conns"] });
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
                <div className="flex items-center gap-2 shrink-0">
                  <Button size="sm" variant="outline" onClick={() => testConn(c.id)}>
                    <RefreshCw className="h-3.5 w-3.5" /> Test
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
    </div>
  );
}

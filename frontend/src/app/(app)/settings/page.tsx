"use client";

import React, { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Save, Sparkles, Trash2, RefreshCw } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Label, Select } from "@/components/ui/primitives";

export default function SettingsPage() {
  const qc = useQueryClient();
  const { user, token, setAuth, theme, setTheme, toast } = useAppStore();
  const [fullName, setFullName] = useState(user?.full_name || "");
  const [currency, setCurrency] = useState(user?.preferences?.base_currency || "USD");
  const [tz, setTz] = useState(user?.preferences?.timezone || "UTC");
  const [beThresh, setBeThresh] = useState(String(user?.preferences?.breakeven_threshold ?? 0.01));

  const { data: logs = [] } = useQuery({
    queryKey: ["audit-logs"],
    queryFn: () => apiFetch("/api/v1/users/audit-logs?limit=20"),
  });
  const { data: integrations } = useQuery({
    queryKey: ["system-integrations"],
    queryFn: () => apiFetch("/api/v1/system/integrations"),
  });
  const { data: jobsData } = useQuery({
    queryKey: ["background-jobs"],
    queryFn: () => apiFetch("/api/v1/jobs?limit=10"),
  });

  const retryJob = async (id: string) => {
    await apiFetch(`/api/v1/jobs/${id}/run`, { method: "POST" });
    toast({ title: "Job executed" });
    qc.invalidateQueries({ queryKey: ["background-jobs"] });
  };

  const saveProfile = useMutation({
    mutationFn: async () => {
      await apiFetch("/api/v1/users/profile", { method: "PATCH", body: JSON.stringify({ full_name: fullName }) });
      return apiFetch("/api/v1/users/preferences", {
        method: "PATCH",
        body: JSON.stringify({ base_currency: currency, timezone: tz, breakeven_threshold: Number(beThresh), theme }),
      });
    },
    onSuccess: (updated: any) => {
      setAuth(updated, token);
      toast({ title: "Settings saved" });
      qc.invalidateQueries();
    },
  });

  const loadDemo = () =>
    apiFetch("/api/v1/users/demo-data/load", { method: "POST" }).then((r: any) => {
      toast({ title: "Demo data", description: r.message });
      qc.invalidateQueries();
    });

  const clearDemo = () =>
    apiFetch("/api/v1/users/demo-data/clear", { method: "DELETE" }).then((r: any) => {
      toast({ title: "Demo data cleared", description: `Removed ${r.removed_demo_accounts} [DEMO] accounts.` });
      qc.invalidateQueries();
    });

  return (
    <div className="space-y-4 max-w-4xl">
      <div>
        <h1 className="text-xl font-bold tracking-tight">Settings</h1>
        <p className="text-xs text-muted">Profile, preferences, demo data isolation, and security audit logs.</p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Profile &amp; Analytics Preferences</CardTitle>
          <Badge variant={user?.is_email_verified ? "profit" : "warn"}>
            {user?.is_email_verified ? "Email Verified" : "Email Unverified"}
          </Badge>
        </CardHeader>
        <CardContent className="space-y-3 text-xs">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div><Label>Full Name</Label><Input value={fullName} onChange={(e) => setFullName(e.target.value)} /></div>
            <div><Label>Email</Label><Input value={user?.email || ""} disabled /></div>
            <div><Label>Base Currency</Label><Select value={currency} onChange={(e) => setCurrency(e.target.value)}><option>USD</option><option>INR</option><option>EUR</option><option>GBP</option></Select></div>
            <div><Label>Time Zone</Label><Select value={tz} onChange={(e) => setTz(e.target.value)}><option value="UTC">UTC</option><option value="America/New_York">America/New_York</option><option value="Europe/London">Europe/London</option><option value="Asia/Kolkata">Asia/Kolkata</option></Select></div>
            <div><Label>Breakeven Threshold ($)</Label><Input type="number" step="0.01" value={beThresh} onChange={(e) => setBeThresh(e.target.value)} /></div>
            <div><Label>Appearance</Label><Select value={theme} onChange={(e) => setTheme(e.target.value as "dark" | "light")}><option value="dark">Dark (Obsidian)</option><option value="light">Light (Clean Slate)</option></Select></div>
          </div>
          <Button size="sm" onClick={() => saveProfile.mutate()}><Save className="h-3.5 w-3.5" /> Save Preferences</Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Synthetic Demo Data Controls</CardTitle></CardHeader>
        <CardContent className="flex flex-wrap items-center justify-between gap-3 text-xs">
          <p className="text-muted max-w-lg">
            Synthetic demo records live strictly inside isolated <strong>[DEMO]</strong> accounts and never mix with your live trading accounts.
          </p>
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" onClick={loadDemo}><Sparkles className="h-3.5 w-3.5" /> Load Demo</Button>
            <Button size="sm" variant="danger" onClick={clearDemo}><Trash2 className="h-3.5 w-3.5" /> Remove Demo</Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Production Integrations Readiness</CardTitle></CardHeader>
        <CardContent className="grid grid-cols-2 sm:grid-cols-5 gap-2.5 text-xs">
          <div className="rounded-lg border border-border p-2.5">
            <div className="text-[10px] text-muted">Storage</div>
            <div className="font-semibold mt-0.5">{integrations?.storage?.active_provider || "local"}</div>
            <Badge variant={integrations?.storage?.is_permanent ? "profit" : integrations?.storage?.ephemeral_storage_blocked ? "loss" : "warn"} className="mt-1 text-[10px]">
              {integrations?.storage?.is_permanent ? "Permanent" : integrations?.storage?.ephemeral_storage_blocked ? "Uploads Blocked" : "Local Fallback"}
            </Badge>
          </div>
          <div className="rounded-lg border border-border p-2.5">
            <div className="text-[10px] text-muted">Cache / Queue</div>
            <div className="font-semibold mt-0.5 capitalize">{integrations?.cache?.mode || "memory"}</div>
            <Badge variant={integrations?.cache?.redis_connected ? "profit" : "warn"} className="mt-1 text-[10px]">
              {integrations?.cache?.redis_connected ? "Redis Live" : "In-Memory"}
            </Badge>
          </div>
          <div className="rounded-lg border border-border p-2.5">
            <div className="text-[10px] text-muted">Stripe Billing</div>
            <div className="font-semibold mt-0.5">{integrations?.billing?.mode || "unconfigured"}</div>
            <Badge variant={integrations?.billing?.configured ? "profit" : "warn"} className="mt-1 text-[10px]">
              {integrations?.billing?.configured ? "Connected" : "Needs Keys"}
            </Badge>
          </div>
          <div className="rounded-lg border border-border p-2.5">
            <div className="text-[10px] text-muted">LLM Provider</div>
            <div className="font-semibold mt-0.5 truncate">{integrations?.llm?.provider || "statistical"}</div>
            <Badge variant={integrations?.llm?.configured ? "profit" : "warn"} className="mt-1 text-[10px]">
              {integrations?.llm?.configured ? "Live LLM" : "Grounded Stats"}
            </Badge>
          </div>
          <div className="rounded-lg border border-border p-2.5">
            <div className="text-[10px] text-muted">Market Data</div>
            <div className="font-semibold mt-0.5">Binance + Keys</div>
            <Badge variant="profit" className="mt-1 text-[10px]">Crypto Ready</Badge>
          </div>
        </CardContent>
      </Card>

      {(jobsData?.items || []).length > 0 && (
        <Card className="overflow-hidden">
          <CardHeader><CardTitle>Background Jobs Monitor</CardTitle></CardHeader>
          <table className="w-full text-xs">
            <thead className="bg-elevated/50 text-muted">
              <tr>
                <th className="text-left px-4 py-2">Type</th>
                <th className="text-left px-3 py-2">Status</th>
                <th className="text-right px-3 py-2">Attempts</th>
                <th className="text-right px-4 py-2">Action</th>
              </tr>
            </thead>
            <tbody>
              {jobsData.items.map((j: any) => (
                <tr key={j.id} className="border-t border-border/50 text-[11px]">
                  <td className="px-4 py-2 font-mono">{j.job_type}</td>
                  <td className="px-3 py-2">
                    <Badge variant={j.status === "succeeded" ? "profit" : j.status === "failed" ? "loss" : "warn"}>{j.status}</Badge>
                  </td>
                  <td className="px-3 py-2 text-right font-mono">{j.attempts}/{j.max_attempts}</td>
                  <td className="px-4 py-2 text-right">
                    {j.status !== "succeeded" && (
                      <Button size="sm" variant="outline" onClick={() => retryJob(j.id)}>
                        <RefreshCw className="h-3 w-3" /> Run
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <Card className="overflow-hidden">
        <CardHeader><CardTitle>Security Audit Log</CardTitle></CardHeader>
        <table className="w-full text-xs">
          <thead className="bg-elevated/50 text-muted">
            <tr>
              <th className="text-left px-4 py-2">Action</th>
              <th className="text-left px-3 py-2">Entity</th>
              <th className="text-right px-4 py-2">Timestamp</th>
            </tr>
          </thead>
          <tbody>
            {logs.map((l: any) => (
              <tr key={l.id} className="border-t border-border/50 font-mono text-[11px]">
                <td className="px-4 py-2">{l.action}</td>
                <td className="px-3 py-2 text-muted">{l.entity_type}</td>
                <td className="px-4 py-2 text-right text-muted">{l.created_at?.slice(0, 19).replace("T", " ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

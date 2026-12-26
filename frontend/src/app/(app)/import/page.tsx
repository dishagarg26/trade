"use client";

import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Upload, FileSpreadsheet, CheckCircle2, AlertCircle } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Label, Select } from "@/components/ui/primitives";

export default function ImportPage() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<any>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [accountId, setAccountId] = useState("");
  const [timezone, setTimezone] = useState("UTC");
  const [result, setResult] = useState<any>(null);
  const [busy, setBusy] = useState(false);

  const { data: accounts = [] } = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiFetch("/api/v1/accounts"),
  });
  const { data: history = [] } = useQuery({
    queryKey: ["import-history"],
    queryFn: () => apiFetch("/api/v1/imports/history"),
  });

  const handleFile = async (f: File) => {
    setFile(f);
    setResult(null);
    const fd = new FormData();
    fd.append("file", f);
    try {
      const p = await apiFetch("/api/v1/imports/preview", { method: "POST", body: fd });
      setPreview(p);
      setMapping(p.detected_mapping || {});
      if (!accountId && accounts.length > 0) setAccountId(accounts[0].id);
    } catch (err: any) {
      toast({ title: "Preview failed", description: err.message, variant: "error" });
    }
  };

  const runImport = async () => {
    if (!file) return;
    const aid = accountId || accounts[0]?.id;
    if (!aid) {
      toast({ title: "Create a trading account first", variant: "error" });
      return;
    }
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("account_id", aid);
      fd.append("column_mapping", JSON.stringify(mapping));
      fd.append("source_timezone", timezone);
      fd.append("skip_duplicates", "true");
      const res = await apiFetch("/api/v1/imports/execute", { method: "POST", body: fd });
      setResult(res);
      toast({ title: "Import complete", description: `${res.imported_trades} trades imported, ${res.skipped_duplicates} duplicates skipped.` });
      qc.invalidateQueries();
    } catch (err: any) {
      toast({ title: "Import failed", description: err.message, variant: "error" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold tracking-tight">Import Trades (CSV / Excel)</h1>
        <p className="text-xs text-muted">Drag-and-drop upload with automatic column detection, custom mapping, duplicate checks, and TZ normalization.</p>
      </div>

      {/* Dropzone */}
      <Card
        className="p-8 border-dashed border-2 text-center hover:border-accent/60 transition-colors cursor-pointer"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          const f = e.dataTransfer.files?.[0];
          if (f) handleFile(f);
        }}
      >
        <label className="cursor-pointer block">
          <Upload className="h-8 w-8 mx-auto text-accent mb-2" />
          <p className="text-sm font-semibold">{file ? file.name : "Drop your CSV or Excel (.xlsx) file here"}</p>
          <p className="text-xs text-muted mt-1">Supports generic exports, Zerodha tradebooks, MT4/MT5 statements, IBKR, Binance &amp; Bybit CSVs.</p>
          <input type="file" accept=".csv,.xlsx,.xls" className="hidden" onChange={(e) => e.target.files?.[0] && handleFile(e.target.files[0])} />
        </label>
      </Card>

      {/* Mapping & Preview */}
      {preview && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FileSpreadsheet className="h-4 w-4 text-accent" /> Column Mapping ({preview.total_rows} rows detected)
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <Label>Target Trading Account</Label>
                <Select value={accountId || accounts[0]?.id || ""} onChange={(e) => setAccountId(e.target.value)}>
                  {accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}
                </Select>
              </div>
              <div>
                <Label>Source File Time Zone</Label>
                <Select value={timezone} onChange={(e) => setTimezone(e.target.value)}>
                  <option value="UTC">UTC</option>
                  <option value="America/New_York">America/New_York (EST/EDT)</option>
                  <option value="Europe/London">Europe/London (GMT/BST)</option>
                  <option value="Asia/Kolkata">Asia/Kolkata (IST)</option>
                </Select>
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2.5">
              {preview.canonical_fields.map((cf: any) => (
                <div key={cf.key}>
                  <Label>{cf.label} {cf.required && <span className="text-loss">*</span>}</Label>
                  <Select
                    value={mapping[cf.key] || ""}
                    onChange={(e) => setMapping({ ...mapping, [cf.key]: e.target.value })}
                    className="h-8 text-xs"
                  >
                    <option value="">— Ignore —</option>
                    {preview.columns.map((col: string) => <option key={col} value={col}>{col}</option>)}
                  </Select>
                </div>
              ))}
            </div>

            {/* Preview table */}
            <div className="overflow-x-auto rounded-lg border border-border">
              <table className="w-full text-[11px]">
                <thead className="bg-elevated/60 text-muted">
                  <tr>{preview.columns.map((c: string) => <th key={c} className="text-left px-2.5 py-1.5 font-medium">{c}</th>)}</tr>
                </thead>
                <tbody>
                  {preview.preview_rows.slice(0, 5).map((row: any, i: number) => (
                    <tr key={i} className="border-t border-border/50 font-mono">
                      {preview.columns.map((c: string) => <td key={c} className="px-2.5 py-1.5 whitespace-nowrap">{row[c]}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <Button onClick={runImport} disabled={busy}>{busy ? "Importing…" : "Validate & Import Trades"}</Button>
          </CardContent>
        </Card>
      )}

      {result && (
        <Card className="p-4 text-xs space-y-2 border-emerald-500/30 bg-emerald-500/5">
          <div className="flex items-center gap-2 font-semibold text-sm">
            {result.error_count === 0 ? <CheckCircle2 className="h-4 w-4 text-profit" /> : <AlertCircle className="h-4 w-4 text-warn" />}
            Import Result: {result.status.toUpperCase()}
          </div>
          <div className="flex flex-wrap gap-4 font-mono">
            <span>Imported: <strong>{result.imported_trades}</strong></span>
            <span>Duplicates skipped: <strong>{result.skipped_duplicates}</strong></span>
            <span>Errors: <strong>{result.error_count}</strong></span>
          </div>
          {result.errors?.length > 0 && (
            <div className="text-[11px] text-loss space-y-0.5 max-h-32 overflow-y-auto">
              {result.errors.map((e: any, i: number) => <div key={i}>Row {e.row}: {e.error}</div>)}
            </div>
          )}
        </Card>
      )}

      {/* History */}
      <Card className="overflow-hidden">
        <CardHeader><CardTitle>Import History</CardTitle></CardHeader>
        <table className="w-full text-xs">
          <thead className="bg-elevated/50 text-muted">
            <tr>
              <th className="text-left px-4 py-2">File</th>
              <th className="text-left px-3 py-2">Status</th>
              <th className="text-right px-3 py-2">Rows</th>
              <th className="text-right px-3 py-2">Imported</th>
              <th className="text-right px-3 py-2">Skipped</th>
              <th className="text-right px-4 py-2">Errors</th>
            </tr>
          </thead>
          <tbody>
            {history.length === 0 ? (
              <tr><td colSpan={6} className="px-4 py-6 text-center text-muted">No imports yet.</td></tr>
            ) : (
              history.map((j: any) => (
                <tr key={j.id} className="border-t border-border/50 font-mono">
                  <td className="px-4 py-2 font-sans">{j.filename}</td>
                  <td className="px-3 py-2"><Badge variant={j.status === "completed" ? "profit" : j.status === "partial" ? "warn" : "loss"}>{j.status}</Badge></td>
                  <td className="px-3 py-2 text-right">{j.total_rows}</td>
                  <td className="px-3 py-2 text-right text-profit">{j.imported_trades}</td>
                  <td className="px-3 py-2 text-right">{j.skipped_duplicates}</td>
                  <td className="px-4 py-2 text-right text-loss">{j.error_count}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

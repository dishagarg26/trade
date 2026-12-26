"use client";

import React, { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, Input, Select } from "@/components/ui/primitives";
import { cn, formatCurrency, pnlClass } from "@/lib/utils";

export default function TagsPage() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);
  const [name, setName] = useState("");
  const [category, setCategory] = useState("setup");
  const [color, setColor] = useState("#4F6EF7");

  const { data: tags = [] } = useQuery({
    queryKey: ["tags"],
    queryFn: () => apiFetch("/api/v1/tags"),
  });

  const addMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/tags", { method: "POST", body: JSON.stringify({ name, category, color }) }),
    onSuccess: () => { setName(""); toast({ title: "Tag created" }); qc.invalidateQueries({ queryKey: ["tags"] }); },
  });

  const delMut = (id: string) =>
    apiFetch(`/api/v1/tags/${id}`, { method: "DELETE" }).then(() => qc.invalidateQueries({ queryKey: ["tags"] }));

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold tracking-tight">Tags &amp; Performance Attribution</h1>
        <p className="text-xs text-muted">Organize setups, mistakes, emotions, and auto-tagged rules with real P&amp;L impact.</p>
      </div>

      <Card className="p-3.5 flex flex-wrap gap-2 items-center">
        <Input placeholder="New tag name…" value={name} onChange={(e) => setName(e.target.value)} className="w-56 h-8 text-xs" />
        <Select value={category} onChange={(e) => setCategory(e.target.value)} className="w-36 h-8 text-xs">
          <option value="setup">Setup</option>
          <option value="mistake">Mistake</option>
          <option value="emotion">Emotion</option>
          <option value="session">Session</option>
          <option value="custom">Custom</option>
        </Select>
        <Input type="color" value={color} onChange={(e) => setColor(e.target.value)} className="w-10 h-8 p-1" />
        <Button size="sm" onClick={() => name.trim() && addMut.mutate()}><Plus className="h-3.5 w-3.5" /> Add Tag</Button>
      </Card>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        {tags.map((t: any) => (
          <Card key={t.id} className="p-3.5 flex items-center justify-between">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-full" style={{ background: t.color }} />
                <span className="text-sm font-semibold truncate">{t.name}</span>
                <Badge variant="outline" className="text-[10px]">{t.category}</Badge>
              </div>
              <div className="text-[11px] text-muted font-mono mt-1">
                {t.trade_count} trades · {t.win_rate}% WR · <span className={cn(pnlClass(t.net_pnl))}>{formatCurrency(t.net_pnl, "USD", true)}</span>
              </div>
            </div>
            <button onClick={() => delMut(t.id)} className="text-muted hover:text-loss"><Trash2 className="h-4 w-4" /></button>
          </Card>
        ))}
      </div>
    </div>
  );
}

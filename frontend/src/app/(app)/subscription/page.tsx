"use client";

import React, { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

export default function SubscriptionPage() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);
  const [cycle, setCycle] = useState<"monthly" | "yearly">("monthly");

  const { data } = useQuery({
    queryKey: ["subscription"],
    queryFn: () => apiFetch("/api/v1/subscriptions"),
  });

  const changeMut = useMutation({
    mutationFn: (plan_code: string) =>
      apiFetch("/api/v1/subscriptions/change", {
        method: "POST",
        body: JSON.stringify({ plan_code, billing_cycle: cycle }),
      }),
    onSuccess: (res: any) => {
      toast({ title: "Plan updated", description: `Switched to ${res.plan_code.toUpperCase()} (${res.billing_cycle}).` });
      qc.invalidateQueries({ queryKey: ["subscription"] });
    },
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Subscription Management</h1>
          <p className="text-xs text-muted">Choose the tier matching your trading desk workflow.</p>
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-border p-1 bg-surface text-xs">
          <button onClick={() => setCycle("monthly")} className={cn("px-3 py-1 rounded-md", cycle === "monthly" ? "bg-accent text-white" : "text-muted")}>Monthly</button>
          <button onClick={() => setCycle("yearly")} className={cn("px-3 py-1 rounded-md", cycle === "yearly" ? "bg-accent text-white" : "text-muted")}>Yearly (Save 17%)</button>
        </div>
      </div>

      {data?.notice && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-400">
          {data.notice}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {(data?.plans || []).map((p: any) => {
          const isCurrent = data?.current?.plan_code === p.code;
          const price = cycle === "yearly" ? p.yearly_price : p.monthly_price;
          return (
            <Card key={p.code} className={cn("p-5 flex flex-col justify-between gap-4", isCurrent && "border-accent ring-1 ring-accent/40")}>
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-base font-bold">{p.name}</h3>
                  {isCurrent && <Badge variant="accent">Current Plan</Badge>}
                </div>
                <div className="text-2xl font-mono font-bold">
                  ${price}<span className="text-xs font-sans text-muted font-normal">/{cycle === "yearly" ? "yr" : "mo"}</span>
                </div>
                <ul className="space-y-2 text-xs text-muted pt-2 border-t border-border">
                  {p.features.map((f: string) => (
                    <li key={f} className="flex items-start gap-2">
                      <Check className="h-3.5 w-3.5 text-profit shrink-0 mt-0.5" />
                      <span>{f}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <Button
                variant={isCurrent ? "outline" : "primary"}
                disabled={isCurrent}
                onClick={() => changeMut.mutate(p.code)}
              >
                {isCurrent ? "Active" : `Select ${p.name}`}
              </Button>
            </Card>
          );
        })}
      </div>
    </div>
  );
}

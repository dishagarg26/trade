"use client";

import React, { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, ExternalLink, CreditCard } from "lucide-react";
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

  const stripeActive = !!data?.billing_provider_configured;

  const changeMut = useMutation({
    mutationFn: async (plan_code: string) => {
      if (stripeActive && plan_code !== "starter") {
        return apiFetch("/api/v1/subscriptions/checkout-session", {
          method: "POST",
          body: JSON.stringify({ plan_code, billing_cycle: cycle }),
        });
      }
      return apiFetch("/api/v1/subscriptions/change", {
        method: "POST",
        body: JSON.stringify({ plan_code, billing_cycle: cycle }),
      });
    },
    onSuccess: (res: any) => {
      if (res?.url) {
        window.location.href = res.url;
        return;
      }
      toast({ title: "Plan updated", description: `Switched to ${res.plan_code.toUpperCase()} (${res.billing_cycle}).` });
      qc.invalidateQueries({ queryKey: ["subscription"] });
    },
    onError: (e: any) => toast({ title: "Billing update failed", description: e.message, variant: "error" }),
  });

  const openPortal = async () => {
    try {
      const res = await apiFetch("/api/v1/subscriptions/portal-session", { method: "POST" });
      if (res?.url) window.location.href = res.url;
    } catch (e: any) {
      toast({ title: "Customer Portal unavailable", description: e.message, variant: "error" });
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold tracking-tight flex items-center gap-2">
            <CreditCard className="h-5 w-5 text-accent" /> Subscription Management
          </h1>
          <p className="text-xs text-muted">Choose the tier matching your trading desk workflow.</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          {data?.billing_status?.mode && (
            <Badge variant={stripeActive ? "profit" : "warn"}>
              {data.billing_status.mode === "stripe_test"
                ? "Stripe Test Mode"
                : data.billing_status.mode === "stripe_live"
                ? "Stripe Live"
                : "Stripe Unconfigured"}
            </Badge>
          )}
          {data?.current?.has_customer_portal && (
            <Button size="sm" variant="outline" onClick={openPortal}>
              <ExternalLink className="h-3.5 w-3.5" /> Manage Billing Portal
            </Button>
          )}
          <div className="flex items-center gap-1 rounded-lg border border-border p-1 bg-surface text-xs">
            <button onClick={() => setCycle("monthly")} className={cn("px-3 py-1 rounded-md font-medium", cycle === "monthly" ? "bg-[#00D9C0] text-[#06211E] font-semibold" : "text-muted")}>Monthly</button>
            <button onClick={() => setCycle("yearly")} className={cn("px-3 py-1 rounded-md font-medium", cycle === "yearly" ? "bg-[#00D9C0] text-[#06211E] font-semibold" : "text-muted")}>Yearly (Save 17%)</button>
          </div>
        </div>
      </div>

      {data?.notice && (
        <div className={cn(
          "rounded-lg border px-3 py-2 text-[11px]",
          stripeActive ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-400" : "border-amber-500/30 bg-amber-500/10 text-amber-400"
        )}>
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
                disabled={isCurrent || changeMut.isPending}
                onClick={() => changeMut.mutate(p.code)}
              >
                {isCurrent ? "Active" : stripeActive && p.code !== "starter" ? `Checkout ${p.name}` : `Select ${p.name}`}
              </Button>
            </Card>
          );
        })}
      </div>
    </div>
  );
}

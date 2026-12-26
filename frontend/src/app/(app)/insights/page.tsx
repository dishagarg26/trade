"use client";

import React from "react";
import { useQuery } from "@tanstack/react-query";
import { TrendingUp, AlertTriangle, AlertCircle, Info } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { Badge, Card, CardContent } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

export default function InsightsPage() {
  const { data } = useQuery({
    queryKey: ["ai-insights"],
    queryFn: () => apiFetch("/api/v1/ai/insights"),
  });

  const insights = data?.insights || [];
  const iconMap: Record<string, any> = {
    positive: { icon: TrendingUp, cls: "text-profit bg-emerald-500/15" },
    warning: { icon: AlertTriangle, cls: "text-warn bg-amber-500/15" },
    critical: { icon: AlertCircle, cls: "text-loss bg-red-500/15" },
    info: { icon: Info, cls: "text-accent bg-accent/15" },
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold tracking-tight">Performance Insights</h1>
        <p className="text-xs text-muted">Automatically detected edges, leaks, and behavioral flags from verified statistics.</p>
      </div>

      {insights.length === 0 ? (
        <Card className="p-8 text-center text-xs text-muted">
          Log or import closed trades to unlock automated statistical insights.
        </Card>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {insights.map((ins: any, i: number) => {
            const meta = iconMap[ins.severity] || iconMap.info;
            const Icon = meta.icon;
            return (
              <Card key={i} className="p-4 flex gap-3.5">
                <div className={cn("h-9 w-9 rounded-xl flex items-center justify-center shrink-0", meta.cls)}>
                  <Icon className="h-4 w-4" />
                </div>
                <div className="min-w-0">
                  <Badge variant="outline" className="mb-1.5">{ins.category}</Badge>
                  <h3 className="text-sm font-semibold">{ins.title}</h3>
                  <p className="text-xs text-muted mt-1">{ins.detail}</p>
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}

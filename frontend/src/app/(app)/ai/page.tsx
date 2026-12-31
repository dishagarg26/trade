"use client";

import React, { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import Link from "next/link";
import { Send, Sparkles, ShieldCheck, FileText } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { Badge, Button, Card, Input } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

const PROMPTS = [
  "Which strategy has performed best historically?",
  "What mistakes appear most frequently?",
  "Which trading session has my lowest win rate?",
  "Do I frequently violate my own trading rules?",
  "How has my performance changed this month?",
  "Generate my weekly trading review.",
  "Compare my planned risk with realized outcomes.",
];

export default function AIAssistantPage() {
  const qc = useQueryClient();
  const toast = useAppStore((s) => s.toast);
  const [convId, setConvId] = useState<string | null>(null);
  const [input, setInput] = useState("");

  const genReviewMut = useMutation({
    mutationFn: (period: "daily" | "weekly" | "monthly") =>
      apiFetch("/api/v1/ai/review/generate", {
        method: "POST",
        body: JSON.stringify({ period, save_to_journal: true }),
      }),
    onSuccess: (res: any) => {
      toast({ title: `${res.period.toUpperCase()} Review Saved`, description: "Added to your Daily Journal / Notebook from verified DB records." });
    },
  });

  const { data: status } = useQuery({
    queryKey: ["ai-status"],
    queryFn: () => apiFetch("/api/v1/ai/status"),
  });
  const { data: convs = [] } = useQuery({
    queryKey: ["ai-convs"],
    queryFn: () => apiFetch("/api/v1/ai/conversations"),
  });
  const { data: activeConv } = useQuery({
    queryKey: ["ai-conv", convId],
    queryFn: () => apiFetch(`/api/v1/ai/conversations/${convId}`),
    enabled: !!convId,
  });

  const sendMut = useMutation({
    mutationFn: (message: string) =>
      apiFetch("/api/v1/ai/chat", {
        method: "POST",
        body: JSON.stringify({ message, conversation_id: convId }),
      }),
    onSuccess: (res: any) => {
      setConvId(res.conversation_id);
      setInput("");
      qc.invalidateQueries({ queryKey: ["ai-convs"] });
      qc.invalidateQueries({ queryKey: ["ai-conv", res.conversation_id] });
    },
  });

  const messages = activeConv?.messages || [];

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold tracking-tight flex items-center gap-2">
            <Sparkles className="h-5 w-5 text-accent" /> AI Trading Assistant
          </h1>
          <p className="text-xs text-muted">Strictly grounded in your real database records and verified calculations.</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <Button size="sm" variant="outline" onClick={() => genReviewMut.mutate("weekly")} disabled={genReviewMut.isPending}>
            <FileText className="h-3.5 w-3.5" /> Save Weekly Review
          </Button>
          <Badge variant="accent">
            <ShieldCheck className="h-3 w-3" /> {status?.llm_configured ? `LLM: ${status.provider}` : "Verified Statistical Engine"}
          </Badge>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4 min-h-[580px]">
        {/* History */}
        <Card className="p-3 space-y-2">
          <Button variant="outline" size="sm" className="w-full" onClick={() => setConvId(null)}>
            + New Conversation
          </Button>
          <div className="space-y-1 max-h-[480px] overflow-y-auto pt-1">
            {convs.map((c: any) => (
              <button
                key={c.id}
                onClick={() => setConvId(c.id)}
                className={cn(
                  "w-full text-left rounded-lg px-2.5 py-2 text-xs truncate",
                  convId === c.id ? "bg-accent/15 text-accent font-medium" : "text-muted hover:bg-elevated"
                )}
              >
                {c.title}
              </button>
            ))}
          </div>
        </Card>

        {/* Chat */}
        <Card className="lg:col-span-3 flex flex-col">
          <div className="flex-1 overflow-y-auto p-4 space-y-4 max-h-[460px]">
            {messages.length === 0 ? (
              <div className="py-6 space-y-4">
                <p className="text-xs text-muted text-center">Ask any question about your trades, risk, strategies, or psychology:</p>
                <div className="flex flex-wrap gap-2 justify-center max-w-2xl mx-auto">
                  {PROMPTS.map((p) => (
                    <button
                      key={p}
                      onClick={() => sendMut.mutate(p)}
                      className="rounded-lg border border-border bg-canvas px-3 py-1.5 text-xs hover:border-accent hover:text-accent transition-colors"
                    >
                      {p}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((m: any) => (
                <div key={m.id} className={cn("flex", m.role === "user" ? "justify-end" : "justify-start")}>
                  <div
                    className={cn(
                      "max-w-[85%] rounded-2xl px-4 py-2.5 text-xs",
                      m.role === "user"
                        ? "bg-[#00D9C0] text-[#06211E] font-medium"
                        : "bg-elevated border border-border text-foreground prose-edge"
                    )}
                  >
                    {m.role === "user" ? (
                      m.content
                    ) : (
                      <>
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
                        {m.evidence?.closed_trades !== undefined && (
                          <div className="mt-2 pt-1.5 border-t border-border/60 text-[10px] text-muted space-y-1.5">
                            <div className="flex gap-3 flex-wrap">
                              <span>Verified: {m.evidence.closed_trades} closed trades</span>
                              <span>Engine: {m.llm_used}</span>
                            </div>
                            {Array.isArray(m.evidence.evidence_trades) && m.evidence.evidence_trades.length > 0 && (
                              <div className="flex flex-wrap gap-1.5">
                                {m.evidence.evidence_trades.map((et: any) => (
                                  <Link
                                    key={et.id}
                                    href={`/trades/${et.id}`}
                                    className="rounded border border-border bg-canvas px-1.5 py-0.5 hover:border-accent hover:text-accent font-mono"
                                  >
                                    {et.symbol} {et.direction === "long" ? "L" : "S"} ${Number(et.net_pnl).toFixed(0)}
                                  </Link>
                                ))}
                              </div>
                            )}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (input.trim()) sendMut.mutate(input.trim());
            }}
            className="border-t border-border p-3 flex gap-2"
          >
            <Input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask about your best strategy, mistakes, rule adherence, or weekly review…"
            />
            <Button type="submit" disabled={sendMut.isPending}>
              <Send className="h-4 w-4" />
            </Button>
          </form>
        </Card>
      </div>
    </div>
  );
}

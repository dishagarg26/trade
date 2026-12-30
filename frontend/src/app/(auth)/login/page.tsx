"use client";

import React, { useState, useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Button, Card, Input, Label, Badge } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { TrendingUp } from "lucide-react";

export default function LoginPage() {
  const router = useRouter();
  const { setAuth, toast } = useAppStore();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [googleStatus, setGoogleStatus] = useState<{ configured: boolean; auth_url?: string; message?: string } | null>(null);

  useEffect(() => {
    apiFetch("/api/v1/auth/oauth/google/status").then(setGoogleStatus).catch(() => {});
  }, []);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const data = await apiFetch("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setAuth(data.user, data.access_token);
      toast({ title: "Welcome back", description: data.user.full_name || data.user.email });
      router.replace(data.user.onboarding_completed ? "/dashboard" : "/onboarding");
    } catch (err: any) {
      setError(err.message || "Sign in failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <Card className="relative overflow-hidden p-6 sm:p-7">
      <div className="absolute top-0 left-0 right-0 h-1 bg-gradient-to-r from-indigo-500 via-fuchsia-500 to-cyan-400" />
      <div className="flex lg:hidden items-center gap-2 mb-5">
        <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-indigo-500 via-violet-500 to-cyan-400 flex items-center justify-center text-white shadow-[0_6px_18px_-4px_rgba(99,102,241,0.6)]">
          <TrendingUp className="h-4 w-4" />
        </div>
        <span className="font-extrabold text-base text-gradient">EdgeLedger</span>
      </div>
      <h2 className="text-xl font-extrabold tracking-tight">Sign in to <span className="text-gradient">EdgeLedger</span></h2>
      <p className="text-xs text-muted mt-1">Access your trading journal, playbooks, and analytics.</p>

      <form onSubmit={onSubmit} className="mt-5 space-y-4">
        {error && (
          <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-400">
            {error}
          </div>
        )}
        <div>
          <Label htmlFor="email">Email</Label>
          <Input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@desk.com" />
        </div>
        <div>
          <div className="flex items-center justify-between mb-1">
            <Label htmlFor="password" className="mb-0">Password</Label>
            <Link href="/forgot-password" className="text-[11px] text-accent hover:underline">Forgot password?</Link>
          </div>
          <Input id="password" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} placeholder="••••••••" />
        </div>
        <Button type="submit" className="w-full" disabled={loading}>
          {loading ? "Signing in…" : "Sign In"}
        </Button>
      </form>

      <div className="mt-4 pt-4 border-t border-border">
        {googleStatus?.configured && googleStatus.auth_url ? (
          <a href={googleStatus.auth_url} className="w-full inline-flex h-9 items-center justify-center rounded-lg border border-border text-xs font-medium hover:bg-elevated">
            Continue with Google
          </a>
        ) : (
          <div className="flex items-center justify-between rounded-lg border border-border bg-elevated/50 px-3 py-2 text-[11px] text-muted">
            <span>Google OAuth</span>
            <Badge variant="outline">Set env keys to enable</Badge>
          </div>
        )}
      </div>

      <p className="mt-5 text-center text-xs text-muted">
        Don&apos;t have an account?{" "}
        <Link href="/register" className="text-accent font-medium hover:underline">Create account</Link>
      </p>
    </Card>
  );
}

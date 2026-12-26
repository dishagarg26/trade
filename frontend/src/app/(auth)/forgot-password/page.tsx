"use client";

import React, { useState } from "react";
import Link from "next/link";
import { Button, Card, Input, Label } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [devToken, setDevToken] = useState<string | null>(null);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await apiFetch("/api/v1/auth/forgot-password", {
      method: "POST",
      body: JSON.stringify({ email }),
    });
    setDone(res.message);
    if (res.dev_reset_token) setDevToken(res.dev_reset_token);
  };

  return (
    <Card className="p-6">
      <h2 className="text-xl font-bold">Reset your password</h2>
      <p className="text-xs text-muted mt-1">Enter your email to generate a secure password reset token.</p>
      {done ? (
        <div className="mt-4 space-y-3 text-xs">
          <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-emerald-400">{done}</div>
          {devToken && (
            <div className="rounded-lg border border-border bg-elevated p-3">
              <p className="font-semibold mb-1">Dev mode reset token (SMTP not configured):</p>
              <code className="break-all text-[11px] font-mono">{devToken}</code>
              <div className="mt-2">
                <Link href={`/reset-password?token=${encodeURIComponent(devToken)}`} className="text-accent hover:underline font-medium">
                  Proceed to Reset Password →
                </Link>
              </div>
            </div>
          )}
        </div>
      ) : (
        <form onSubmit={onSubmit} className="mt-5 space-y-4">
          <div>
            <Label>Email Address</Label>
            <Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <Button type="submit" className="w-full">Send Reset Token</Button>
        </form>
      )}
      <p className="mt-4 text-center text-xs text-muted">
        <Link href="/login" className="text-accent hover:underline">Back to Sign In</Link>
      </p>
    </Card>
  );
}

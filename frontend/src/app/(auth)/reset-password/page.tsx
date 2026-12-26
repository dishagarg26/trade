"use client";

import React, { useState, Suspense } from "react";
import Link from "next/link";
import { useSearchParams, useRouter } from "next/navigation";
import { Button, Card, Input, Label } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";

function ResetForm() {
  const params = useSearchParams();
  const router = useRouter();
  const toast = useAppStore((s) => s.toast);
  const [token, setToken] = useState(params.get("token") || "");
  const [newPassword, setNewPassword] = useState("");
  const [error, setError] = useState("");

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await apiFetch("/api/v1/auth/reset-password", {
        method: "POST",
        body: JSON.stringify({ token, new_password: newPassword }),
      });
      toast({ title: "Password updated", description: "You can now sign in." });
      router.replace("/login");
    } catch (err: any) {
      setError(err.message);
    }
  };

  return (
    <Card className="p-6">
      <h2 className="text-xl font-bold">Choose a new password</h2>
      <form onSubmit={onSubmit} className="mt-5 space-y-4">
        {error && <div className="rounded-lg bg-red-500/10 border border-red-500/30 p-2.5 text-xs text-red-400">{error}</div>}
        <div>
          <Label>Reset Token</Label>
          <Input required value={token} onChange={(e) => setToken(e.target.value)} />
        </div>
        <div>
          <Label>New Password (min 8 chars)</Label>
          <Input type="password" minLength={8} required value={newPassword} onChange={(e) => setNewPassword(e.target.value)} />
        </div>
        <Button type="submit" className="w-full">Update Password</Button>
      </form>
      <p className="mt-4 text-center text-xs text-muted">
        <Link href="/login" className="text-accent hover:underline">Back to Sign In</Link>
      </p>
    </Card>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense fallback={<div className="text-xs text-muted">Loading…</div>}>
      <ResetForm />
    </Suspense>
  );
}

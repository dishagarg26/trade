"use client";

import React, { useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useAppStore } from "@/lib/store";
import { apiFetch } from "@/lib/api";
import { CheckCircle2, AlertCircle, X } from "lucide-react";

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 20_000, retry: 1, refetchOnWindowFocus: false },
        },
      })
  );

  const { theme, setAuth, setAuthChecked, toasts, dismissToast } = useAppStore();

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);

  useEffect(() => {
    const token = localStorage.getItem("edgeledger_token");
    if (!token) {
      setAuthChecked(true);
      return;
    }
    apiFetch("/api/v1/auth/me")
      .then((user) => setAuth(user, token))
      .catch(() => {
        localStorage.removeItem("edgeledger_token");
        setAuth(null, null);
      });
  }, [setAuth, setAuthChecked]);

  return (
    <QueryClientProvider client={queryClient}>
      {children}
      {/* Toast Stack */}
      <div className="fixed bottom-4 right-4 z-[60] flex flex-col gap-2 max-w-sm">
        {toasts.map((t) => (
          <div
            key={t.id}
            className="flex items-start gap-2.5 rounded-xl border border-border bg-surface px-3.5 py-2.5 shadow-xl text-xs"
          >
            {t.variant === "error" ? (
              <AlertCircle className="h-4 w-4 text-loss shrink-0 mt-0.5" />
            ) : (
              <CheckCircle2 className="h-4 w-4 text-profit shrink-0 mt-0.5" />
            )}
            <div className="flex-1 min-w-0">
              <p className="font-semibold text-foreground">{t.title}</p>
              {t.description && <p className="text-muted mt-0.5">{t.description}</p>}
            </div>
            <button onClick={() => dismissToast(t.id)} className="text-muted hover:text-foreground">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>
    </QueryClientProvider>
  );
}

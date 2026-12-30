"use client";

import React from "react";
import { cn } from "@/lib/utils";

export function Button({
  className,
  variant = "primary",
  size = "md",
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger" | "outline";
  size?: "sm" | "md" | "lg" | "icon";
}) {
  const variants = {
    primary:
      "bg-gradient-to-r from-indigo-500 via-violet-500 to-cyan-500 text-white shadow-[0_6px_20px_-6px_rgba(99,102,241,0.6)] hover:brightness-110 active:scale-[0.98]",
    secondary:
      "bg-elevated text-foreground hover:opacity-90 border border-border hover:border-indigo-400/50 active:scale-[0.98]",
    outline:
      "border border-border bg-surface text-foreground hover:bg-elevated hover:border-indigo-400/50 active:scale-[0.98]",
    ghost: "bg-transparent text-muted hover:text-foreground hover:bg-elevated",
    danger:
      "bg-gradient-to-r from-rose-500 to-pink-600 text-white shadow-[0_6px_18px_-6px_rgba(244,63,94,0.55)] hover:brightness-110 active:scale-[0.98]",
  };
  const sizes = {
    sm: "h-8 px-3 text-xs rounded-lg",
    md: "h-9 px-3.5 text-sm rounded-xl",
    lg: "h-10 px-5 text-sm rounded-xl",
    icon: "h-8 w-8 rounded-lg flex items-center justify-center p-0",
  };
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-1.5 font-medium transition-all duration-150 focus:outline-none focus:ring-2 focus:ring-indigo-400/45 disabled:opacity-50 disabled:pointer-events-none",
        variants[variant],
        sizes[size],
        className
      )}
      {...props}
    />
  );
}

export function Card({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "rounded-2xl border border-border card-aurora",
        className
      )}
      {...props}
    />
  );
}

export function CardHeader({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "flex items-center justify-between px-4 py-3 border-b border-border/80 bg-gradient-to-r from-indigo-500/[0.04] via-transparent to-cyan-500/[0.04] rounded-t-2xl",
        className
      )}
      {...props}
    />
  );
}

export function CardTitle({ className, ...props }: React.HTMLAttributes<HTMLHeadingElement>) {
  return <h3 className={cn("text-sm font-semibold tracking-tight text-foreground", className)} {...props} />;
}

export function CardContent({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("p-4", className)} {...props} />;
}

export function Input({ className, ...props }: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        "h-9 w-full rounded-xl border border-border bg-[var(--bg-input)] px-3 text-sm text-foreground placeholder:text-muted transition-all focus:outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/30",
        className
      )}
      {...props}
    />
  );
}

export function Textarea({ className, ...props }: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      className={cn(
        "w-full rounded-xl border border-border bg-[var(--bg-input)] px-3 py-2 text-sm text-foreground placeholder:text-muted transition-all focus:outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/30",
        className
      )}
      {...props}
    />
  );
}

export function Select({ className, ...props }: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      className={cn(
        "h-9 w-full rounded-xl border border-border bg-[var(--bg-input)] px-3 text-sm text-foreground transition-all focus:outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/30",
        className
      )}
      {...props}
    />
  );
}

export function Label({ className, ...props }: React.LabelHTMLAttributes<HTMLLabelElement>) {
  return <label className={cn("block text-xs font-medium text-muted mb-1", className)} {...props} />;
}

export function Badge({
  className,
  variant = "default",
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & {
  variant?: "default" | "profit" | "loss" | "warn" | "accent" | "cyan" | "violet" | "outline";
}) {
  const styles = {
    default: "bg-elevated text-foreground border border-border/70",
    profit: "bg-emerald-500/15 text-emerald-500 dark:text-emerald-400 border border-emerald-500/30 shadow-[0_0_12px_-4px_rgba(16,185,129,0.5)]",
    loss: "bg-rose-500/15 text-rose-500 dark:text-rose-400 border border-rose-500/30 shadow-[0_0_12px_-4px_rgba(244,63,94,0.45)]",
    warn: "bg-amber-500/15 text-amber-600 dark:text-amber-400 border border-amber-500/30",
    accent: "bg-indigo-500/15 text-indigo-600 dark:text-indigo-300 border border-indigo-400/35",
    cyan: "bg-cyan-500/15 text-cyan-600 dark:text-cyan-300 border border-cyan-400/35",
    violet: "bg-violet-500/15 text-violet-600 dark:text-violet-300 border border-violet-400/35",
    outline: "border border-border text-muted bg-transparent",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium whitespace-nowrap",
        styles[variant],
        className
      )}
      {...props}
    />
  );
}

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        "animate-pulse rounded-xl bg-gradient-to-r from-elevated via-indigo-500/10 to-elevated",
        className
      )}
    />
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon?: React.ReactNode;
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center py-12 px-4 text-center">
      {icon && (
        <div className="mb-3 rounded-2xl bg-gradient-to-br from-indigo-500/15 via-violet-500/15 to-cyan-500/15 border border-indigo-400/25 p-3.5 text-indigo-400 shadow-inner">
          {icon}
        </div>
      )}
      <h4 className="text-sm font-semibold text-foreground">{title}</h4>
      <p className="mt-1 max-w-md text-xs text-muted">{description}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Modal({
  open,
  onClose,
  title,
  children,
  wide,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  wide?: boolean;
}) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/65 p-4 backdrop-blur-md">
      <div
        className={cn(
          "relative w-full overflow-hidden rounded-2xl border border-indigo-400/25 bg-[var(--bg-surface-solid)] shadow-[0_25px_70px_-15px_rgba(99,102,241,0.35)] max-h-[90vh] flex flex-col",
          wide ? "max-w-3xl" : "max-w-lg"
        )}
      >
        <div className="h-1 w-full bg-gradient-to-r from-indigo-500 via-fuchsia-500 to-cyan-400 shrink-0" />
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-border/80">
          <h3 className="text-sm font-semibold text-foreground">{title}</h3>
          <button
            onClick={onClose}
            aria-label="Close modal"
            className="h-7 w-7 rounded-lg flex items-center justify-center text-muted hover:text-foreground hover:bg-elevated transition-colors text-lg leading-none"
          >
            ×
          </button>
        </div>
        <div className="overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  );
}

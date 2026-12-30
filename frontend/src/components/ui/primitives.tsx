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
      "bg-[#00D9C0] text-[#06211E] hover:bg-[#00BFA9] font-semibold active:scale-[0.98]",
    secondary:
      "bg-elevated text-foreground hover:border-border-strong border border-border active:scale-[0.98]",
    outline:
      "border border-border bg-surface text-foreground hover:bg-elevated hover:border-border-strong active:scale-[0.98]",
    ghost: "bg-transparent text-muted hover:text-foreground hover:bg-elevated",
    danger:
      "bg-[#EF4444] text-white hover:bg-[#DC2626] active:scale-[0.98]",
  };
  const sizes = {
    sm: "h-8 px-3 text-xs rounded-lg",
    md: "h-9 px-3.5 text-sm rounded-[10px]",
    lg: "h-10 px-5 text-sm rounded-[10px]",
    icon: "h-8 w-8 rounded-lg flex items-center justify-center p-0",
  };
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-1.5 font-medium transition-colors duration-150 focus:outline-none focus:ring-2 focus:ring-[#00D9C0]/35 disabled:opacity-50 disabled:pointer-events-none",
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
        "rounded-[10px] border border-border bg-surface transition-colors",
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
        "flex items-center justify-between px-4 py-3 border-b border-border rounded-t-[10px]",
        className
      )}
      {...props}
    />
  );
}

export function CardTitle({ className, ...props }: React.HTMLAttributes<HTMLHeadingElement>) {
  return <h3 className={cn("text-[13px] font-semibold tracking-tight text-foreground", className)} {...props} />;
}

export function CardContent({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("p-4", className)} {...props} />;
}

export function Input({ className, ...props }: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        "h-9 w-full rounded-lg border border-border bg-[var(--bg-input)] px-3 text-sm text-foreground placeholder:text-muted transition-colors focus:outline-none focus:border-[#00D9C0] focus:ring-2 focus:ring-[#00D9C0]/25",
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
        "w-full rounded-lg border border-border bg-[var(--bg-input)] px-3 py-2 text-sm text-foreground placeholder:text-muted transition-colors focus:outline-none focus:border-[#00D9C0] focus:ring-2 focus:ring-[#00D9C0]/25",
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
        "h-9 w-full rounded-lg border border-border bg-[var(--bg-input)] px-3 text-sm text-foreground transition-colors focus:outline-none focus:border-[#00D9C0] focus:ring-2 focus:ring-[#00D9C0]/25",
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
  variant?: "default" | "profit" | "loss" | "warn" | "accent" | "outline" | "cyan" | "violet";
}) {
  const styles = {
    default: "bg-elevated text-foreground border border-border",
    profit: "bg-[#22C55E]/15 text-[#16A34A] dark:text-[#22C55E] border border-[#22C55E]/30",
    loss: "bg-[#EF4444]/15 text-[#DC2626] dark:text-[#EF4444] border border-[#EF4444]/30",
    warn: "bg-[#F59E0B]/15 text-[#D97706] dark:text-[#F59E0B] border border-[#F59E0B]/30",
    accent: "bg-[#00D9C0]/15 text-[#008F80] dark:text-[#00D9C0] border border-[#00D9C0]/30",
    cyan: "bg-[#00D9C0]/15 text-[#008F80] dark:text-[#00D9C0] border border-[#00D9C0]/30",
    violet: "bg-indigo-500/15 text-indigo-600 dark:text-indigo-300 border border-indigo-500/30",
    outline: "border border-border text-muted bg-transparent",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-md px-2 py-0.5 text-[11px] font-medium whitespace-nowrap",
        styles[variant],
        className
      )}
      {...props}
    />
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-lg bg-elevated", className)} />;
}

export function Modal({
  open,
  onClose,
  title,
  children,
  wide = false,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  wide?: boolean;
}) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="fixed inset-0 bg-[#05080F]/75 backdrop-blur-sm" onClick={onClose} />
      <div
        className={cn(
          "relative z-10 w-full rounded-xl border border-border bg-[var(--bg-surface-solid)] shadow-2xl max-h-[90vh] flex flex-col overflow-hidden",
          wide ? "max-w-3xl" : "max-w-lg"
        )}
      >
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-border shrink-0">
          <h2 className="text-sm font-semibold text-foreground">{title}</h2>
          <button
            onClick={onClose}
            className="text-muted hover:text-foreground text-xl leading-none px-1.5 rounded-lg hover:bg-elevated transition-colors"
            aria-label="Close"
          >
            ×
          </button>
        </div>
        <div className="p-5 overflow-y-auto">{children}</div>
      </div>
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon: React.ReactNode;
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center py-12 px-6 text-center">
      <div className="mb-3 rounded-xl bg-elevated p-3 text-[#00D9C0] border border-border">
        {icon}
      </div>
      <h3 className="text-sm font-semibold text-foreground">{title}</h3>
      <p className="mt-1 max-w-md text-xs text-muted leading-relaxed">{description}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

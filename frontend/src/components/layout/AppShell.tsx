"use client";

import React, { useEffect } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  LayoutDashboard,
  ListOrdered,
  BookOpen,
  ClipboardCheck,
  Flame,
  CalendarDays,
  FileText,
  BarChart3,
  Target,
  PlayCircle,
  Activity,
  FlaskConical,
  LineChart,
  Sparkles,
  Lightbulb,
  Brain,
  Trophy,
  Wallet,
  Plug,
  Upload,
  Tags,
  Settings,
  CreditCard,
  Users,
  PanelLeftClose,
  PanelLeftOpen,
  Sun,
  Moon,
  LogOut,
  Menu,
  X,
  TrendingUp,
  Plus,
} from "lucide-react";
import { useAppStore } from "@/lib/store";
import { cn } from "@/lib/utils";
import { apiFetch } from "@/lib/api";

const NAV_GROUPS = [
  {
    title: "TRADING JOURNAL",
    dot: "bg-indigo-400 shadow-[0_0_8px_rgba(129,140,248,0.85)]",
    activeBg: "bg-gradient-to-r from-indigo-500/20 via-violet-500/10 to-transparent text-indigo-500 dark:text-indigo-300 border-l-2 border-indigo-400",
    iconActive: "text-indigo-500 dark:text-indigo-300",
    items: [
      { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
      { href: "/trades", label: "All Trades", icon: ListOrdered },
      { href: "/journal", label: "Daily Journal", icon: BookOpen },
      { href: "/routines", label: "Daily Rituals", icon: ClipboardCheck },
      { href: "/progress", label: "Progress Tracker", icon: Flame },
      { href: "/calendar", label: "Trading Calendar", icon: CalendarDays },
      { href: "/notebook", label: "Notebook", icon: FileText },
      { href: "/reports", label: "Reports & Analytics", icon: BarChart3 },
      { href: "/strategies", label: "Strategies & Playbooks", icon: Target },
    ],
  },
  {
    title: "SIMULATION",
    dot: "bg-cyan-400 shadow-[0_0_8px_rgba(34,211,238,0.85)]",
    activeBg: "bg-gradient-to-r from-cyan-500/20 via-sky-500/10 to-transparent text-cyan-600 dark:text-cyan-300 border-l-2 border-cyan-400",
    iconActive: "text-cyan-600 dark:text-cyan-300",
    items: [
      { href: "/live-market", label: "Live Market", icon: Activity },
      { href: "/replay", label: "Trade Replay", icon: PlayCircle },
      { href: "/backtesting", label: "Backtesting Sessions", icon: FlaskConical },
      { href: "/backtesting/analytics", label: "Backtesting Analytics", icon: LineChart },
    ],
  },
  {
    title: "INTELLIGENCE",
    dot: "bg-fuchsia-400 shadow-[0_0_8px_rgba(232,121,249,0.85)]",
    activeBg: "bg-gradient-to-r from-fuchsia-500/20 via-violet-500/10 to-transparent text-fuchsia-600 dark:text-fuchsia-300 border-l-2 border-fuchsia-400",
    iconActive: "text-fuchsia-600 dark:text-fuchsia-300",
    items: [
      { href: "/ai", label: "AI Trading Assistant", icon: Sparkles },
      { href: "/insights", label: "Performance Insights", icon: Lightbulb },
      { href: "/psychology", label: "Psychology Analysis", icon: Brain },
      { href: "/goals", label: "Goals & Challenges", icon: Trophy },
    ],
  },
  {
    title: "MANAGEMENT",
    dot: "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.85)]",
    activeBg: "bg-gradient-to-r from-emerald-500/20 via-teal-500/10 to-transparent text-emerald-600 dark:text-emerald-300 border-l-2 border-emerald-400",
    iconActive: "text-emerald-600 dark:text-emerald-300",
    items: [
      { href: "/accounts", label: "Trading Accounts", icon: Wallet },
      { href: "/brokers", label: "Broker Integrations", icon: Plug },
      { href: "/import", label: "Import Trades", icon: Upload },
      { href: "/tags", label: "Tags", icon: Tags },
      { href: "/sharing", label: "Sharing & Mentors", icon: Users },
      { href: "/settings", label: "Settings", icon: Settings },
      { href: "/subscription", label: "Subscription", icon: CreditCard },
    ],
  },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const {
    user,
    authChecked,
    theme,
    toggleTheme,
    sidebarCollapsed,
    toggleSidebar,
    mobileNavOpen,
    setMobileNavOpen,
    logout,
    toast,
  } = useAppStore();

  useEffect(() => {
    if (authChecked && !user) {
      router.replace("/login");
    }
  }, [authChecked, user, router]);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [pathname, setMobileNavOpen]);

  if (!authChecked) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-canvas">
        <div className="flex flex-col items-center gap-3">
          <div className="h-11 w-11 rounded-2xl bg-brand-gradient flex items-center justify-center text-white glow-accent animate-pulse">
            <TrendingUp className="h-5 w-5" />
          </div>
          <p className="text-xs font-medium text-gradient">Loading EdgeLedger workspace…</p>
        </div>
      </div>
    );
  }

  if (!user) return null;

  const handleLogout = async () => {
    try {
      await apiFetch("/api/v1/auth/logout", { method: "POST" });
    } catch {
      // ignore
    }
    logout();
    toast({ title: "Signed out" });
    router.replace("/login");
  };

  const activeItem = NAV_GROUPS.flatMap((g) => g.items).find(
    (i) => pathname === i.href || (i.href !== "/backtesting" && i.href !== "/dashboard" && pathname.startsWith(i.href + "/"))
  );

  const sidebarContent = (
    <div className="flex h-full flex-col relative">
      {/* Subtle top rainbow edge */}
      <div className="h-[2px] w-full bg-gradient-to-r from-indigo-500 via-fuchsia-500 to-cyan-400 shrink-0" />

      {/* Brand */}
      <div className="flex h-14 items-center justify-between px-3.5 border-b border-border/80 shrink-0">
        <Link href="/dashboard" className="flex items-center gap-2.5 min-w-0 group">
          <div className="h-8 w-8 rounded-xl bg-gradient-to-br from-indigo-500 via-violet-500 to-cyan-400 flex items-center justify-center text-white shrink-0 shadow-[0_6px_18px_-4px_rgba(99,102,241,0.65)] group-hover:scale-105 transition-transform">
            <TrendingUp className="h-4 w-4" />
          </div>
          {!sidebarCollapsed && (
            <div className="min-w-0">
              <div className="text-sm font-extrabold tracking-tight leading-none text-gradient">
                EdgeLedger
              </div>
              <div className="text-[10px] text-muted mt-0.5 truncate">Quant Journal SaaS</div>
            </div>
          )}
        </Link>
        <button
          onClick={toggleSidebar}
          aria-label="Toggle sidebar"
          className="hidden lg:flex h-7 w-7 items-center justify-center rounded-lg text-muted hover:text-foreground hover:bg-elevated transition-colors"
        >
          {sidebarCollapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
        </button>
        <button
          onClick={() => setMobileNavOpen(false)}
          aria-label="Close navigation"
          className="lg:hidden h-7 w-7 flex items-center justify-center rounded-lg text-muted"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Nav links */}
      <nav className="flex-1 overflow-y-auto px-2.5 py-3 space-y-5">
        {NAV_GROUPS.map((group) => (
          <div key={group.title}>
            {!sidebarCollapsed && (
              <div className="px-2.5 mb-1.5 flex items-center gap-2 text-[10px] font-bold tracking-wider text-muted/90 uppercase">
                <span className={cn("h-1.5 w-1.5 rounded-full", group.dot)} />
                {group.title}
              </div>
            )}
            <div className="space-y-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                const active =
                  pathname === item.href ||
                  (item.href !== "/backtesting" && item.href !== "/dashboard" && pathname.startsWith(item.href + "/"));
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    title={sidebarCollapsed ? item.label : undefined}
                    className={cn(
                      "flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[13px] font-medium transition-all duration-150",
                      active
                        ? group.activeBg
                        : "text-muted hover:text-foreground hover:bg-elevated border-l-2 border-transparent"
                    )}
                  >
                    <Icon className={cn("h-4 w-4 shrink-0 transition-colors", active && group.iconActive)} />
                    {!sidebarCollapsed && <span className="truncate">{item.label}</span>}
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {/* User footer */}
      <div className="border-t border-border/80 p-3 shrink-0 bg-gradient-to-r from-indigo-500/[0.05] to-cyan-500/[0.05]">
        <div className="flex items-center gap-2.5">
          <div className="h-9 w-9 rounded-full p-[2px] bg-gradient-to-br from-indigo-500 via-fuchsia-500 to-cyan-400 shrink-0">
            <div className="h-full w-full rounded-full bg-[var(--bg-surface-solid)] text-foreground font-bold text-[11px] flex items-center justify-center">
              {(user.full_name || user.email).slice(0, 2).toUpperCase()}
            </div>
          </div>
          {!sidebarCollapsed && (
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold text-foreground truncate">{user.full_name || "Trader"}</p>
              <p className="text-[11px] text-muted truncate">{user.email}</p>
            </div>
          )}
          {!sidebarCollapsed && (
            <button
              onClick={handleLogout}
              title="Sign out"
              className="p-1.5 rounded-lg text-muted hover:text-loss hover:bg-rose-500/10 transition-colors"
            >
              <LogOut className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-transparent">
      {/* Desktop Sidebar */}
      <aside
        className={cn(
          "hidden lg:block sticky top-0 h-screen border-r border-border/80 glass-surface shrink-0 transition-all duration-200",
          sidebarCollapsed ? "w-[66px]" : "w-[248px]"
        )}
      >
        {sidebarContent}
      </aside>

      {/* Mobile Drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="w-[262px] bg-[var(--bg-surface-solid)] border-r border-border h-full shadow-2xl">
            {sidebarContent}
          </div>
          <div className="flex-1 bg-slate-950/60 backdrop-blur-sm" onClick={() => setMobileNavOpen(false)} />
        </div>
      )}

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 h-14 border-b border-border/80 glass-surface px-4 lg:px-6 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open menu"
              className="lg:hidden p-1.5 rounded-lg text-muted hover:text-foreground hover:bg-elevated"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="flex items-center gap-2 text-xs text-muted truncate">
              <span className="font-bold text-foreground tracking-tight">
                {activeItem?.label || "EdgeLedger"}
              </span>
              <span className="hidden sm:inline-flex items-center rounded-full border border-indigo-400/25 bg-indigo-500/10 px-2 py-0.5 text-[10px] font-mono text-indigo-600 dark:text-indigo-300">
                {user.preferences?.base_currency || "USD"} · {user.preferences?.timezone || "UTC"}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Link
              href="/trades"
              className="hidden sm:inline-flex h-8 items-center gap-1.5 rounded-xl bg-gradient-to-r from-indigo-500 via-violet-500 to-cyan-500 px-3.5 text-xs font-semibold text-white shadow-[0_6px_18px_-6px_rgba(99,102,241,0.65)] hover:brightness-110 active:scale-[0.98] transition-all"
            >
              <Plus className="h-3.5 w-3.5" /> Log Trade
            </Link>
            <button
              onClick={toggleTheme}
              aria-label="Toggle theme"
              className="h-8 w-8 rounded-xl border border-border bg-elevated flex items-center justify-center text-amber-500 dark:text-amber-300 hover:border-indigo-400/50 transition-all"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4 text-indigo-500" />}
            </button>
          </div>
        </header>

        <main className="flex-1 p-4 lg:p-6 max-w-[1600px] w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}

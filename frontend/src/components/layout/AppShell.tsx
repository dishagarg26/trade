"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Home,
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
  ChevronRight,
  SlidersHorizontal,
} from "lucide-react";
import { useAppStore } from "@/lib/store";
import { cn } from "@/lib/utils";
import { apiFetch } from "@/lib/api";

interface NavItem {
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

interface WorkspaceDef {
  id: string;
  shortLabel: string;
  title: string;
  icon: React.ComponentType<{ className?: string }>;
  defaultHref: string;
  matchPrefixes: string[];
  dot: string;
  railActive: string;
  railBar: string;
  activeBg: string;
  iconActive: string;
  items: NavItem[];
}

/**
 * Two-level systematic navigation preserving ALL 24 existing EdgeLedger routes,
 * exact URLs, and the existing Aurora Quant visual identity.
 */
const WORKSPACES: WorkspaceDef[] = [
  {
    id: "home",
    shortLabel: "Home",
    title: "Home",
    icon: Home,
    defaultHref: "/dashboard",
    matchPrefixes: ["/dashboard"],
    dot: "bg-indigo-400 shadow-[0_0_8px_rgba(129,140,248,0.85)]",
    railActive: "bg-indigo-500/15 text-indigo-600 dark:text-indigo-300",
    railBar: "bg-indigo-400",
    activeBg:
      "bg-gradient-to-r from-indigo-500/20 via-violet-500/10 to-transparent text-indigo-600 dark:text-indigo-300 border-l-2 border-indigo-400",
    iconActive: "text-indigo-600 dark:text-indigo-300",
    items: [{ href: "/dashboard", label: "Dashboard", icon: LayoutDashboard }],
  },
  {
    id: "journal",
    shortLabel: "Journal",
    title: "Journal",
    icon: BookOpen,
    defaultHref: "/trades",
    matchPrefixes: ["/trades", "/journal", "/calendar", "/notebook", "/tags"],
    dot: "bg-indigo-400 shadow-[0_0_8px_rgba(129,140,248,0.85)]",
    railActive: "bg-indigo-500/15 text-indigo-600 dark:text-indigo-300",
    railBar: "bg-indigo-400",
    activeBg:
      "bg-gradient-to-r from-indigo-500/20 via-violet-500/10 to-transparent text-indigo-600 dark:text-indigo-300 border-l-2 border-indigo-400",
    iconActive: "text-indigo-600 dark:text-indigo-300",
    items: [
      { href: "/trades", label: "All Trades", icon: ListOrdered },
      { href: "/journal", label: "Daily Journal", icon: BookOpen },
      { href: "/calendar", label: "Trading Calendar", icon: CalendarDays },
      { href: "/notebook", label: "Notebook", icon: FileText },
      { href: "/tags", label: "Tags", icon: Tags },
    ],
  },
  {
    id: "analytics",
    shortLabel: "Analytics",
    title: "Analytics",
    icon: BarChart3,
    defaultHref: "/reports",
    matchPrefixes: ["/reports", "/strategies", "/insights", "/psychology"],
    dot: "bg-violet-400 shadow-[0_0_8px_rgba(167,139,250,0.85)]",
    railActive: "bg-violet-500/15 text-violet-600 dark:text-violet-300",
    railBar: "bg-violet-400",
    activeBg:
      "bg-gradient-to-r from-violet-500/20 via-indigo-500/10 to-transparent text-violet-600 dark:text-violet-300 border-l-2 border-violet-400",
    iconActive: "text-violet-600 dark:text-violet-300",
    items: [
      { href: "/reports", label: "Reports & Analytics", icon: BarChart3 },
      { href: "/strategies", label: "Strategies & Playbooks", icon: Target },
      { href: "/insights", label: "Performance Insights", icon: Lightbulb },
      { href: "/psychology", label: "Psychology Analysis", icon: Brain },
    ],
  },
  {
    id: "progress",
    shortLabel: "Progress",
    title: "Progress",
    icon: Flame,
    defaultHref: "/progress",
    matchPrefixes: ["/routines", "/progress", "/goals"],
    dot: "bg-amber-400 shadow-[0_0_8px_rgba(251,191,36,0.85)]",
    railActive: "bg-amber-500/15 text-amber-600 dark:text-amber-300",
    railBar: "bg-amber-400",
    activeBg:
      "bg-gradient-to-r from-amber-500/20 via-orange-500/10 to-transparent text-amber-600 dark:text-amber-300 border-l-2 border-amber-400",
    iconActive: "text-amber-600 dark:text-amber-300",
    items: [
      { href: "/routines", label: "Daily Rituals", icon: ClipboardCheck },
      { href: "/progress", label: "Progress Tracker", icon: Flame },
      { href: "/goals", label: "Goals & Challenges", icon: Trophy },
    ],
  },
  {
    id: "simulation",
    shortLabel: "Sim",
    title: "Simulation",
    icon: PlayCircle,
    defaultHref: "/replay",
    matchPrefixes: ["/replay", "/backtesting"],
    dot: "bg-cyan-400 shadow-[0_0_8px_rgba(34,211,238,0.85)]",
    railActive: "bg-cyan-500/15 text-cyan-600 dark:text-cyan-300",
    railBar: "bg-cyan-400",
    activeBg:
      "bg-gradient-to-r from-cyan-500/20 via-sky-500/10 to-transparent text-cyan-600 dark:text-cyan-300 border-l-2 border-cyan-400",
    iconActive: "text-cyan-600 dark:text-cyan-300",
    items: [
      { href: "/replay", label: "Trade Replay", icon: PlayCircle },
      { href: "/backtesting", label: "Backtesting Sessions", icon: FlaskConical },
      { href: "/backtesting/analytics", label: "Backtesting Analytics", icon: LineChart },
    ],
  },
  {
    id: "markets",
    shortLabel: "Markets",
    title: "Markets",
    icon: Activity,
    defaultHref: "/live-market",
    matchPrefixes: ["/live-market"],
    dot: "bg-cyan-400 shadow-[0_0_8px_rgba(34,211,238,0.85)]",
    railActive: "bg-cyan-500/15 text-cyan-600 dark:text-cyan-300",
    railBar: "bg-cyan-400",
    activeBg:
      "bg-gradient-to-r from-cyan-500/20 via-sky-500/10 to-transparent text-cyan-600 dark:text-cyan-300 border-l-2 border-cyan-400",
    iconActive: "text-cyan-600 dark:text-cyan-300",
    items: [{ href: "/live-market", label: "Live Market", icon: Activity }],
  },
  {
    id: "intelligence",
    shortLabel: "AI",
    title: "Intelligence",
    icon: Sparkles,
    defaultHref: "/ai",
    matchPrefixes: ["/ai"],
    dot: "bg-fuchsia-400 shadow-[0_0_8px_rgba(232,121,249,0.85)]",
    railActive: "bg-fuchsia-500/15 text-fuchsia-600 dark:text-fuchsia-300",
    railBar: "bg-fuchsia-400",
    activeBg:
      "bg-gradient-to-r from-fuchsia-500/20 via-violet-500/10 to-transparent text-fuchsia-600 dark:text-fuchsia-300 border-l-2 border-fuchsia-400",
    iconActive: "text-fuchsia-600 dark:text-fuchsia-300",
    items: [{ href: "/ai", label: "AI Trading Assistant", icon: Sparkles }],
  },
  {
    id: "management",
    shortLabel: "Manage",
    title: "Management",
    icon: SlidersHorizontal,
    defaultHref: "/accounts",
    matchPrefixes: ["/accounts", "/brokers", "/import", "/sharing", "/settings", "/subscription"],
    dot: "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.85)]",
    railActive: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300",
    railBar: "bg-emerald-400",
    activeBg:
      "bg-gradient-to-r from-emerald-500/20 via-teal-500/10 to-transparent text-emerald-600 dark:text-emerald-300 border-l-2 border-emerald-400",
    iconActive: "text-emerald-600 dark:text-emerald-300",
    items: [
      { href: "/accounts", label: "Trading Accounts", icon: Wallet },
      { href: "/brokers", label: "Broker Integrations", icon: Plug },
      { href: "/import", label: "Import Trades", icon: Upload },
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
    secondarySidebarOpen,
    toggleSecondarySidebar,
    setSecondarySidebarOpen,
    mobileNavOpen,
    setMobileNavOpen,
    logout,
    toast,
  } = useAppStore();

  const [selectedWsOverride, setSelectedWsOverride] = useState<string | null>(null);

  // Hydrate saved secondary sidebar preference after mount to prevent SSR mismatch
  useEffect(() => {
    try {
      const saved = localStorage.getItem("edgeledger_secondary_sidebar");
      if (saved === "closed") setSecondarySidebarOpen(false);
    } catch {
      // ignore storage errors
    }
  }, [setSecondarySidebarOpen]);

  const detectedWorkspace = useMemo(
    () =>
      WORKSPACES.find((w) =>
        w.matchPrefixes.some((p) => pathname === p || pathname.startsWith(p + "/"))
      ) || WORKSPACES[0],
    [pathname]
  );

  useEffect(() => {
    setSelectedWsOverride(null);
    setMobileNavOpen(false);
  }, [pathname, setMobileNavOpen]);

  const activeWorkspace = useMemo(
    () => WORKSPACES.find((w) => w.id === selectedWsOverride) || detectedWorkspace,
    [selectedWsOverride, detectedWorkspace]
  );

  const activeItem = useMemo(() => {
    if (pathname.startsWith("/trades/")) {
      return { href: pathname, label: "Trade Detail", icon: ListOrdered };
    }
    for (const w of WORKSPACES) {
      for (const it of w.items) {
        if (
          pathname === it.href ||
          (it.href !== "/backtesting" && it.href !== "/dashboard" && pathname.startsWith(it.href + "/"))
        ) {
          return it;
        }
      }
    }
    return undefined;
  }, [pathname]);

  useEffect(() => {
    if (authChecked && !user) {
      router.replace("/login");
    }
  }, [authChecked, user, router]);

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

  const renderPrimaryRail = (isMobileDrawer: boolean) => (
    <div className="flex h-full w-[72px] lg:w-[76px] flex-col items-center border-r border-border/80 glass-surface py-3 shrink-0">
      <Link
        href="/dashboard"
        title="EdgeLedger"
        className="h-9 w-9 rounded-xl bg-gradient-to-br from-indigo-500 via-violet-500 to-cyan-400 flex items-center justify-center text-white mb-4 shrink-0 shadow-[0_6px_18px_-4px_rgba(99,102,241,0.65)] hover:scale-105 transition-transform"
      >
        <TrendingUp className="h-4 w-4" />
      </Link>

      <nav className="flex-1 flex flex-col items-center gap-1 w-full px-1.5 overflow-y-auto">
        {WORKSPACES.map((ws) => {
          const Icon = ws.icon;
          const isActive = activeWorkspace.id === ws.id;
          return (
            <button
              key={ws.id}
              type="button"
              onClick={() => {
                setSelectedWsOverride(ws.id);
                if (!isMobileDrawer) {
                  if (!secondarySidebarOpen) toggleSecondarySidebar();
                  if (pathname !== ws.defaultHref) router.push(ws.defaultHref);
                }
              }}
              title={ws.title}
              aria-current={isActive ? "true" : undefined}
              className={cn(
                "relative w-full py-2 rounded-lg flex flex-col items-center justify-center gap-1 transition-all duration-150",
                isActive
                  ? ws.railActive
                  : "text-muted hover:text-foreground hover:bg-elevated"
              )}
            >
              {isActive && (
                <span className={cn("absolute left-0 top-2 bottom-2 w-[3px] rounded-r", ws.railBar)} />
              )}
              <Icon className="h-[18px] w-[18px]" />
              <span className="text-[10px] font-medium leading-none truncate max-w-full">
                {ws.shortLabel}
              </span>
            </button>
          );
        })}
      </nav>

      {/* Compact avatar / sign-out when desktop secondary rail is collapsed */}
      {!isMobileDrawer && !secondarySidebarOpen && (
        <button
          type="button"
          onClick={handleLogout}
          title={`Sign out (${user.email})`}
          aria-label="Sign out"
          className="mt-2 p-2 rounded-lg text-muted hover:text-loss hover:bg-rose-500/10 transition-colors shrink-0"
        >
          <LogOut className="h-4 w-4" />
        </button>
      )}
    </div>
  );

  const renderSecondaryPanel = () => (
    <div className="flex h-full flex-col">
      {/* Brand + active workspace header */}
      <div className="flex h-14 items-center justify-between px-3.5 border-b border-border/80 shrink-0">
        <div className="min-w-0">
          <div className="flex items-center gap-2 min-w-0">
            <span className={cn("h-1.5 w-1.5 rounded-full shrink-0", activeWorkspace.dot)} />
            <span className="text-sm font-extrabold tracking-tight leading-none text-gradient truncate">
              {activeWorkspace.title}
            </span>
          </div>
          <div className="text-[10px] text-muted mt-1 truncate">EdgeLedger · Quant Journal</div>
        </div>
        <button
          type="button"
          onClick={toggleSecondarySidebar}
          aria-label="Collapse sidebar"
          className="hidden lg:flex h-7 w-7 items-center justify-center rounded-lg text-muted hover:text-foreground hover:bg-elevated transition-colors shrink-0"
        >
          <PanelLeftClose className="h-4 w-4" />
        </button>
        <button
          type="button"
          onClick={() => setMobileNavOpen(false)}
          aria-label="Close navigation"
          className="lg:hidden h-7 w-7 flex items-center justify-center rounded-lg text-muted hover:text-foreground shrink-0"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Workspace links */}
      <nav className="flex-1 overflow-y-auto px-2.5 py-3 space-y-0.5">
        {activeWorkspace.items.map((item) => {
          const Icon = item.icon;
          const active =
            pathname === item.href ||
            (item.href !== "/backtesting" &&
              item.href !== "/dashboard" &&
              pathname.startsWith(item.href + "/"));
          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                "flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium transition-all duration-150",
                active
                  ? activeWorkspace.activeBg
                  : "text-muted hover:text-foreground hover:bg-elevated border-l-2 border-transparent"
              )}
            >
              <Icon
                className={cn(
                  "h-4 w-4 shrink-0 transition-colors",
                  active && activeWorkspace.iconActive
                )}
              />
              <span className="truncate">{item.label}</span>
            </Link>
          );
        })}
      </nav>

      {/* User footer (exact original Aurora style) */}
      <div className="border-t border-border/80 p-3 shrink-0 bg-gradient-to-r from-indigo-500/[0.05] to-cyan-500/[0.05]">
        <div className="flex items-center gap-2.5">
          <div className="h-9 w-9 rounded-full p-[2px] bg-gradient-to-br from-indigo-500 via-fuchsia-500 to-cyan-400 shrink-0">
            <div className="h-full w-full rounded-full bg-[var(--bg-surface-solid)] text-foreground font-bold text-[11px] flex items-center justify-center">
              {(user.full_name || user.email).slice(0, 2).toUpperCase()}
            </div>
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-xs font-semibold text-foreground truncate">{user.full_name || "Trader"}</p>
            <p className="text-[11px] text-muted truncate">{user.email}</p>
          </div>
          <button
            type="button"
            onClick={handleLogout}
            title="Sign out"
            className="p-1.5 rounded-lg text-muted hover:text-loss hover:bg-rose-500/10 transition-colors shrink-0"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-transparent">
      {/* Desktop Dual Sidebar */}
      <div className="hidden lg:flex flex-col sticky top-0 h-screen shrink-0">
        {/* Subtle top rainbow edge spanning the dual sidebar */}
        <div className="h-[2px] w-full bg-gradient-to-r from-indigo-500 via-fuchsia-500 to-cyan-400 shrink-0" />
        <div className="flex flex-1 min-h-0">
          {renderPrimaryRail(false)}
          {secondarySidebarOpen && (
            <aside className="w-[224px] h-full border-r border-border/80 glass-surface shrink-0">
              {renderSecondaryPanel()}
            </aside>
          )}
        </div>
      </div>

      {/* Mobile / Tablet Drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="flex flex-col h-full shadow-2xl bg-[var(--bg-surface-solid)]">
            <div className="h-[2px] w-full bg-gradient-to-r from-indigo-500 via-fuchsia-500 to-cyan-400 shrink-0" />
            <div className="flex flex-1 min-h-0">
              {renderPrimaryRail(true)}
              <div className="w-[min(220px,calc(100vw-88px))] border-r border-border h-full bg-[var(--bg-surface-solid)]">
                {renderSecondaryPanel()}
              </div>
            </div>
          </div>
          <div
            className="flex-1 bg-slate-950/60 backdrop-blur-sm"
            onClick={() => setMobileNavOpen(false)}
          />
        </div>
      )}

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 h-14 border-b border-border/80 glass-surface px-4 lg:px-6 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open menu"
              className="lg:hidden p-1.5 rounded-lg text-muted hover:text-foreground hover:bg-elevated shrink-0"
            >
              <Menu className="h-5 w-5" />
            </button>
            {!secondarySidebarOpen && (
              <button
                type="button"
                onClick={toggleSecondarySidebar}
                aria-label="Expand sidebar"
                className="hidden lg:flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-elevated text-muted hover:text-foreground hover:border-indigo-400/50 transition-colors shrink-0"
              >
                <PanelLeftOpen className="h-4 w-4" />
              </button>
            )}
            <div className="flex items-center gap-1.5 text-xs text-muted min-w-0">
              <span className="hidden sm:inline">{activeWorkspace.title}</span>
              <ChevronRight className="hidden sm:inline h-3.5 w-3.5 shrink-0" />
              <span className="font-bold text-foreground tracking-tight truncate">
                {activeItem?.label || "EdgeLedger"}
              </span>
              <span className="hidden md:inline-flex items-center rounded-full border border-indigo-400/25 bg-indigo-500/10 px-2 py-0.5 text-[10px] font-mono text-indigo-600 dark:text-indigo-300 ml-1 shrink-0">
                {user.preferences?.base_currency || "USD"} · {user.preferences?.timezone || "UTC"}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <Link
              href="/trades"
              className="hidden sm:inline-flex h-8 items-center gap-1.5 rounded-xl bg-gradient-to-r from-indigo-500 via-violet-500 to-cyan-500 px-3.5 text-xs font-semibold text-white shadow-[0_6px_18px_-6px_rgba(99,102,241,0.65)] hover:brightness-110 active:scale-[0.98] transition-all whitespace-nowrap"
            >
              <Plus className="h-3.5 w-3.5" /> Log Trade
            </Link>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label="Toggle theme"
              className="h-8 w-8 rounded-xl border border-border bg-elevated flex items-center justify-center text-amber-500 dark:text-amber-300 hover:border-indigo-400/50 transition-all shrink-0"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4 text-indigo-500" />}
            </button>
          </div>
        </header>

        <main className="flex-1 p-4 lg:p-6 max-w-[1600px] w-full mx-auto min-w-0">{children}</main>
      </div>
    </div>
  );
}

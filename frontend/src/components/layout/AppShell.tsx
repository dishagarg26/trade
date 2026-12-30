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
  items: NavItem[];
}

/** Exact UI-only workspace reorganization of existing EdgeLedger routes — zero added/removed features. */
const WORKSPACES: WorkspaceDef[] = [
  {
    id: "home",
    shortLabel: "Home",
    title: "Home",
    icon: Home,
    defaultHref: "/dashboard",
    matchPrefixes: ["/dashboard"],
    items: [
      { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
    ],
  },
  {
    id: "trading_journal",
    shortLabel: "Trading",
    title: "Trading & Journal",
    icon: BookOpen,
    defaultHref: "/trades",
    matchPrefixes: ["/trades", "/journal", "/calendar", "/notebook"],
    items: [
      { href: "/trades", label: "All Trades", icon: ListOrdered },
      { href: "/journal", label: "Daily Journal", icon: BookOpen },
      { href: "/calendar", label: "Trading Calendar", icon: CalendarDays },
      { href: "/notebook", label: "Notebook", icon: FileText },
    ],
  },
  {
    id: "analytics",
    shortLabel: "Analytics",
    title: "Analytics",
    icon: BarChart3,
    defaultHref: "/reports",
    matchPrefixes: ["/reports", "/strategies", "/insights", "/psychology"],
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
    items: [
      { href: "/routines", label: "Daily Rituals", icon: ClipboardCheck },
      { href: "/progress", label: "Progress Tracker", icon: Flame },
      { href: "/goals", label: "Goals & Challenges", icon: Trophy },
      { href: "/goals#targets", label: "Trade Target Planner", icon: Target },
    ],
  },
  {
    id: "simulation",
    shortLabel: "Sim",
    title: "Simulation",
    icon: PlayCircle,
    defaultHref: "/replay",
    matchPrefixes: ["/replay", "/backtesting"],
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
    items: [
      { href: "/live-market", label: "Live Market", icon: Activity },
    ],
  },
  {
    id: "intelligence",
    shortLabel: "AI",
    title: "Intelligence",
    icon: Sparkles,
    defaultHref: "/ai",
    matchPrefixes: ["/ai"],
    items: [
      { href: "/ai", label: "AI Trading Assistant", icon: Sparkles },
    ],
  },
  {
    id: "management",
    shortLabel: "Manage",
    title: "Management",
    icon: SlidersHorizontal,
    defaultHref: "/accounts",
    matchPrefixes: ["/accounts", "/brokers", "/import", "/tags", "/sharing", "/settings", "/subscription"],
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
    secondarySidebarOpen,
    toggleSecondarySidebar,
    mobileNavOpen,
    setMobileNavOpen,
    logout,
    toast,
  } = useAppStore();

  const [selectedWsOverride, setSelectedWsOverride] = useState<string | null>(null);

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
    for (const w of WORKSPACES) {
      for (const it of w.items) {
        if (it.href.includes("#")) continue;
        if (pathname === it.href || (it.href !== "/backtesting" && it.href !== "/dashboard" && pathname.startsWith(it.href + "/"))) {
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
          <div className="h-10 w-10 rounded-[10px] bg-[#00D9C0] text-[#06211E] flex items-center justify-center">
            <TrendingUp className="h-5 w-5" />
          </div>
          <p className="text-xs font-medium text-muted">Loading EdgeLedger workspace…</p>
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

  const primaryRail = (
    <div className="flex h-full w-[78px] flex-col items-center bg-sidebar-primary border-r border-border py-3 shrink-0">
      <Link
        href="/dashboard"
        title="EdgeLedger"
        className="h-9 w-9 rounded-[10px] bg-[#00D9C0] text-[#06211E] flex items-center justify-center mb-4 shrink-0 hover:bg-[#00BFA9] transition-colors"
      >
        <TrendingUp className="h-5 w-5 stroke-[2.25]" />
      </Link>

      <nav className="flex-1 flex flex-col items-center gap-1 w-full px-1.5 overflow-y-auto">
        {WORKSPACES.map((ws) => {
          const Icon = ws.icon;
          const isActive = activeWorkspace.id === ws.id;
          return (
            <button
              key={ws.id}
              onClick={() => {
                setSelectedWsOverride(ws.id);
                if (!secondarySidebarOpen) toggleSecondarySidebar();
                if (pathname !== ws.defaultHref) router.push(ws.defaultHref);
              }}
              title={ws.title}
              className={cn(
                "relative w-full py-2 rounded-lg flex flex-col items-center justify-center gap-1 transition-colors",
                isActive
                  ? "bg-[#00D9C0]/12 text-[#008F80] dark:text-[#00D9C0]"
                  : "text-muted hover:text-foreground hover:bg-elevated"
              )}
            >
              {isActive && (
                <span className="absolute left-0 top-2 bottom-2 w-[3px] rounded-r bg-[#00D9C0]" />
              )}
              <Icon className="h-[18px] w-[18px]" />
              <span className="text-[10px] font-medium leading-none">{ws.shortLabel}</span>
            </button>
          );
        })}
      </nav>
    </div>
  );

  const secondaryPanel = (
    <div className="flex h-full flex-col bg-sidebar">
      {/* Workspace header */}
      <div className="flex h-14 items-center justify-between px-4 border-b border-border shrink-0">
        <div className="min-w-0">
          <div className="text-xs font-bold tracking-tight text-foreground truncate">{activeWorkspace.title}</div>
          <div className="text-[10px] text-muted truncate">EdgeLedger</div>
        </div>
        <button
          onClick={toggleSecondarySidebar}
          aria-label="Collapse sidebar"
          className="hidden lg:flex h-7 w-7 items-center justify-center rounded-lg text-muted hover:text-foreground hover:bg-elevated transition-colors"
        >
          <PanelLeftClose className="h-3.5 w-3.5" />
        </button>
        <button
          onClick={() => setMobileNavOpen(false)}
          aria-label="Close navigation"
          className="lg:hidden h-7 w-7 flex items-center justify-center rounded-lg text-muted hover:text-foreground"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Workspace links */}
      <nav className="flex-1 overflow-y-auto px-2.5 py-3 space-y-0.5">
        {activeWorkspace.items.map((item) => {
          const Icon = item.icon;
          const isHashLink = item.href.includes("#");
          const active =
            !isHashLink &&
            (pathname === item.href ||
              (item.href !== "/backtesting" && item.href !== "/dashboard" && pathname.startsWith(item.href + "/")));
          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                "flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12.5px] font-medium transition-colors",
                active
                  ? "bg-[#00D9C0]/12 text-[#008F80] dark:text-[#00D9C0]"
                  : "text-muted hover:text-foreground hover:bg-elevated"
              )}
            >
              <Icon className={cn("h-4 w-4 shrink-0", active && "text-[#00A896] dark:text-[#00D9C0]")} />
              <span className="truncate">{item.label}</span>
            </Link>
          );
        })}
      </nav>

      {/* User footer (preserved from original) */}
      <div className="border-t border-border p-3 shrink-0">
        <div className="flex items-center gap-2.5">
          <div className="h-8 w-8 rounded-full border border-[#00D9C0]/40 bg-[#00D9C0]/15 text-[#008F80] dark:text-[#00D9C0] font-bold text-[10px] flex items-center justify-center shrink-0">
            {(user.full_name || user.email).slice(0, 2).toUpperCase()}
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-xs font-semibold text-foreground truncate">{user.full_name || "Trader"}</p>
            <p className="text-[10px] text-muted truncate">{user.email}</p>
          </div>
          <button
            onClick={handleLogout}
            title="Sign out"
            className="p-1.5 rounded-lg text-muted hover:text-[#EF4444] hover:bg-elevated transition-colors"
          >
            <LogOut className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-canvas text-foreground">
      {/* Desktop Dual Sidebar */}
      <div className="hidden lg:flex sticky top-0 h-screen shrink-0">
        {primaryRail}
        {secondarySidebarOpen && (
          <aside className="w-[224px] h-full border-r border-border shrink-0">
            {secondaryPanel}
          </aside>
        )}
      </div>

      {/* Mobile / Tablet Drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="flex h-full shadow-2xl">
            {primaryRail}
            <div className="w-[224px] border-r border-border bg-sidebar h-full">
              {secondaryPanel}
            </div>
          </div>
          <div className="flex-1 bg-[#05080F]/70 backdrop-blur-sm" onClick={() => setMobileNavOpen(false)} />
        </div>
      )}

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 h-14 border-b border-border bg-sidebar px-4 lg:px-5 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open menu"
              className="lg:hidden h-8 w-8 flex items-center justify-center rounded-lg border border-border bg-surface text-muted hover:text-foreground shrink-0"
            >
              <Menu className="h-4 w-4" />
            </button>
            {!secondarySidebarOpen && (
              <button
                onClick={toggleSecondarySidebar}
                aria-label="Expand sidebar"
                className="hidden lg:flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-surface text-muted hover:text-foreground shrink-0"
              >
                <PanelLeftOpen className="h-4 w-4" />
              </button>
            )}
            <div className="flex items-center gap-1.5 text-xs text-muted min-w-0">
              <span className="hidden sm:inline">{activeWorkspace.title}</span>
              <ChevronRight className="hidden sm:inline h-3.5 w-3.5 shrink-0" />
              <span className="font-semibold text-sm text-foreground tracking-tight truncate">
                {activeItem?.label || "EdgeLedger"}
              </span>
              <span className="hidden md:inline-flex items-center rounded-md border border-border bg-elevated px-2 py-0.5 text-[10px] font-mono text-muted ml-1">
                {user.preferences?.base_currency || "USD"} · {user.preferences?.timezone || "UTC"}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <Link
              href="/trades"
              className="hidden sm:inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#00D9C0] hover:bg-[#00BFA9] px-3.5 text-xs font-semibold text-[#06211E] whitespace-nowrap transition-colors"
            >
              <Plus className="h-3.5 w-3.5" /> Log Trade
            </Link>
            <button
              onClick={toggleTheme}
              aria-label="Toggle theme"
              className="h-8 w-8 rounded-lg border border-border bg-surface flex items-center justify-center hover:border-border-strong transition-colors"
            >
              {theme === "dark" ? <Sun className="h-4 w-4 text-[#F59E0B]" /> : <Moon className="h-4 w-4 text-slate-700" />}
            </button>
          </div>
        </header>

        <main className="flex-1 p-4 lg:p-5 max-w-[1680px] w-full mx-auto min-w-0">{children}</main>
      </div>
    </div>
  );
}

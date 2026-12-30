"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  Home,
  ArrowLeftRight,
  BookOpen,
  BarChart3,
  Target,
  PlayCircle,
  Activity,
  Settings,
  LayoutDashboard,
  Wallet,
  ListOrdered,
  FileText,
  CalendarDays,
  ClipboardCheck,
  Sunrise,
  FileBarChart2,
  Moon,
  Sun,
  Crosshair,
  Brain,
  Sparkles,
  Lightbulb,
  Flame,
  Trophy,
  FlaskConical,
  LineChart,
  Plug,
  Upload,
  Users,
  CreditCard,
  Shield,
  Tags,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Bell,
  Plus,
  LogOut,
  Menu,
  X,
  TrendingUp,
  ChevronRight,
  ChevronDown,
  Eye,
  Wifi,
  WifiOff,
  CheckSquare,
} from "lucide-react";
import { useAppStore } from "@/lib/store";
import { cn } from "@/lib/utils";
import { apiFetch } from "@/lib/api";

interface SubLink {
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  matchPath?: string;
}

interface WorkspaceDef {
  id: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  defaultHref: string;
  matchPrefixes: string[];
  sections: {
    heading?: string;
    items: SubLink[];
  }[];
}

const WORKSPACES: WorkspaceDef[] = [
  {
    id: "home",
    label: "Home",
    icon: Home,
    defaultHref: "/dashboard",
    matchPrefixes: ["/dashboard"],
    sections: [
      {
        heading: "Overview",
        items: [
          { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
          { href: "/accounts", label: "Trading Accounts", icon: Wallet },
          { href: "/trades", label: "Trade Activity", icon: ListOrdered },
          { href: "/reports", label: "Performance Overview", icon: BarChart3 },
        ],
      },
      {
        heading: "Quick Access",
        items: [
          { href: "/goals#targets", matchPath: "/goals", label: "Trade Targets", icon: Target },
          { href: "/routines", label: "Daily Routines", icon: ClipboardCheck },
          { href: "/notebook", label: "Notebook", icon: FileText },
          { href: "/strategies", label: "Playbooks", icon: Crosshair },
        ],
      },
    ],
  },
  {
    id: "trading",
    label: "Trading",
    icon: ArrowLeftRight,
    defaultHref: "/trades",
    matchPrefixes: ["/trades", "/calendar"],
    sections: [
      {
        heading: "Execution",
        items: [
          { href: "/trades", label: "All Trades", icon: ListOrdered },
          { href: "/trades?view=day", matchPath: "/trades", label: "Day View", icon: CalendarDays },
          { href: "/trades?view=week", matchPath: "/trades", label: "Week View", icon: CalendarDays },
          { href: "/calendar", label: "Trading Calendar", icon: CalendarDays },
          { href: "/trades?review=unreviewed", matchPath: "/trades", label: "Trade Review", icon: CheckSquare },
        ],
      },
    ],
  },
  {
    id: "journal",
    label: "Journal",
    icon: BookOpen,
    defaultHref: "/notebook",
    matchPrefixes: ["/notebook", "/journal", "/routines"],
    sections: [
      {
        heading: "Reflection",
        items: [
          { href: "/notebook", label: "Notebook", icon: FileText },
          { href: "/journal", label: "Daily Journal", icon: BookOpen },
          { href: "/routines?tab=start", matchPath: "/routines", label: "Start My Day", icon: Sunrise },
          { href: "/routines?tab=report", matchPath: "/routines", label: "Daily Report Card", icon: FileBarChart2 },
          { href: "/routines?tab=eod", matchPath: "/routines", label: "End-of-Day Review", icon: Moon },
        ],
      },
    ],
  },
  {
    id: "analytics",
    label: "Analytics",
    icon: BarChart3,
    defaultHref: "/reports",
    matchPrefixes: ["/reports", "/strategies", "/psychology", "/ai", "/insights"],
    sections: [
      {
        heading: "Edge & Intelligence",
        items: [
          { href: "/reports", label: "Performance Reports", icon: BarChart3 },
          { href: "/strategies", label: "Strategies & Playbooks", icon: Crosshair },
          { href: "/psychology", label: "Psychology Analysis", icon: Brain },
          { href: "/ai", label: "AI Trading Assistant", icon: Sparkles },
          { href: "/insights", label: "Performance Insights", icon: Lightbulb },
        ],
      },
    ],
  },
  {
    id: "progress",
    label: "Progress",
    icon: Target,
    defaultHref: "/progress",
    matchPrefixes: ["/progress", "/goals"],
    sections: [
      {
        heading: "Development",
        items: [
          { href: "/goals#targets", matchPath: "/goals", label: "Trade Target Planner", icon: Target },
          { href: "/progress", label: "Progress Tracker", icon: Flame },
          { href: "/progress?tab=tracker", matchPath: "/progress", label: "Habit Tracker", icon: CheckSquare },
          { href: "/goals", label: "Goals & Challenges", icon: Trophy },
        ],
      },
    ],
  },
  {
    id: "simulation",
    label: "Simulation",
    icon: PlayCircle,
    defaultHref: "/replay",
    matchPrefixes: ["/replay", "/backtesting"],
    sections: [
      {
        heading: "Practice Lab",
        items: [
          { href: "/replay", label: "Trade Replay", icon: PlayCircle },
          { href: "/backtesting", label: "Backtesting Sessions", icon: FlaskConical },
          { href: "/backtesting/analytics", label: "Backtesting Analytics", icon: LineChart },
        ],
      },
    ],
  },
  {
    id: "markets",
    label: "Markets",
    icon: Activity,
    defaultHref: "/live-market",
    matchPrefixes: ["/live-market"],
    sections: [
      {
        heading: "Live Feeds",
        items: [
          { href: "/live-market", label: "Live Market", icon: Activity },
          { href: "/live-market?provider=mt5", matchPath: "/live-market", label: "MT5 Market Data", icon: Wifi },
          { href: "/live-market?panel=watchlist", matchPath: "/live-market", label: "Watchlist", icon: Eye },
          { href: "/trades?status=open", matchPath: "/trades", label: "Open Positions", icon: ListOrdered },
        ],
      },
    ],
  },
  {
    id: "settings",
    label: "Settings",
    icon: Settings,
    defaultHref: "/settings",
    matchPrefixes: ["/settings", "/accounts", "/brokers", "/import", "/sharing", "/subscription", "/tags"],
    sections: [
      {
        heading: "Workspace",
        items: [
          { href: "/settings", label: "Profile", icon: Settings },
          { href: "/accounts", label: "Trading Accounts", icon: Wallet },
          { href: "/brokers", label: "Broker Integrations", icon: Plug },
          { href: "/import", label: "Import Trades", icon: Upload },
          { href: "/tags", label: "Tags", icon: Tags },
          { href: "/sharing", label: "Mentor Sharing", icon: Users },
          { href: "/subscription", label: "Subscription", icon: CreditCard },
          { href: "/settings?tab=security", matchPath: "/settings", label: "Security", icon: Shield },
        ],
      },
    ],
  },
];

function computeDateRange(preset: string): { from: string; to: string } {
  if (!preset || preset === "all") return { from: "", to: "" };
  const now = new Date();
  const iso = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  const to = iso(now);
  if (preset === "today") return { from: to, to };
  if (preset === "7d") return { from: iso(new Date(now.getTime() - 6 * 86400000)), to };
  if (preset === "30d") return { from: iso(new Date(now.getTime() - 29 * 86400000)), to };
  if (preset === "90d") return { from: iso(new Date(now.getTime() - 89 * 86400000)), to };
  if (preset === "ytd") return { from: `${now.getFullYear()}-01-01`, to };
  return { from: "", to: "" };
}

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
    filters,
    setFilter,
    logout,
    toast,
  } = useAppStore();

  const [selectedWsOverride, setSelectedWsOverride] = useState<string | null>(null);
  const [searchText, setSearchText] = useState("");
  const [datePreset, setDatePreset] = useState("all");

  // Fetch accounts for global top-header selector & live MT5 status for sidebar footer
  const { data: accounts = [] } = useQuery({
    queryKey: ["accounts"],
    queryFn: () => apiFetch("/api/v1/accounts"),
    enabled: Boolean(user),
    staleTime: 60_000,
  });

  const { data: brokerConns = [] } = useQuery({
    queryKey: ["brokers-connections-status"],
    queryFn: () => apiFetch("/api/v1/brokers/connections"),
    enabled: Boolean(user),
    staleTime: 30_000,
    refetchInterval: 60_000,
  });

  const mt5Conn = useMemo(
    () => (Array.isArray(brokerConns) ? brokerConns.find((c: any) => c.broker_code === "mt5") : null),
    [brokerConns]
  );

  const detectedWorkspace = useMemo(() => {
    return (
      WORKSPACES.find((w) =>
        w.matchPrefixes.some((p) => pathname === p || pathname.startsWith(p + "/"))
      ) || WORKSPACES[0]
    );
  }, [pathname]);

  useEffect(() => {
    setSelectedWsOverride(null);
    setMobileNavOpen(false);
  }, [pathname, setMobileNavOpen]);

  const activeWorkspace = useMemo(
    () => WORKSPACES.find((w) => w.id === selectedWsOverride) || detectedWorkspace,
    [selectedWsOverride, detectedWorkspace]
  );

  const activePageTitle = useMemo(() => {
    for (const w of WORKSPACES) {
      for (const sec of w.sections) {
        for (const it of sec.items) {
          const base = it.href.split("?")[0].split("#")[0];
          if (pathname === base) return it.label;
        }
      }
    }
    return activeWorkspace.label;
  }, [pathname, activeWorkspace]);

  useEffect(() => {
    if (authChecked && !user) {
      router.replace("/login");
    }
  }, [authChecked, user, router]);

  if (!authChecked) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-canvas">
        <div className="flex flex-col items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-[#00D9C0] text-[#06211E] flex items-center justify-center">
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

  const handleDatePresetChange = (preset: string) => {
    setDatePreset(preset);
    const { from, to } = computeDateRange(preset);
    setFilter("date_from", from);
    setFilter("date_to", to);
  };

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = searchText.trim();
    if (q) {
      setFilter("symbol", q.toUpperCase());
      router.push(`/trades?symbol=${encodeURIComponent(q.toUpperCase())}`);
    }
  };

  const mt5Connected = mt5Conn && (mt5Conn.status === "verified" || mt5Conn.bridge_active);
  const mt5Label = !mt5Conn
    ? "MT5 Not Linked"
    : mt5Connected
    ? "MT5 Verified"
    : mt5Conn.status === "syncing"
    ? "MT5 Syncing"
    : "MT5 Disconnected";

  const secondaryPanel = (
    <div className="flex h-full flex-col bg-sidebar">
      {/* Workspace Title */}
      <div className="h-14 px-4 flex items-center justify-between border-b border-border shrink-0">
        <div className="min-w-0">
          <div className="text-xs font-bold tracking-tight text-foreground truncate">{activeWorkspace.label}</div>
          <div className="text-[10px] text-muted truncate">EdgeLedger Workspace</div>
        </div>
        <button
          onClick={toggleSecondarySidebar}
          aria-label="Collapse secondary sidebar"
          className="hidden lg:flex h-7 w-7 items-center justify-center rounded-lg text-muted hover:text-foreground hover:bg-elevated transition-colors"
        >
          <PanelLeftClose className="h-3.5 w-3.5" />
        </button>
        <button
          onClick={() => setMobileNavOpen(false)}
          aria-label="Close menu"
          className="lg:hidden h-7 w-7 flex items-center justify-center rounded-lg text-muted hover:text-foreground"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Sub-navigation Links */}
      <nav className="flex-1 overflow-y-auto px-2.5 py-3 space-y-4">
        {activeWorkspace.sections.map((sec, idx) => (
          <div key={sec.heading || idx}>
            {sec.heading && (
              <div className="px-2.5 mb-1.5 text-[10px] font-semibold tracking-wider text-muted uppercase">
                {sec.heading}
              </div>
            )}
            <div className="space-y-0.5">
              {sec.items.map((item) => {
                const Icon = item.icon;
                const cleanHref = item.href.split("?")[0].split("#")[0];
                const active = pathname === cleanHref && !item.href.includes("?") && !item.href.includes("#");
                return (
                  <Link
                    key={item.href + item.label}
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
            </div>
          </div>
        ))}
      </nav>

      {/* Live MT5 Status Footer */}
      <div className="p-3 border-t border-border shrink-0 space-y-2.5">
        <Link
          href="/brokers"
          className="flex items-center gap-2 rounded-lg border border-border bg-surface px-2.5 py-2 hover:border-[#00D9C0]/50 transition-colors"
        >
          {mt5Connected ? (
            <Wifi className="h-3.5 w-3.5 text-[#22C55E] shrink-0" />
          ) : (
            <WifiOff className="h-3.5 w-3.5 text-muted shrink-0" />
          )}
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-semibold text-foreground leading-none flex items-center gap-1.5">
              <span className={cn("h-1.5 w-1.5 rounded-full shrink-0", mt5Connected ? "bg-[#22C55E]" : "bg-[#94A3B8]")} />
              <span className="truncate">{mt5Label}</span>
            </div>
            <div className="text-[10px] text-muted mt-0.5 truncate">
              {mt5Conn?.server_name || "Read-only Bridge v4.0"}
            </div>
          </div>
        </Link>

        {/* User Footer */}
        <div className="flex items-center gap-2 px-1">
          <div className="h-7 w-7 rounded-full bg-[#00D9C0]/15 border border-[#00D9C0]/40 text-[#008F80] dark:text-[#00D9C0] font-bold text-[10px] flex items-center justify-center shrink-0">
            {(user.full_name || user.email).slice(0, 2).toUpperCase()}
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-semibold text-foreground truncate">{user.full_name || "Trader"}</div>
            <div className="text-[10px] text-muted truncate">{user.email}</div>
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

  const primaryRail = (
    <div className="flex h-full w-[80px] flex-col items-center bg-sidebar-primary border-r border-border py-3 shrink-0">
      {/* Brand Mark */}
      <Link
        href="/dashboard"
        title="EdgeLedger"
        className="h-10 w-10 rounded-[10px] bg-[#00D9C0] text-[#06211E] flex items-center justify-center mb-4 shrink-0 hover:bg-[#00BFA9] transition-colors"
      >
        <TrendingUp className="h-5 w-5 stroke-[2.25]" />
      </Link>

      {/* 8 Workspace Icons */}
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
              title={ws.label}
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
              <span className="text-[10px] font-medium leading-none">{ws.label}</span>
            </button>
          );
        })}
      </nav>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-canvas text-foreground">
      {/* Desktop Dual Sidebar */}
      <div className="hidden lg:flex sticky top-0 h-screen shrink-0">
        {primaryRail}
        {secondarySidebarOpen && (
          <aside className="w-[228px] h-full border-r border-border shrink-0">
            {secondaryPanel}
          </aside>
        )}
      </div>

      {/* Mobile / Tablet Drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="flex h-full shadow-2xl">
            {primaryRail}
            <div className="w-[228px] h-full border-r border-border bg-sidebar">
              {secondaryPanel}
            </div>
          </div>
          <div className="flex-1 bg-[#05080F]/70 backdrop-blur-sm" onClick={() => setMobileNavOpen(false)} />
        </div>
      )}

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Global Top Header */}
        <header className="sticky top-0 z-30 h-14 border-b border-border bg-sidebar px-3 lg:px-5 flex items-center justify-between gap-2">
          {/* Left: Menu + Toggle + Breadcrumb */}
          <div className="flex items-center gap-2 min-w-0">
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
                aria-label="Expand secondary sidebar"
                className="hidden lg:flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-surface text-muted hover:text-foreground shrink-0"
              >
                <PanelLeftOpen className="h-4 w-4" />
              </button>
            )}
            <div className="flex items-center gap-1.5 text-xs min-w-0">
              <span className="hidden sm:inline text-muted">{activeWorkspace.label}</span>
              <ChevronRight className="hidden sm:inline h-3.5 w-3.5 text-muted shrink-0" />
              <h1 className="font-semibold text-sm text-foreground truncate">{activePageTitle}</h1>
            </div>
          </div>

          {/* Right: Account, Date Range, Search, Add Trade, Notifications, Theme, Profile */}
          <div className="flex items-center gap-2 shrink-0">
            <div className="hidden xl:flex relative items-center">
              <select
                aria-label="Global account filter"
                value={filters.account_id}
                onChange={(e) => setFilter("account_id", e.target.value)}
                className="h-8 appearance-none rounded-lg border border-border bg-[var(--bg-input)] pl-2.5 pr-7 text-xs text-foreground whitespace-nowrap max-w-[165px] focus:outline-none focus:border-[#00D9C0]"
              >
                <option value="">All Accounts</option>
                {accounts.map((a: any) => (
                  <option key={a.id} value={a.id}>{a.name} ({a.currency})</option>
                ))}
              </select>
              <ChevronDown className="h-3.5 w-3.5 text-muted pointer-events-none absolute right-2" />
            </div>

            <div className="hidden md:flex relative items-center">
              <select
                aria-label="Global date range"
                value={datePreset}
                onChange={(e) => handleDatePresetChange(e.target.value)}
                className="h-8 appearance-none rounded-lg border border-border bg-[var(--bg-input)] pl-2.5 pr-7 text-xs text-foreground whitespace-nowrap focus:outline-none focus:border-[#00D9C0]"
              >
                <option value="all">All Dates</option>
                <option value="today">Today</option>
                <option value="7d">Last 7D</option>
                <option value="30d">Last 30D</option>
                <option value="90d">Last 90D</option>
                <option value="ytd">YTD</option>
              </select>
              <ChevronDown className="h-3.5 w-3.5 text-muted pointer-events-none absolute right-2" />
            </div>

            <form onSubmit={handleSearchSubmit} className="hidden xl:flex relative items-center">
              <Search className="h-3.5 w-3.5 text-muted absolute left-2.5 pointer-events-none" />
              <input
                type="text"
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                placeholder="Search symbol…"
                className="h-8 w-[145px] rounded-lg border border-border bg-[var(--bg-input)] pl-8 pr-2.5 text-xs text-foreground placeholder:text-muted focus:outline-none focus:border-[#00D9C0]"
              />
            </form>

            <Link
              href="/trades"
              className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#00D9C0] hover:bg-[#00BFA9] px-3 text-xs font-semibold text-[#06211E] whitespace-nowrap transition-colors"
            >
              <Plus className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Add Trade</span>
            </Link>

            <Link
              href="/routines"
              title="Daily Routines"
              className="hidden sm:flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-surface text-muted hover:text-foreground hover:border-border-strong transition-colors"
            >
              <Bell className="h-3.5 w-3.5" />
            </Link>

            <button
              onClick={toggleTheme}
              aria-label="Toggle theme"
              className="h-8 w-8 rounded-lg border border-border bg-surface flex items-center justify-center text-muted hover:text-[#F59E0B] hover:border-border-strong transition-colors"
            >
              {theme === "dark" ? <Sun className="h-4 w-4 text-[#F59E0B]" /> : <Moon className="h-4 w-4 text-slate-700" />}
            </button>

            <Link
              href="/settings"
              title={user.email}
              className="hidden sm:flex h-8 w-8 rounded-lg border border-[#00D9C0]/40 bg-[#00D9C0]/15 text-[#008F80] dark:text-[#00D9C0] font-bold text-[11px] items-center justify-center shrink-0"
            >
              {(user.full_name || user.email).slice(0, 2).toUpperCase()}
            </Link>
          </div>
        </header>

        <main className="flex-1 p-4 lg:p-5 max-w-[1680px] w-full mx-auto min-w-0">{children}</main>
      </div>
    </div>
  );
}

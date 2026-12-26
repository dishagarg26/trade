"use client";

import React, { useEffect } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  LayoutDashboard,
  ListOrdered,
  BookOpen,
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
} from "lucide-react";
import { useAppStore } from "@/lib/store";
import { cn } from "@/lib/utils";
import { apiFetch } from "@/lib/api";

const NAV_GROUPS = [
  {
    title: "TRADING JOURNAL",
    items: [
      { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
      { href: "/trades", label: "All Trades", icon: ListOrdered },
      { href: "/journal", label: "Daily Journal", icon: BookOpen },
      { href: "/calendar", label: "Trading Calendar", icon: CalendarDays },
      { href: "/notebook", label: "Notebook", icon: FileText },
      { href: "/reports", label: "Reports & Analytics", icon: BarChart3 },
      { href: "/strategies", label: "Strategies & Playbooks", icon: Target },
    ],
  },
  {
    title: "SIMULATION",
    items: [
      { href: "/live-market", label: "Live Market", icon: Activity },
      { href: "/replay", label: "Trade Replay", icon: PlayCircle },
      { href: "/backtesting", label: "Backtesting Sessions", icon: FlaskConical },
      { href: "/backtesting/analytics", label: "Backtesting Analytics", icon: LineChart },
    ],
  },
  {
    title: "INTELLIGENCE",
    items: [
      { href: "/ai", label: "AI Trading Assistant", icon: Sparkles },
      { href: "/insights", label: "Performance Insights", icon: Lightbulb },
      { href: "/psychology", label: "Psychology Analysis", icon: Brain },
      { href: "/goals", label: "Goals & Challenges", icon: Trophy },
    ],
  },
  {
    title: "MANAGEMENT",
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
          <div className="h-9 w-9 rounded-xl bg-accent flex items-center justify-center text-white animate-pulse">
            <TrendingUp className="h-5 w-5" />
          </div>
          <p className="text-xs text-muted">Loading EdgeLedger workspace…</p>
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

  const sidebarContent = (
    <div className="flex h-full flex-col">
      {/* Brand */}
      <div className="flex h-14 items-center justify-between px-3.5 border-b border-border shrink-0">
        <Link href="/dashboard" className="flex items-center gap-2.5 min-w-0">
          <div className="h-8 w-8 rounded-lg bg-gradient-to-br from-accent to-indigo-400 flex items-center justify-center text-white shrink-0 shadow-sm">
            <TrendingUp className="h-4 w-4" />
          </div>
          {!sidebarCollapsed && (
            <div className="min-w-0">
              <div className="text-sm font-bold tracking-tight text-foreground leading-none">
                EdgeLedger
              </div>
              <div className="text-[10px] text-muted mt-0.5 truncate">Quant Journal SaaS</div>
            </div>
          )}
        </Link>
        <button
          onClick={toggleSidebar}
          aria-label="Toggle sidebar"
          className="hidden lg:flex h-7 w-7 items-center justify-center rounded-md text-muted hover:text-foreground hover:bg-elevated"
        >
          {sidebarCollapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
        </button>
        <button
          onClick={() => setMobileNavOpen(false)}
          aria-label="Close navigation"
          className="lg:hidden h-7 w-7 flex items-center justify-center rounded-md text-muted"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Nav links */}
      <nav className="flex-1 overflow-y-auto px-2.5 py-3 space-y-5">
        {NAV_GROUPS.map((group) => (
          <div key={group.title}>
            {!sidebarCollapsed && (
              <div className="px-2.5 mb-1.5 text-[10px] font-semibold tracking-wider text-muted/80 uppercase">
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
                      "flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[13px] font-medium transition-colors",
                      active
                        ? "bg-accent/15 text-accent"
                        : "text-muted hover:text-foreground hover:bg-elevated"
                    )}
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    {!sidebarCollapsed && <span className="truncate">{item.label}</span>}
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {/* User footer */}
      <div className="border-t border-border p-3 shrink-0">
        <div className="flex items-center gap-2.5">
          <div className="h-8 w-8 rounded-full bg-accent/20 text-accent font-semibold text-xs flex items-center justify-center shrink-0">
            {(user.full_name || user.email).slice(0, 2).toUpperCase()}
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
              className="p-1.5 rounded-md text-muted hover:text-loss hover:bg-elevated"
            >
              <LogOut className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-canvas">
      {/* Desktop Sidebar */}
      <aside
        className={cn(
          "hidden lg:block sticky top-0 h-screen border-r border-border bg-surface shrink-0 transition-all duration-200",
          sidebarCollapsed ? "w-[64px]" : "w-[244px]"
        )}
      >
        {sidebarContent}
      </aside>

      {/* Mobile Drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="w-[260px] bg-surface border-r border-border h-full shadow-2xl">{sidebarContent}</div>
          <div className="flex-1 bg-black/50" onClick={() => setMobileNavOpen(false)} />
        </div>
      )}

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 h-14 border-b border-border bg-surface/90 backdrop-blur-md px-4 lg:px-6 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open menu"
              className="lg:hidden p-1.5 rounded-lg text-muted hover:text-foreground hover:bg-elevated"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="text-xs text-muted truncate">
              <span className="font-semibold text-foreground">
                {NAV_GROUPS.flatMap((g) => g.items).find((i) => pathname === i.href || pathname.startsWith(i.href + "/"))?.label || "EdgeLedger"}
              </span>
              <span className="mx-2 text-border">/</span>
              <span className="hidden sm:inline">{user.preferences?.base_currency || "USD"} · {user.preferences?.timezone || "UTC"}</span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Link
              href="/trades"
              className="hidden sm:inline-flex h-8 items-center gap-1.5 rounded-lg bg-accent px-3 text-xs font-medium text-white hover:bg-accent-hover transition-colors"
            >
              + Log Trade
            </Link>
            <button
              onClick={toggleTheme}
              aria-label="Toggle theme"
              className="h-8 w-8 rounded-lg border border-border flex items-center justify-center text-muted hover:text-foreground hover:bg-elevated transition-colors"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
          </div>
        </header>

        <main className="flex-1 p-4 lg:p-6 max-w-[1600px] w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}

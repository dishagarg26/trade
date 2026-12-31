"use client";

import { create } from "zustand";

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  avatar_url: string;
  role: string;
  is_email_verified: boolean;
  onboarding_completed: boolean;
  preferences: {
    timezone: string;
    base_currency: string;
    theme: string;
    experience_level: string;
    trading_style: string;
    primary_markets: string[];
    default_risk_percent: number;
    breakeven_threshold: number;
    preferred_broker: string;
    date_format: string;
    notifications_enabled: boolean;
  };
}

export interface GlobalFilters {
  account_id: string;
  asset_class: string;
  strategy_id: string;
  direction: string;
  tag_id: string;
  symbol: string;
  date_from: string;
  date_to: string;
  include_demo: boolean;
}

export interface ToastItem {
  id: string;
  title: string;
  description?: string;
  variant?: "default" | "success" | "error";
}

interface AppState {
  user: UserProfile | null;
  token: string | null;
  authChecked: boolean;
  theme: "dark" | "light";
  sidebarCollapsed: boolean;
  secondarySidebarOpen: boolean;
  mobileNavOpen: boolean;
  filters: GlobalFilters;
  toasts: ToastItem[];
  setAuth: (user: UserProfile | null, token: string | null) => void;
  setAuthChecked: (v: boolean) => void;
  logout: () => void;
  toggleTheme: () => void;
  setTheme: (t: "dark" | "light") => void;
  toggleSidebar: () => void;
  toggleSecondarySidebar: () => void;
  setSecondarySidebarOpen: (v: boolean) => void;
  setMobileNavOpen: (v: boolean) => void;
  setFilter: <K extends keyof GlobalFilters>(key: K, value: GlobalFilters[K]) => void;
  resetFilters: () => void;
  toast: (item: Omit<ToastItem, "id">) => void;
  dismissToast: (id: string) => void;
}

const DEFAULT_FILTERS: GlobalFilters = {
  account_id: "",
  asset_class: "",
  strategy_id: "",
  direction: "",
  tag_id: "",
  symbol: "",
  date_from: "",
  date_to: "",
  include_demo: true,
};

export const useAppStore = create<AppState>((set) => ({
  user: null,
  token: typeof window !== "undefined" ? localStorage.getItem("edgeledger_token") : null,
  authChecked: false,
  theme:
    typeof window !== "undefined" && localStorage.getItem("edgeledger_theme") === "light"
      ? "light"
      : "dark",
  sidebarCollapsed: false,
  secondarySidebarOpen: true,
  mobileNavOpen: false,
  filters: { ...DEFAULT_FILTERS },
  toasts: [],
  setAuth: (user, token) => {
    if (typeof window !== "undefined") {
      if (token) localStorage.setItem("edgeledger_token", token);
      else localStorage.removeItem("edgeledger_token");
    }
    set({ user, token, authChecked: true });
  },
  setAuthChecked: (v) => set({ authChecked: v }),
  logout: () => {
    if (typeof window !== "undefined") {
      localStorage.removeItem("edgeledger_token");
    }
    set({ user: null, token: null });
  },
  toggleTheme: () =>
    set((s) => {
      const next = s.theme === "dark" ? "light" : "dark";
      if (typeof window !== "undefined") {
        localStorage.setItem("edgeledger_theme", next);
        document.documentElement.classList.toggle("dark", next === "dark");
      }
      return { theme: next };
    }),
  setTheme: (next) => {
    if (typeof window !== "undefined") {
      localStorage.setItem("edgeledger_theme", next);
      document.documentElement.classList.toggle("dark", next === "dark");
    }
    set({ theme: next });
  },
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
  toggleSecondarySidebar: () =>
    set((s) => {
      const next = !s.secondarySidebarOpen;
      if (typeof window !== "undefined") {
        localStorage.setItem("edgeledger_secondary_sidebar", next ? "open" : "closed");
      }
      return { secondarySidebarOpen: next };
    }),
  setSecondarySidebarOpen: (v) => set({ secondarySidebarOpen: v }),
  setMobileNavOpen: (v) => set({ mobileNavOpen: v }),
  setFilter: (key, value) => set((s) => ({ filters: { ...s.filters, [key]: value } })),
  resetFilters: () => set({ filters: { ...DEFAULT_FILTERS } }),
  toast: (item) => {
    const id = Math.random().toString(36).slice(2);
    set((s) => ({ toasts: [...s.toasts, { ...item, id }] }));
    setTimeout(() => {
      set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
    }, 4000);
  },
  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}));

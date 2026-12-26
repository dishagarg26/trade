"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { Button, Card, Input, Label, Select } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";

const MARKETS = ["stocks", "futures", "forex", "options", "crypto", "indian_equity", "indian_fno"];

export default function OnboardingPage() {
  const router = useRouter();
  const { user, token, setAuth, toast } = useAppStore();
  const [exp, setExp] = useState("intermediate");
  const [style, setStyle] = useState("day_trading");
  const [markets, setMarkets] = useState<string[]>(["stocks", "futures"]);
  const [broker, setBroker] = useState("Manual");
  const [accountName, setAccountName] = useState("Primary Trading Account");
  const [balance, setBalance] = useState("25000");
  const [loadDemo, setLoadDemo] = useState(true);
  const [loading, setLoading] = useState(false);

  const toggleMarket = (m: string) =>
    setMarkets((prev) => (prev.includes(m) ? prev.filter((x) => x !== m) : [...prev, m]));

  const onFinish = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      const res = await apiFetch("/api/v1/auth/onboarding", {
        method: "POST",
        body: JSON.stringify({
          timezone: user?.preferences?.timezone || "UTC",
          base_currency: user?.preferences?.base_currency || "USD",
          experience_level: exp,
          trading_style: style,
          primary_markets: markets,
          preferred_broker: broker,
          account_name: accountName,
          initial_balance: Number(balance) || 0,
          create_account: true,
          load_synthetic_demo: loadDemo,
        }),
      });
      setAuth(res.user, token);
      toast({ title: "Workspace ready!", description: loadDemo ? "Isolated [DEMO] dataset loaded." : "Ready to log your first trade." });
      router.replace("/dashboard");
    } catch (err: any) {
      toast({ title: "Onboarding error", description: err.message, variant: "error" });
    } finally {
      setLoading(false);
    }
  };

  return (
    <Card className="p-6">
      <h2 className="text-xl font-bold">Configure your workspace</h2>
      <p className="text-xs text-muted mt-1">Customize your journal defaults and initial trading account.</p>

      <form onSubmit={onFinish} className="mt-5 space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label>Experience Level</Label>
            <Select value={exp} onChange={(e) => setExp(e.target.value)}>
              <option value="beginner">Beginner (&lt; 1 yr)</option>
              <option value="intermediate">Intermediate (1–3 yrs)</option>
              <option value="advanced">Advanced (3+ yrs)</option>
              <option value="professional">Professional / Funded</option>
            </Select>
          </div>
          <div>
            <Label>Trading Style</Label>
            <Select value={style} onChange={(e) => setStyle(e.target.value)}>
              <option value="scalping">Scalping</option>
              <option value="day_trading">Day Trading</option>
              <option value="swing_trading">Swing Trading</option>
              <option value="position_trading">Position Trading</option>
            </Select>
          </div>
        </div>

        <div>
          <Label>Primary Markets</Label>
          <div className="flex flex-wrap gap-1.5 mt-1">
            {MARKETS.map((m) => (
              <button
                type="button"
                key={m}
                onClick={() => toggleMarket(m)}
                className={`px-2.5 py-1 rounded-full text-xs border transition-colors ${
                  markets.includes(m)
                    ? "bg-accent/20 border-accent text-accent font-medium"
                    : "border-border text-muted hover:text-foreground"
                }`}
              >
                {m.replace("_", " ").toUpperCase()}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label>Preferred Broker</Label>
            <Select value={broker} onChange={(e) => setBroker(e.target.value)}>
              <option>Manual</option>
              <option>Interactive Brokers</option>
              <option>MetaTrader 5</option>
              <option>MetaTrader 4</option>
              <option>Binance</option>
              <option>Bybit</option>
              <option>Zerodha Kite</option>
              <option>Upstox</option>
              <option>Angel One</option>
            </Select>
          </div>
          <div>
            <Label>Initial Account Balance</Label>
            <Input type="number" step="0.01" value={balance} onChange={(e) => setBalance(e.target.value)} />
          </div>
        </div>

        <div>
          <Label>Account Name</Label>
          <Input value={accountName} onChange={(e) => setAccountName(e.target.value)} />
        </div>

        <label className="flex items-start gap-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs cursor-pointer">
          <input type="checkbox" checked={loadDemo} onChange={(e) => setLoadDemo(e.target.checked)} className="mt-0.5" />
          <span>
            <strong className="text-foreground">Also load clearly labeled synthetic demo data</strong>
            <span className="block text-muted mt-0.5">
              Creates isolated [DEMO] accounts with 62 synthetic trades so you can explore every chart immediately. Never mixes with your real trades and removable anytime.
            </span>
          </span>
        </label>

        <Button type="submit" className="w-full" disabled={loading}>
          {loading ? "Setting up…" : "Launch Dashboard →"}
        </Button>
      </form>
    </Card>
  );
}

"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Download,
  RefreshCw,
  Search,
  Star,
  Wifi,
  WifiOff,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import { CandlestickChart } from "@/components/charts/CandlestickChart";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Select } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

type Mt5Instrument = {
  id: string;
  symbol: string;
  description: string;
  path: string;
  asset_class: string;
  broker_server: string;
  base_currency: string;
  profit_currency: string;
  margin_currency: string;
  digits: number;
  point: number;
  contract_size: number;
  spread_points: number;
  spread_price: number | null;
  is_selected: boolean;
  market_open: boolean;
  bid: number | null;
  ask: number | null;
  last: number | null;
  volume: number;
  quote_time: string | null;
  feed_state: "live" | "stale" | "disconnected" | "unavailable";
  quote_age_seconds: number | null;
};

const MT5_TIMEFRAMES: { code: string; label: string }[] = [
  { code: "1m", label: "M1" },
  { code: "2m", label: "M2" },
  { code: "3m", label: "M3" },
  { code: "4m", label: "M4" },
  { code: "5m", label: "M5" },
  { code: "6m", label: "M6" },
  { code: "10m", label: "M10" },
  { code: "12m", label: "M12" },
  { code: "15m", label: "M15" },
  { code: "20m", label: "M20" },
  { code: "30m", label: "M30" },
  { code: "1h", label: "H1" },
  { code: "2h", label: "H2" },
  { code: "3h", label: "H3" },
  { code: "4h", label: "H4" },
  { code: "6h", label: "H6" },
  { code: "8h", label: "H8" },
  { code: "12h", label: "H12" },
  { code: "1d", label: "D1" },
  { code: "1w", label: "W1" },
  { code: "1M", label: "MN1" },
];

const ASSET_CLASSES = ["all", "forex", "metals", "indices", "commodities", "crypto", "cfd", "stocks"];

function fmtDigits(val: number | null | undefined, digits = 5) {
  if (val === null || val === undefined || !Number.isFinite(val)) return "—";
  return val.toFixed(Math.min(Math.max(digits, 0), 8));
}

function fmtMoney(val: number | null | undefined, currency = "USD", signed = false) {
  if (val === null || val === undefined || !Number.isFinite(val)) return "N/A";
  const sign = val < 0 ? "-" : signed ? "+" : "";
  const sym = currency === "USD" ? "$" : currency === "EUR" ? "€" : currency === "GBP" ? "£" : currency === "INR" ? "₹" : `${currency} `;
  return `${sign}${sym}${Math.abs(val).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function Mt5LiveMarketPanel() {
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [assetFilter, setAssetFilter] = useState("all");
  const [selectedSymbol, setSelectedSymbol] = useState<string>("");
  const [timeframe, setTimeframe] = useState<string>("15m");
  const [includeTicks, setIncludeTicks] = useState<boolean>(false);
  const [toast, setToast] = useState<string>("");
  const [tabVisible, setTabVisible] = useState<boolean>(true);

  useEffect(() => {
    const onVis = () => setTabVisible(!document.hidden);
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);

  const { data: statusData, refetch: refetchStatus } = useQuery({
    queryKey: ["mt5-mkt-status"],
    queryFn: () => apiFetch("/api/v1/mt5-market/status"),
    refetchInterval: tabVisible ? 8000 : false,
  });

  const { data: symbolsData, isFetching: symsLoading } = useQuery({
    queryKey: ["mt5-mkt-symbols", search, assetFilter],
    queryFn: () => {
      const p = new URLSearchParams({ limit: "150" });
      if (search.trim()) p.set("q", search.trim());
      if (assetFilter !== "all") p.set("asset_class", assetFilter);
      return apiFetch(`/api/v1/mt5-market/symbols?${p.toString()}`);
    },
    refetchInterval: tabVisible ? 15000 : false,
  });

  const { data: quotesData } = useQuery({
    queryKey: ["mt5-mkt-quotes", selectedSymbol],
    queryFn: () => {
      const q = selectedSymbol ? `?symbols=${encodeURIComponent(selectedSymbol)}` : "";
      return apiFetch(`/api/v1/mt5-market/quotes${q}`);
    },
    refetchInterval: !tabVisible ? false : statusData?.feed_state === "live" ? 2500 : 10000,
  });

  const { data: candlesData, isFetching: candlesLoading, refetch: refetchCandles } = useQuery({
    queryKey: ["mt5-mkt-candles", selectedSymbol, timeframe],
    queryFn: () =>
      apiFetch(
        `/api/v1/mt5-market/candles?symbol=${encodeURIComponent(selectedSymbol)}&timeframe=${encodeURIComponent(timeframe)}&limit=300`
      ),
    enabled: Boolean(selectedSymbol),
    refetchInterval: 15000,
  });

  const instruments: Mt5Instrument[] = useMemo(() => {
    const base: Mt5Instrument[] = symbolsData?.items || [];
    const liveMap = new Map<string, Mt5Instrument>();
    for (const q of quotesData?.quotes || []) liveMap.set(q.symbol, q);
    return base.map((item) => liveMap.get(item.symbol) || item);
  }, [symbolsData, quotesData]);

  useEffect(() => {
    if (!selectedSymbol && instruments.length > 0) {
      setSelectedSymbol(instruments[0].symbol);
    }
  }, [instruments, selectedSymbol]);

  const activeInst = useMemo(() => {
    const fromQuotes = (quotesData?.quotes || []).find((q: Mt5Instrument) => q.symbol === selectedSymbol);
    return fromQuotes || instruments.find((i) => i.symbol === selectedSymbol) || null;
  }, [quotesData, instruments, selectedSymbol]);

  const requestHistoryMut = useMutation({
    mutationFn: () =>
      apiFetch("/api/v1/mt5-market/request-history", {
        method: "POST",
        body: JSON.stringify({
          symbol: selectedSymbol,
          timeframe,
          count: 300,
          include_ticks: includeTicks,
        }),
      }),
    onSuccess: (res: any) => {
      setToast(res?.message || "History request queued for MT5 Bridge Agent v4.0.");
      setTimeout(() => refetchCandles(), 6000);
    },
    onError: (err: Error) => setToast(err.message),
  });

  const pinWatchlistMut = useMutation({
    mutationFn: (sym: string) => {
      const current: string[] = statusData?.watchlist || [];
      const next = current.includes(sym) ? current.filter((x) => x !== sym) : [...current, sym];
      return apiFetch("/api/v1/mt5-market/watchlist", {
        method: "POST",
        body: JSON.stringify({ symbols: next }),
      });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["mt5-mkt-status"] });
      qc.invalidateQueries({ queryKey: ["mt5-mkt-quotes"] });
    },
    onError: (err: Error) => setToast(err.message),
  });

  const feedState: string = quotesData?.feed_state || statusData?.feed_state || "unavailable";
  const acctSnap = quotesData?.account_snapshot || null;
  const acctCcy = acctSnap?.currency || "USD";
  const openPositions: any[] = acctSnap?.open_positions || [];
  const watchlist: string[] = statusData?.watchlist || [];

  return (
    <div className="space-y-4">
      {/* Status Banner */}
      <Card>
        <CardContent className="p-4 flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2 flex-wrap">
              <Badge variant={feedState === "live" ? "profit" : feedState === "stale" ? "warn" : feedState === "disconnected" ? "loss" : "outline"}>
                {feedState === "live" ? <Wifi className="h-3 w-3" /> : feedState === "stale" ? <Clock className="h-3 w-3" /> : <WifiOff className="h-3 w-3" />}
                {feedState.toUpperCase()}
              </Badge>
              <span className="text-sm font-semibold">
                {statusData?.broker_name || "MetaTrader 5"}
                {statusData?.broker_server ? ` · ${statusData.broker_server}` : ""}
              </span>
              {statusData?.market_agent_version && (
                <Badge variant="outline">Agent v{statusData.market_agent_version}</Badge>
              )}
              <Badge variant="outline">Read-Only Broker Feed</Badge>
            </div>
            <p className="text-xs text-muted">
              {statusData?.message || "Waiting for MT5 Bridge Agent v4.0 connection."}
              {statusData?.last_quote_at && (
                <span className="ml-2 font-mono">
                  Last quote: {new Date(statusData.last_quote_at).toLocaleTimeString()}
                  {statusData.quote_age_seconds !== null && statusData.quote_age_seconds !== undefined
                    ? ` (${statusData.quote_age_seconds}s ago)`
                    : ""}
                </span>
              )}
            </p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <Button size="sm" variant="outline" onClick={() => refetchStatus()}>
              <RefreshCw className={cn("h-3.5 w-3.5", symsLoading && "animate-spin")} /> Refresh
            </Button>
            <Link href="/brokers">
              <Button size="sm" variant="primary">Setup Bridge v4.0 →</Button>
            </Link>
          </div>
        </CardContent>
      </Card>

      {toast && (
        <div className="rounded-lg border border-border bg-elevated px-3 py-2 text-xs flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1.5">
            <CheckCircle2 className="h-3.5 w-3.5 text-accent" /> {toast}
          </span>
          <button onClick={() => setToast("")} className="text-muted hover:text-foreground">✕</button>
        </div>
      )}

      {/* Live Broker Account Metrics (Strictly Read-Only Telemetry) */}
      {acctSnap && (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
          {[
            { label: "Broker Balance", val: fmtMoney(acctSnap.balance, acctCcy) },
            { label: "Live Equity", val: fmtMoney(acctSnap.equity, acctCcy) },
            {
              label: "Floating P&L",
              val: fmtMoney(acctSnap.profit, acctCcy, true),
              cls: (acctSnap.profit ?? 0) >= 0 ? "text-profit" : "text-loss",
            },
            { label: "Used Margin", val: fmtMoney(acctSnap.margin, acctCcy) },
            { label: "Free Margin", val: fmtMoney(acctSnap.free_margin, acctCcy) },
            { label: "Leverage", val: acctSnap.leverage ? `1:${acctSnap.leverage}` : "—" },
          ].map((k) => (
            <div key={k.label} className="rounded-xl border border-border bg-surface p-3">
              <div className="text-[11px] text-muted">{k.label}</div>
              <div className={cn("font-mono text-sm font-semibold mt-1", k.cls)}>{k.val}</div>
            </div>
          ))}
        </div>
      )}

      {/* Main Split: Searchable Watchlist + Chart */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
        {/* Searchable Instrument Watchlist */}
        <Card className="lg:col-span-1 flex flex-col max-h-[600px]">
          <CardHeader className="flex-col items-stretch space-y-2 pb-2">
            <div className="flex items-center justify-between">
              <CardTitle className="text-sm">Instruments ({symbolsData?.total ?? 0})</CardTitle>
              <Badge variant="outline" className="text-[10px]">1.5s Poll</Badge>
            </div>
            <div className="relative">
              <Search className="h-3.5 w-3.5 text-muted absolute left-2.5 top-2.5" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search XAUUSD, EURUSD, US30..."
                className="pl-8 h-8 text-xs"
              />
            </div>
            <Select value={assetFilter} onChange={(e) => setAssetFilter(e.target.value)} className="h-8 text-xs">
              {ASSET_CLASSES.map((ac) => (
                <option key={ac} value={ac}>{ac === "all" ? "All Asset Classes" : ac.toUpperCase()}</option>
              ))}
            </Select>
          </CardHeader>
          <CardContent className="flex-1 overflow-y-auto pt-0 space-y-1.5">
            {instruments.length === 0 ? (
              <div className="py-10 text-center text-xs text-muted space-y-2">
                <AlertTriangle className="h-5 w-5 mx-auto text-warn" />
                <p>No MT5 broker symbols synced yet.</p>
                <p>Run <code>edgeledger_mt5_agent.py</code> (v4.0) to auto-discover Forex, Gold, Silver, Indices, Commodities &amp; Crypto.</p>
              </div>
            ) : (
              instruments.map((inst) => {
                const pinned = watchlist.includes(inst.symbol);
                return (
                  <button
                    key={inst.id}
                    onClick={() => setSelectedSymbol(inst.symbol)}
                    className={cn(
                      "w-full rounded-lg border p-2 text-left transition-colors",
                      selectedSymbol === inst.symbol
                        ? "border-accent bg-elevated"
                        : "border-border bg-surface hover:border-accent"
                    )}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-mono text-xs font-bold truncate">{inst.symbol}</span>
                      <div className="flex items-center gap-1 shrink-0">
                        <span
                          className={cn(
                            "h-1.5 w-1.5 rounded-full",
                            inst.feed_state === "live"
                              ? "bg-emerald-400"
                              : inst.feed_state === "stale"
                              ? "bg-amber-400"
                              : "bg-slate-500"
                          )}
                          title={`Feed: ${inst.feed_state}`}
                        />
                        <span
                          onClick={(e) => {
                            e.stopPropagation();
                            pinWatchlistMut.mutate(inst.symbol);
                          }}
                          className={cn("cursor-pointer", pinned ? "text-amber-400" : "text-muted hover:text-foreground")}
                          title="Pin to 1.5s live quote watchlist"
                        >
                          <Star className="h-3 w-3" fill={pinned ? "currentColor" : "none"} />
                        </span>
                      </div>
                    </div>
                    <div className="flex items-center justify-between text-[11px] font-mono mt-1">
                      <span className="text-profit">{fmtDigits(inst.bid, inst.digits)}</span>
                      <span className="text-muted text-[10px]">
                        {inst.spread_points}pt
                      </span>
                      <span className="text-loss">{fmtDigits(inst.ask, inst.digits)}</span>
                    </div>
                    <div className="flex items-center justify-between text-[10px] text-muted mt-0.5">
                      <span className="uppercase">{inst.asset_class}</span>
                      <span>{inst.market_open ? "Open" : "Closed"}</span>
                    </div>
                  </button>
                );
              })
            )}
          </CardContent>
        </Card>

        {/* Active MT5 Instrument Chart */}
        <Card className="lg:col-span-3">
          <CardHeader className="flex flex-wrap items-center justify-between gap-2">
            <div className="space-y-0.5">
              <CardTitle className="flex items-center gap-2 flex-wrap">
                <span className="font-mono">{selectedSymbol || "Select an MT5 symbol"}</span>
                {activeInst && (
                  <>
                    <Badge variant={activeInst.market_open ? "profit" : "outline"} className="text-[10px]">
                      {activeInst.market_open ? "Market Open" : "Market Closed"}
                    </Badge>
                    <Badge variant={activeInst.feed_state === "live" ? "profit" : activeInst.feed_state === "stale" ? "warn" : "outline"} className="text-[10px]">
                      {activeInst.feed_state.toUpperCase()}
                    </Badge>
                  </>
                )}
              </CardTitle>
              {activeInst && (
                <div className="flex items-center gap-3 flex-wrap text-[11px] font-mono text-muted">
                  <span>Bid: <strong className="text-profit">{fmtDigits(activeInst.bid, activeInst.digits)}</strong></span>
                  <span>Ask: <strong className="text-loss">{fmtDigits(activeInst.ask, activeInst.digits)}</strong></span>
                  <span>Spread: <strong>{activeInst.spread_points} pts</strong></span>
                  <span>Digits: {activeInst.digits}</span>
                  <span>Contract: {activeInst.contract_size}</span>
                  <span>Ccy: {activeInst.profit_currency || activeInst.base_currency || "—"}</span>
                </div>
              )}
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <Select value={timeframe} onChange={(e) => setTimeframe(e.target.value)} className="w-24 h-8 text-xs">
                {MT5_TIMEFRAMES.map((tf) => (
                  <option key={tf.code} value={tf.code}>{tf.label}</option>
                ))}
              </Select>
              <label className="flex items-center gap-1 text-[11px] text-muted">
                <input
                  type="checkbox"
                  checked={includeTicks}
                  onChange={(e) => setIncludeTicks(e.target.checked)}
                />
                Ticks
              </label>
              <Button
                size="sm"
                variant="outline"
                disabled={!selectedSymbol || requestHistoryMut.isPending}
                onClick={() => requestHistoryMut.mutate()}
              >
                <Download className={cn("h-3.5 w-3.5", requestHistoryMut.isPending && "animate-bounce")} />
                Fetch History
              </Button>
            </div>
          </CardHeader>
          <CardContent>
            {candlesLoading ? (
              <div className="h-[420px] flex items-center justify-center text-xs text-muted">
                Loading cached MT5 historical candles…
              </div>
            ) : (candlesData?.candles || []).length > 0 ? (
              <CandlestickChart candles={candlesData.candles} height={420} />
            ) : (
              <div className="h-[420px] flex flex-col items-center justify-center text-center text-xs text-muted gap-2 border border-dashed border-border rounded-lg p-6">
                <AlertTriangle className="h-6 w-6 text-warn" />
                <p className="font-semibold text-foreground">
                  {selectedSymbol
                    ? `No MT5 candles cached yet for ${selectedSymbol} (${timeframe})`
                    : "Select a broker instrument to view live MT5 candles"}
                </p>
                <p className="max-w-md">
                  EdgeLedger never substitutes synthetic prices for broker symbols. Click <strong>Fetch History</strong> to queue an on-demand <code>copy_rates_from_pos()</code> fetch from MT5 Bridge Agent v4.0.
                </p>
              </div>
            )}
            <div className="mt-3 pt-2.5 border-t border-border flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted">
              <span>
                Provenance: <strong>mt5_broker</strong> (strictly read-only, exact broker suffix preserved, never synthetic)
                {candlesData?.missing_candle_gaps ? ` · ${candlesData.missing_candle_gaps} gap(s) detected` : ""}
              </span>
              <div className="flex items-center gap-3">
                <Link href="/replay" className="text-accent hover:underline">Trade Replay →</Link>
                <Link href="/backtesting" className="text-accent hover:underline">Backtesting →</Link>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Live Broker-Reported Open Positions */}
      {openPositions.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-sm">Live MT5 Open Positions (Broker-Reported Read-Only)</CardTitle>
          </CardHeader>
          <CardContent className="overflow-x-auto pt-0">
            <table className="w-full text-xs">
              <thead className="bg-elevated text-muted">
                <tr>
                  <th className="text-left px-3 py-2">Ticket</th>
                  <th className="text-left px-3 py-2">Symbol</th>
                  <th className="text-left px-3 py-2">Side</th>
                  <th className="text-right px-3 py-2">Lots</th>
                  <th className="text-right px-3 py-2">Open Price</th>
                  <th className="text-right px-3 py-2">Current</th>
                  <th className="text-right px-3 py-2">Swap</th>
                  <th className="text-right px-3 py-2">Floating P&amp;L</th>
                </tr>
              </thead>
              <tbody>
                {openPositions.map((p: any) => (
                  <tr key={p.ticket} className="border-t border-border font-mono">
                    <td className="px-3 py-2 text-muted">#{p.ticket}</td>
                    <td className="px-3 py-2 font-semibold">{p.symbol}</td>
                    <td className="px-3 py-2 uppercase">{p.direction}</td>
                    <td className="px-3 py-2 text-right">{p.volume}</td>
                    <td className="px-3 py-2 text-right">{p.open_price}</td>
                    <td className="px-3 py-2 text-right">{p.current_price}</td>
                    <td className="px-3 py-2 text-right">{fmtMoney(p.swap, acctCcy, true)}</td>
                    <td className={cn("px-3 py-2 text-right font-semibold", (p.unrealized_pnl ?? 0) >= 0 ? "text-profit" : "text-loss")}>
                      {fmtMoney(p.unrealized_pnl, acctCcy, true)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}

      {statusData?.usage_notice && (
        <p className="text-[11px] text-muted border-t border-border pt-2">{statusData.usage_notice}</p>
      )}
    </div>
  );
}

"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Activity, Wifi, WifiOff, RefreshCw, ArrowUpRight, ArrowDownRight, AlertTriangle } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { CandlestickChart } from "@/components/charts/CandlestickChart";
import { Mt5LiveMarketPanel } from "@/components/live-market/Mt5LiveMarketPanel";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Select } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

type CandlePoint = {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

type TickerItem = {
  symbol: string;
  last_price: number;
  price_change: number;
  price_change_percent: number;
  high_24h: number;
  low_24h: number;
  volume_24h: number;
  quote_volume_24h?: number;
};

const WATCHLIST = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "AVAXUSDT"];
const INTERVALS = ["1m", "5m", "15m", "1h", "4h", "1d"];
const WS_BASE = "wss://stream.binance.com:9443";

function calcSMA(candles: CandlePoint[], period: number) {
  const out: { time: number; value: number }[] = [];
  let sum = 0;
  for (let i = 0; i < candles.length; i++) {
    sum += candles[i].close;
    if (i >= period) sum -= candles[i - period].close;
    if (i >= period - 1) out.push({ time: candles[i].time, value: Number((sum / period).toFixed(4)) });
  }
  return out;
}

function calcEMA(candles: CandlePoint[], period: number) {
  if (candles.length < period) return [];
  const k = 2 / (period + 1);
  let ema = candles.slice(0, period).reduce((s, c) => s + c.close, 0) / period;
  const out = [{ time: candles[period - 1].time, value: Number(ema.toFixed(4)) }];
  for (let i = period; i < candles.length; i++) {
    ema = candles[i].close * k + ema * (1 - k);
    out.push({ time: candles[i].time, value: Number(ema.toFixed(4)) });
  }
  return out;
}

function calcVWAP(candles: CandlePoint[]) {
  let cumPV = 0;
  let cumV = 0;
  return candles.map((c) => {
    const tp = (c.high + c.low + c.close) / 3;
    cumPV += tp * c.volume;
    cumV += c.volume;
    return { time: c.time, value: Number((cumV > 0 ? cumPV / cumV : tp).toFixed(4)) };
  });
}

function fmtPrice(p: number) {
  if (!Number.isFinite(p)) return "—";
  if (p >= 1000) return p.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (p >= 1) return p.toFixed(4);
  return p.toFixed(6);
}

function fmtSignedCurrency(val: number | null | undefined, currency = "USD") {
  if (val === null || val === undefined || !Number.isFinite(val)) return "N/A";
  const sign = val < 0 ? "-" : "+";
  const abs = Math.abs(val);
  const formatted = abs.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const sym = currency === "USD" || currency === "USDT" ? "$" : currency === "INR" ? "₹" : currency === "EUR" ? "€" : currency === "GBP" ? "£" : `${currency} `;
  return `${sign}${sym}${formatted}`;
}

function fmtBalance(val: number | null | undefined, currency = "USD") {
  if (val === null || val === undefined || !Number.isFinite(val)) return "N/A";
  const sign = val < 0 ? "-" : "";
  const formatted = Math.abs(val).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const sym = currency === "USD" || currency === "USDT" ? "$" : currency === "INR" ? "₹" : currency === "EUR" ? "€" : currency === "GBP" ? "£" : `${currency} `;
  return `${sign}${sym}${formatted}`;
}

export default function LiveMarketPage() {
  const [provider, setProvider] = useState<"binance" | "mt5">("binance");
  const [symbol, setSymbol] = useState("BTCUSDT");
  const [interval, setIntervalTf] = useState("1m");
  const [indicators, setIndicators] = useState<string[]>(["ema", "vwap"]);
  const [wsState, setWsState] = useState<"connecting" | "live" | "stale" | "polling" | "error">("connecting");
  const [liveCandles, setLiveCandles] = useState<CandlePoint[]>([]);
  const [liveTickers, setLiveTickers] = useState<Record<string, TickerItem>>({});
  const [lastTickAt, setLastTickAt] = useState<string | null>(null);
  const [lastTickMs, setLastTickMs] = useState<number>(0);
  const [wsOpenedMs, setWsOpenedMs] = useState<number>(0);
  const [wsMsgCount, setWsMsgCount] = useState<number>(0);
  const [reconnectNonce, setReconnectNonce] = useState<number>(0);
  const wsRef = useRef<WebSocket | null>(null);
  const retryRef = useRef<number>(0);

  // Real-time read-only unrealized P&L for open crypto positions
  const { data: livePnl } = useQuery({
    queryKey: ["live-positions-pnl"],
    queryFn: () => apiFetch("/api/v1/live/positions-pnl"),
    refetchInterval: 10000,
  });

  // Initial real REST klines snapshot (also serves as fallback when WSS is blocked or stale)
  const { data: klinesResp, isFetching: klinesLoading, refetch: refetchKlines } = useQuery({
    queryKey: ["live-klines", symbol, interval],
    queryFn: () => apiFetch(`/api/v1/live/klines?symbol=${symbol}&interval=${interval}&limit=120`),
    refetchInterval: wsState === "polling" || wsState === "stale" ? 8000 : false,
  });

  // Initial real REST 24h ticker snapshot
  const { data: tickerResp } = useQuery({
    queryKey: ["live-tickers"],
    queryFn: () => apiFetch(`/api/v1/live/tickers?symbols=${WATCHLIST.join(",")}`),
    refetchInterval: wsState === "live" ? 30000 : 10000,
  });

  // Real REST top-of-book depth
  const { data: orderbook } = useQuery({
    queryKey: ["live-orderbook", symbol],
    queryFn: () => apiFetch(`/api/v1/live/orderbook?symbol=${symbol}&limit=12`),
    refetchInterval: 4000,
  });

  useEffect(() => {
    if (klinesResp?.candles) {
      setLiveCandles(klinesResp.candles);
    }
  }, [klinesResp]);

  useEffect(() => {
    if (tickerResp?.tickers) {
      const map: Record<string, TickerItem> = {};
      for (const t of tickerResp.tickers) map[t.symbol] = t;
      setLiveTickers((prev) => ({ ...prev, ...map }));
    }
  }, [tickerResp]);

  // Stale feed detector: flag STALE if connected WS receives zero frames for >15 seconds
  useEffect(() => {
    const checker = setInterval(() => {
      const refMs = lastTickMs || wsOpenedMs;
      if (wsState === "live" && refMs > 0 && Date.now() - refMs > 15000) {
        setWsState("stale");
      }
    }, 3000);
    return () => clearInterval(checker);
  }, [wsState, lastTickMs, wsOpenedMs]);

  // Direct read-only Binance public WebSocket stream with automatic reconnect + REST fallback
  useEffect(() => {
    let closed = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    const connect = () => {
      if (closed) return;
      setWsState("connecting");
      const klineStream = `${symbol.toLowerCase()}@kline_${interval}`;
      const tickerStreams = WATCHLIST.map((s) => `${s.toLowerCase()}@ticker`);
      const url = `${WS_BASE}/stream?streams=${[klineStream, ...tickerStreams].join("/")}`;

      try {
        const ws = new WebSocket(url);
        wsRef.current = ws;

        ws.onopen = () => {
          if (closed) return;
          retryRef.current = 0;
          setWsOpenedMs(Date.now());
          setWsState("live");
        };

        ws.onmessage = (evt) => {
          if (closed) return;
          try {
            const packet = JSON.parse(evt.data);
            const data = packet?.data;
            if (!data) return;
            const nowMs = Date.now();
            setLastTickMs(nowMs);
            setWsMsgCount((c) => c + 1);
            setWsState("live");

            if (data.e === "kline" && data.k) {
              const k = data.k;
              const bar: CandlePoint = {
                time: Math.floor(Number(k.t) / 1000),
                open: Number(k.o),
                high: Number(k.h),
                low: Number(k.l),
                close: Number(k.c),
                volume: Number(k.v),
              };
              setLiveCandles((prev) => {
                if (prev.length === 0) return [bar];
                const last = prev[prev.length - 1];
                if (last.time === bar.time) {
                  return [...prev.slice(0, -1), bar];
                }
                if (bar.time > last.time) {
                  return [...prev.slice(-199), bar];
                }
                return prev;
              });
              setLastTickAt(new Date(nowMs).toLocaleTimeString());
            } else if (data.e === "24hrTicker" && data.s) {
              setLiveTickers((prev) => ({
                ...prev,
                [data.s]: {
                  symbol: data.s,
                  last_price: Number(data.c),
                  price_change: Number(data.p),
                  price_change_percent: Number(data.P),
                  high_24h: Number(data.h),
                  low_24h: Number(data.l),
                  volume_24h: Number(data.v),
                },
              }));
              setLastTickAt(new Date(nowMs).toLocaleTimeString());
            }
          } catch {
            // ignore malformed frames
          }
        };

        ws.onerror = () => {
          if (closed) return;
          setWsState("polling");
        };

        ws.onclose = () => {
          if (closed) return;
          setWsState("polling");
          if (retryRef.current < 5) {
            const delay = Math.min(15000, 1500 * 2 ** retryRef.current);
            retryRef.current += 1;
            reconnectTimer = setTimeout(connect, delay);
          }
        };
      } catch {
        setWsState("polling");
      }
    };

    connect();
    return () => {
      closed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (wsRef.current) {
        try {
          wsRef.current.close();
        } catch {
          // ignore
        }
      }
    };
  }, [symbol, interval, reconnectNonce]);

  const activeTicker = liveTickers[symbol];
  const overlays = useMemo(() => {
    const out: { name: string; color: string; data: { time: number; value: number }[] }[] = [];
    if (liveCandles.length < 2) return out;
    if (indicators.includes("ema")) {
      out.push({ name: "EMA 9", color: "#38BDF8", data: calcEMA(liveCandles, 9) });
      out.push({ name: "EMA 21", color: "#818CF8", data: calcEMA(liveCandles, 21) });
    }
    if (indicators.includes("sma")) {
      out.push({ name: "SMA 20", color: "#F59E0B", data: calcSMA(liveCandles, 20) });
    }
    if (indicators.includes("vwap")) {
      out.push({ name: "VWAP", color: "#EC4899", data: calcVWAP(liveCandles) });
    }
    return out;
  }, [liveCandles, indicators]);

  const toggleInd = (ind: string) =>
    setIndicators((prev) => (prev.includes(ind) ? prev.filter((x) => x !== ind) : [...prev, ind]));

  const maxBidQty = Math.max(0.0001, ...(orderbook?.bids || []).map((b: any) => b.qty));
  const maxAskQty = Math.max(0.0001, ...(orderbook?.asks || []).map((a: any) => a.qty));

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold tracking-tight flex items-center gap-2">
            <Activity className="h-5 w-5 text-accent" /> Live Market Dashboard
          </h1>
          <p className="text-xs text-muted">
            {provider === "binance"
              ? "Real-time Binance Public Spot WebSocket feed with automatic REST fallback. Zero synthetic prices."
              : "Real-time read-only MetaTrader 5 multi-asset broker quotes (Forex, Metals, Indices, Commodities, Crypto & CFDs)."}
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <div className="inline-flex rounded-lg border border-border bg-elevated p-0.5">
            <button
              onClick={() => setProvider("binance")}
              className={cn(
                "px-3 py-1 rounded-md text-xs font-medium transition-colors",
                provider === "binance" ? "bg-[#00D9C0] text-[#06211E] font-semibold" : "text-muted hover:text-foreground"
              )}
            >
              Binance Public
            </button>
            <button
              onClick={() => setProvider("mt5")}
              className={cn(
                "px-3 py-1 rounded-md text-xs font-medium transition-colors",
                provider === "mt5" ? "bg-[#00D9C0] text-[#06211E] font-semibold" : "text-muted hover:text-foreground"
              )}
            >
              MetaTrader 5 (Broker)
            </button>
          </div>
          {provider === "binance" && (
            <>
              <Badge variant={wsState === "live" ? "profit" : wsState === "stale" ? "loss" : wsState === "connecting" ? "accent" : "warn"}>
                {wsState === "live" ? <Wifi className="h-3 w-3" /> : wsState === "stale" ? <AlertTriangle className="h-3 w-3" /> : <WifiOff className="h-3 w-3" />}
                {wsState === "live" ? `LIVE WS (${wsMsgCount})` : wsState === "stale" ? "STALE FEED" : wsState === "connecting" ? "Connecting…" : "REST Polling"}
              </Badge>
              <Button size="sm" variant="outline" onClick={() => { retryRef.current = 0; setReconnectNonce((n) => n + 1); refetchKlines(); }}>
                <RefreshCw className={cn("h-3.5 w-3.5", klinesLoading && "animate-spin")} /> Reconnect
              </Button>
            </>
          )}
        </div>
      </div>

      {provider === "mt5" ? (
        <Mt5LiveMarketPanel />
      ) : (
        <>

      {/* Watchlist Strip */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
        {WATCHLIST.map((sym) => {
          const t = liveTickers[sym];
          const pct = t?.price_change_percent ?? 0;
          const isUp = pct >= 0;
          return (
            <button
              key={sym}
              onClick={() => setSymbol(sym)}
              className={cn(
                "rounded-xl border p-3 text-left transition-colors bg-surface",
                symbol === sym ? "border-accent ring-1 ring-accent/40" : "border-border hover:border-accent/40"
              )}
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold">{sym.replace("USDT", "")}<span className="text-muted font-normal">/USDT</span></span>
                <span className={cn("text-[10px] font-mono inline-flex items-center", isUp ? "text-profit" : "text-loss")}>
                  {isUp ? <ArrowUpRight className="h-3 w-3" /> : <ArrowDownRight className="h-3 w-3" />}
                  {pct.toFixed(2)}%
                </span>
              </div>
              <div className="font-mono text-sm font-semibold mt-1">{t ? `${fmtPrice(t.last_price)} USDT` : "—"}</div>
            </button>
          );
        })}
      </div>

      {/* Active Pair Stats + Chart & Order Book */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
        <Card className="lg:col-span-3">
          <CardHeader className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-3 flex-wrap">
              <CardTitle className="flex items-center gap-2">
                {symbol}
                {activeTicker && (
                  <span className={cn("font-mono text-base", activeTicker.price_change_percent >= 0 ? "text-profit" : "text-loss")}>
                    {fmtPrice(activeTicker.last_price)} <span className="text-[11px] font-sans text-muted font-normal">USDT</span>
                  </span>
                )}
              </CardTitle>
              {activeTicker && (
                <div className="flex items-center gap-3 text-[11px] font-mono text-muted">
                  <span>H: {fmtPrice(activeTicker.high_24h)} USDT</span>
                  <span>L: {fmtPrice(activeTicker.low_24h)} USDT</span>
                  {lastTickAt && <span>Tick: {lastTickAt}</span>}
                </div>
              )}
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <Select value={interval} onChange={(e) => setIntervalTf(e.target.value)} className="w-20 h-8 text-xs">
                {INTERVALS.map((iv) => <option key={iv} value={iv}>{iv}</option>)}
              </Select>
              {["ema", "sma", "vwap"].map((ind) => (
                <button
                  key={ind}
                  onClick={() => toggleInd(ind)}
                  className={cn(
                    "px-2 py-1 rounded border text-[10px] uppercase font-medium",
                    indicators.includes(ind) ? "bg-accent/20 border-accent text-accent" : "border-border text-muted"
                  )}
                >
                  {ind}
                </button>
              ))}
            </div>
          </CardHeader>
          <CardContent>
            {liveCandles.length > 0 ? (
              <CandlestickChart candles={liveCandles} overlays={overlays} height={420} />
            ) : (
              <div className="h-[420px] flex items-center justify-center text-xs text-muted">
                Connecting to real-time Binance public market data…
              </div>
            )}
            <div className="mt-3 flex items-center justify-between flex-wrap gap-2 text-[11px] text-muted border-t border-border pt-2.5">
              <span>Provenance: <strong>binance_public</strong> (real spot market data, USDT-denominated, not synthetic)</span>
              <div className="flex items-center gap-3">
                <Link href="/backtesting" className="text-accent hover:underline">Open Backtesting →</Link>
                <Link href="/trades" className="text-accent hover:underline">Log Trade →</Link>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Live Top-of-Book Order Book */}
        <Card className="flex flex-col">
          <CardHeader>
            <CardTitle className="text-sm">Order Book (Top 12)</CardTitle>
            {orderbook?.spread_bps !== undefined && (
              <Badge variant="outline" className="font-mono text-[10px]">Spread {orderbook.spread_bps} bps</Badge>
            )}
          </CardHeader>
          <CardContent className="flex-1 space-y-2 text-[11px] font-mono">
            <div className="grid grid-cols-3 text-[10px] font-sans text-muted px-1">
              <span>Price (USDT)</span>
              <span className="text-right">Size</span>
              <span className="text-right">Total (USDT)</span>
            </div>
            {/* Asks (reversed so lowest ask sits near mid) */}
            <div className="space-y-0.5">
              {(orderbook?.asks || []).slice(0, 10).reverse().map((a: any, i: number) => (
                <div key={`a-${i}`} className="relative grid grid-cols-3 px-1 py-0.5 rounded overflow-hidden">
                  <div
                    className="absolute inset-y-0 right-0 bg-rose-500/15"
                    style={{ width: `${Math.min(100, (a.qty / maxAskQty) * 100)}%` }}
                  />
                  <span className="relative text-loss">{fmtPrice(a.price)}</span>
                  <span className="relative text-right">{a.qty.toFixed(4)}</span>
                  <span className="relative text-right text-muted">{Math.round(a.total).toLocaleString()}</span>
                </div>
              ))}
            </div>
            <div className="border-y border-border py-1.5 text-center font-bold text-xs">
              {orderbook?.best_bid && orderbook?.best_ask
                ? `${fmtPrice((orderbook.best_bid + orderbook.best_ask) / 2)} USDT`
                : "—"}
            </div>
            {/* Bids */}
            <div className="space-y-0.5">
              {(orderbook?.bids || []).slice(0, 10).map((b: any, i: number) => (
                <div key={`b-${i}`} className="relative grid grid-cols-3 px-1 py-0.5 rounded overflow-hidden">
                  <div
                    className="absolute inset-y-0 right-0 bg-emerald-500/15"
                    style={{ width: `${Math.min(100, (b.qty / maxBidQty) * 100)}%` }}
                  />
                  <span className="relative text-profit">{fmtPrice(b.price)}</span>
                  <span className="relative text-right">{b.qty.toFixed(4)}</span>
                  <span className="relative text-right text-muted">{Math.round(b.total).toLocaleString()}</span>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Real-Time Open Crypto Positions — Read-Only Unrealized P&L & Equity */}
      {livePnl && (
        <Card>
          <CardHeader className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="text-sm">Open Crypto Positions — Real-Time Unrealized P&amp;L &amp; Live Equity</CardTitle>
              <p className="text-[11px] text-muted mt-0.5">{livePnl.notice}</p>
            </div>
            <div className="flex items-center gap-3 text-xs font-mono flex-wrap">
              <div className="rounded border border-border px-2.5 py-1">
                <span className="text-muted font-sans mr-1.5">Realized Bal ({livePnl.reporting_currency || "USD"}):</span>
                <strong>{fmtBalance(livePnl.recorded_realized_balance, livePnl.reporting_currency || "USD")}</strong>
              </div>
              <div className="rounded border border-border px-2.5 py-1">
                <span className="text-muted font-sans mr-1.5">Live uP&amp;L:</span>
                <strong className={(livePnl.total_live_unrealized_pnl ?? 0) >= 0 ? "text-profit" : "text-loss"}>
                  {fmtSignedCurrency(livePnl.total_live_unrealized_pnl, livePnl.reporting_currency || "USD")}
                </strong>
              </div>
              <div className="rounded border border-accent/40 bg-accent/10 px-2.5 py-1">
                <span className="text-muted font-sans mr-1.5">Live Equity:</span>
                <strong>
                  {fmtBalance(livePnl.live_account_equity, livePnl.reporting_currency || "USD")}
                </strong>
              </div>
            </div>
          </CardHeader>
          {(livePnl.positions || []).length > 0 && (
            <CardContent className="overflow-x-auto pt-0">
              <table className="w-full text-xs">
                <thead className="bg-elevated/50 text-muted">
                  <tr>
                    <th className="text-left px-3 py-2">Symbol</th>
                    <th className="text-left px-3 py-2">Side</th>
                    <th className="text-right px-3 py-2">Open Qty</th>
                    <th className="text-right px-3 py-2">Entry (USDT)</th>
                    <th className="text-right px-3 py-2">Live Mark (USDT)</th>
                    <th className="text-right px-3 py-2">Live Unrealized P&amp;L</th>
                  </tr>
                </thead>
                <tbody>
                  {livePnl.positions.map((pos: any) => {
                    const acctCcy = pos.account_currency || livePnl.reporting_currency || "USD";
                    const wsPx = liveTickers[pos.binance_symbol]?.last_price;
                    const mark = wsPx || pos.mark_price;
                    const liveDiffUsdt = mark ? (pos.direction === "long" ? mark - pos.entry_price : pos.entry_price - mark) : null;
                    // For non-USD accounts, use backend FX-converted unrealized_pnl scaled by mark movement ratio or backend value
                    const liveUpnl =
                      liveDiffUsdt !== null && !pos.fx_converted
                        ? liveDiffUsdt * pos.open_quantity
                        : pos.unrealized_pnl;
                    return (
                      <tr key={pos.trade_id} className="border-t border-border/50 font-mono">
                        <td className="px-3 py-2 font-sans font-semibold">
                          <Link href={`/trades/${pos.trade_id}`} className="hover:text-accent">{pos.symbol}</Link>
                        </td>
                        <td className="px-3 py-2 uppercase">{pos.direction}</td>
                        <td className="px-3 py-2 text-right">{pos.open_quantity}</td>
                        <td className="px-3 py-2 text-right">{fmtPrice(pos.entry_price)} USDT</td>
                        <td className="px-3 py-2 text-right">{mark ? `${fmtPrice(mark)} USDT` : "—"}</td>
                        <td className={cn("px-3 py-2 text-right font-semibold", (liveUpnl ?? 0) >= 0 ? "text-profit" : "text-loss")}>
                          {fmtSignedCurrency(liveUpnl, acctCcy)}
                          {pos.fx_converted && pos.unrealized_pnl_usdt !== null && (
                            <span className="block text-[10px] text-muted font-normal">
                              ({fmtSignedCurrency(pos.unrealized_pnl_usdt, "USDT")} USDT)
                            </span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </CardContent>
          )}
        </Card>
      )}
        </>
      )}
    </div>
  );
}

"use client";

import React, { useEffect, useState, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Play, Pause, RotateCcw, StepForward, Upload, Search } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import { CandlestickChart } from "@/components/charts/CandlestickChart";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Input, Select } from "@/components/ui/primitives";

function ReplayInner() {
  const sp = useSearchParams();
  const toast = useAppStore((s) => s.toast);
  const [tradeId, setTradeId] = useState(sp.get("tradeId") || "");
  const [timeframe, setTimeframe] = useState("15m");
  const [playing, setPlaying] = useState(false);
  const [speedMs, setSpeedMs] = useState(500);
  const [barIdx, setBarIdx] = useState(40);
  const [activeIndicators, setActiveIndicators] = useState<string[]>(["ema", "vwap"]);
  const [symbolQuery, setSymbolQuery] = useState("");
  const [searchResults, setSearchResults] = useState<any[]>([]);

  const runSymbolSearch = async () => {
    try {
      const res = await apiFetch(`/api/v1/replay/symbols/search?q=${encodeURIComponent(symbolQuery)}`);
      setSearchResults(res.results || []);
    } catch (err: any) {
      toast({ title: "Symbol search failed", description: err.message, variant: "error" });
    }
  };

  const fetchRealMarketData = async (symbol: string, assetClass: string, provider?: string) => {
    try {
      const res = await apiFetch("/api/v1/replay/candles/fetch-smart", {
        method: "POST",
        body: JSON.stringify({ symbol, asset_class: assetClass, timeframe, preferred_provider: provider, limit: 120 }),
      });
      toast({
        title: `Loaded ${res.candles.length} candles (${res.provider_used})`,
        description: res.is_synthetic ? "Synthetic data" : `Real market data · cached: ${res.cached} · gaps: ${res.gaps.length}`,
        variant: "success",
      });
      setSearchResults([]);
    } catch (err: any) {
      toast({ title: "Market data unavailable", description: err.message, variant: "error" });
    }
  };

  const { data: tradesResp } = useQuery({
    queryKey: ["trades-for-replay"],
    queryFn: () => apiFetch("/api/v1/trades?page_size=50"),
  });
  const trades = tradesResp?.items || [];

  useEffect(() => {
    if (!tradeId && trades.length > 0) setTradeId(trades[0].id);
  }, [trades, tradeId]);

  const { data: replay } = useQuery({
    queryKey: ["replay-view", tradeId, timeframe],
    queryFn: () => apiFetch(`/api/v1/replay/trade/${tradeId}?timeframe=${timeframe}&indicators=ema,sma,vwap,bb,rsi,macd,atr`),
    enabled: !!tradeId,
  });

  const allCandles = replay?.candles || [];
  useEffect(() => {
    if (allCandles.length > 0) setBarIdx(Math.min(45, allCandles.length));
  }, [tradeId, timeframe, allCandles.length]);

  useEffect(() => {
    if (!playing || allCandles.length === 0) return;
    const timer = setInterval(() => {
      setBarIdx((prev) => {
        if (prev >= allCandles.length) {
          setPlaying(false);
          return prev;
        }
        return prev + 1;
      });
    }, speedMs);
    return () => clearInterval(timer);
  }, [playing, speedMs, allCandles.length]);

  const visible = allCandles.slice(0, barIdx);
  const lastTime = visible.length ? visible[visible.length - 1].time : 0;
  const visibleMarkers = (replay?.markers || []).filter((m: any) => m.time <= lastTime);

  const overlays = [];
  if (replay?.indicators) {
    if (activeIndicators.includes("ema")) {
      overlays.push({ name: "EMA 9", color: "#38BDF8", data: (replay.indicators.ema9 || []).filter((p: any) => p.time <= lastTime) });
      overlays.push({ name: "EMA 21", color: "#818CF8", data: (replay.indicators.ema21 || []).filter((p: any) => p.time <= lastTime) });
    }
    if (activeIndicators.includes("sma")) {
      overlays.push({ name: "SMA 20", color: "#F59E0B", data: (replay.indicators.sma20 || []).filter((p: any) => p.time <= lastTime) });
    }
    if (activeIndicators.includes("vwap")) {
      overlays.push({ name: "VWAP", color: "#EC4899", data: (replay.indicators.vwap || []).filter((p: any) => p.time <= lastTime) });
    }
    if (activeIndicators.includes("bb") && replay.indicators.bollinger) {
      overlays.push({ name: "BB Upper", color: "#64748B", data: (replay.indicators.bollinger.upper || []).filter((p: any) => p.time <= lastTime) });
      overlays.push({ name: "BB Lower", color: "#64748B", data: (replay.indicators.bollinger.lower || []).filter((p: any) => p.time <= lastTime) });
    }
  }

  const toggleInd = (ind: string) =>
    setActiveIndicators((p) => (p.includes(ind) ? p.filter((x) => x !== ind) : [...p, ind]));

  const uploadOhlcv = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !replay?.trade?.symbol) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("symbol", replay.trade.symbol);
    fd.append("timeframe", timeframe);
    try {
      const res = await apiFetch("/api/v1/replay/candles/upload", { method: "POST", body: fd });
      toast({ title: "OHLCV candles uploaded", description: `${res.inserted} bars saved for ${res.symbol}.` });
    } catch (err: any) {
      toast({ title: "Upload failed", description: err.message, variant: "error" });
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Historical Trade Replay</h1>
          <p className="text-xs text-muted">Step candle-by-candle through entries, exits, and indicator confluence.</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          {replay?.is_synthetic && <Badge variant="warn">Synthetic Context Data</Badge>}
          <label className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border px-3 text-xs font-medium cursor-pointer hover:bg-elevated">
            <Upload className="h-3.5 w-3.5" /> Upload OHLCV CSV
            <input type="file" accept=".csv" className="hidden" onChange={uploadOhlcv} />
          </label>
        </div>
      </div>

      {/* Selector & Controls */}
      <Card className="p-3 space-y-2.5">
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center gap-1.5">
            <Input
              value={symbolQuery}
              onChange={(e) => setSymbolQuery(e.target.value)}
              placeholder="Search symbol (e.g. BTCUSDT, NVDA)"
              className="w-56 h-8 text-xs"
            />
            <Button size="sm" variant="outline" onClick={runSymbolSearch}>
              <Search className="h-3.5 w-3.5" /> Search
            </Button>
          </div>
          {searchResults.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {searchResults.slice(0, 6).map((s: any) => (
                <button
                  key={`${s.symbol}-${s.exchange}`}
                  onClick={() => fetchRealMarketData(s.symbol, s.asset_class, s.provider)}
                  className="rounded border border-border bg-canvas px-2 py-1 text-[10px] hover:border-accent hover:text-accent"
                >
                  {s.symbol} <span className="text-muted">({s.exchange})</span>
                </button>
              ))}
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3">
        <Select value={tradeId} onChange={(e) => setTradeId(e.target.value)} className="w-64 h-8 text-xs">
          {trades.map((t: any) => (
            <option key={t.id} value={t.id}>
              {t.symbol} · {t.direction.toUpperCase()} · {t.entry_time?.slice(0, 10)} (${t.net_pnl})
            </option>
          ))}
        </Select>
        <Select value={timeframe} onChange={(e) => setTimeframe(e.target.value)} className="w-24 h-8 text-xs">
          {["1m", "5m", "15m", "1h", "4h", "1d"].map((tf) => <option key={tf} value={tf}>{tf}</option>)}
        </Select>
        <div className="flex items-center gap-1.5">
          <Button size="icon" variant="outline" onClick={() => { setPlaying(false); setBarIdx(Math.min(20, allCandles.length)); }} title="Restart">
            <RotateCcw className="h-3.5 w-3.5" />
          </Button>
          <Button size="sm" onClick={() => setPlaying((p) => !p)}>
            {playing ? <><Pause className="h-3.5 w-3.5" /> Pause</> : <><Play className="h-3.5 w-3.5" /> Play</>}
          </Button>
          <Button size="icon" variant="outline" onClick={() => setBarIdx((i) => Math.min(allCandles.length, i + 1))} title="Step Forward">
            <StepForward className="h-3.5 w-3.5" />
          </Button>
          <Select value={String(speedMs)} onChange={(e) => setSpeedMs(Number(e.target.value))} className="w-24 h-8 text-xs">
            <option value="1000">1x</option>
            <option value="500">2x</option>
            <option value="200">5x</option>
            <option value="80">10x</option>
          </Select>
        </div>
        <div className="flex items-center gap-1.5 ml-auto text-[11px]">
          {["ema", "sma", "vwap", "bb"].map((ind) => (
            <button
              key={ind}
              onClick={() => toggleInd(ind)}
              className={`px-2 py-1 rounded border uppercase font-medium ${activeIndicators.includes(ind) ? "bg-accent/20 border-accent text-accent" : "border-border text-muted"}`}
            >
              {ind}
            </button>
          ))}
        </div>
        </div>
      </Card>

      {replay?.notice && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-400">
          {replay.notice}
        </div>
      )}

      <Card>
        <CardHeader>
          <div className="flex items-center gap-3 flex-wrap">
            <CardTitle>{replay?.trade ? `${replay.trade.symbol} (${replay.trade.direction.toUpperCase()})` : "Select a trade"}</CardTitle>
            {replay?.mfe_mae?.mfe !== null && replay?.mfe_mae?.mfe !== undefined && (
              <Badge variant="profit">MFE ${replay.mfe_mae.mfe}</Badge>
            )}
            {replay?.mfe_mae?.mae !== null && replay?.mfe_mae?.mae !== undefined && (
              <Badge variant="loss">MAE ${replay.mfe_mae.mae}</Badge>
            )}
          </div>
          <span className="text-[11px] font-mono text-muted">Bar {barIdx} / {allCandles.length}</span>
        </CardHeader>
        <CardContent className="space-y-3">
          {visible.length > 0 ? (
            <CandlestickChart
              candles={visible}
              markers={visibleMarkers}
              overlays={overlays}
              priceLines={
                replay?.trade
                  ? [
                      ...(replay.trade.stop_loss ? [{ price: replay.trade.stop_loss, color: "#EF4444", title: "SL" }] : []),
                      ...(replay.trade.profit_target ? [{ price: replay.trade.profit_target, color: "#10B981", title: "TP" }] : []),
                    ]
                  : []
              }
              height={440}
            />
          ) : (
            <div className="py-16 text-center text-xs text-muted">No trades available to replay yet.</div>
          )}
          {allCandles.length > 0 && (
            <input
              type="range"
              min={5}
              max={allCandles.length}
              value={barIdx}
              onChange={(e) => setBarIdx(Number(e.target.value))}
              className="w-full accent-accent"
            />
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export default function ReplayPage() {
  return (
    <Suspense fallback={<div className="text-xs text-muted p-6">Loading replay engine…</div>}>
      <ReplayInner />
    </Suspense>
  );
}

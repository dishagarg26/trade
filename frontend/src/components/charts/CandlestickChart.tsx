"use client";

import React, { useEffect, useRef } from "react";
import { createChart, ColorType, CrosshairMode, IChartApi, Time } from "lightweight-charts";
import { useAppStore } from "@/lib/store";

export interface CandlePoint {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number;
}

export interface ChartMarker {
  time: number;
  position: "aboveBar" | "belowBar" | "inBar";
  color: string;
  shape: "arrowUp" | "arrowDown" | "circle" | "square";
  text: string;
}

export interface LineOverlay {
  name: string;
  color: string;
  data: { time: number; value: number }[];
  lineWidth?: number;
}

export function CandlestickChart({
  candles,
  markers = [],
  overlays = [],
  priceLines = [],
  height = 420,
}: {
  candles: CandlePoint[];
  markers?: ChartMarker[];
  overlays?: LineOverlay[];
  priceLines?: { price: number; color: string; title: string }[];
  height?: number;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const theme = useAppStore((s) => s.theme);

  useEffect(() => {
    if (!containerRef.current) return;
    const isDark = theme === "dark";

    const chart = createChart(containerRef.current, {
      height,
      layout: {
        background: { type: ColorType.Solid, color: isDark ? "#0E1420" : "#FFFFFF" },
        textColor: isDark ? "#8494AB" : "#475569",
      },
      grid: {
        vertLines: { color: isDark ? "rgba(31,42,62,0.55)" : "rgba(226,232,240,0.8)" },
        horzLines: { color: isDark ? "rgba(31,42,62,0.55)" : "rgba(226,232,240,0.8)" },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: isDark ? "#1F2A3E" : "#DFE5EE" },
      timeScale: {
        borderColor: isDark ? "#1F2A3E" : "#DFE5EE",
        timeVisible: true,
        secondsVisible: false,
      },
    });
    chartRef.current = chart;

    const candleSeries = chart.addCandlestickSeries({
      upColor: "#10B981",
      downColor: "#EF4444",
      borderUpColor: "#10B981",
      borderDownColor: "#EF4444",
      wickUpColor: "#10B981",
      wickDownColor: "#EF4444",
    });

    const sortedCandles = [...candles].sort((a, b) => a.time - b.time);
    const deduped: CandlePoint[] = [];
    for (const c of sortedCandles) {
      if (deduped.length === 0 || deduped[deduped.length - 1].time !== c.time) {
        deduped.push(c);
      }
    }

    candleSeries.setData(
      deduped.map((c) => ({
        time: c.time as Time,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      }))
    );

    if (markers.length > 0) {
      const sortedMarkers = [...markers].sort((a, b) => a.time - b.time);
      candleSeries.setMarkers(
        sortedMarkers.map((m) => ({
          time: m.time as Time,
          position: m.position,
          color: m.color,
          shape: m.shape,
          text: m.text,
        }))
      );
    }

    priceLines.forEach((pl) => {
      candleSeries.createPriceLine({
        price: pl.price,
        color: pl.color,
        lineWidth: 1,
        lineStyle: 2,
        axisLabelVisible: true,
        title: pl.title,
      });
    });

    // Volume histogram
    if (deduped.some((c) => (c.volume ?? 0) > 0)) {
      const volSeries = chart.addHistogramSeries({
        priceFormat: { type: "volume" },
        priceScaleId: "",
      });
      volSeries.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      volSeries.setData(
        deduped.map((c) => ({
          time: c.time as Time,
          value: c.volume || 0,
          color: c.close >= c.open ? "rgba(16,185,129,0.28)" : "rgba(239,68,68,0.28)",
        }))
      );
    }

    // Line overlays (SMA, EMA, VWAP, BB)
    overlays.forEach((ov) => {
      if (!ov.data.length) return;
      const s = chart.addLineSeries({
        color: ov.color,
        lineWidth: (ov.lineWidth || 1) as 1 | 2 | 3 | 4,
        priceLineVisible: false,
        lastValueVisible: false,
        title: ov.name,
      });
      const seen = new Set<number>();
      const clean = ov.data
        .filter((p) => {
          if (seen.has(p.time)) return false;
          seen.add(p.time);
          return true;
        })
        .sort((a, b) => a.time - b.time)
        .map((p) => ({ time: p.time as Time, value: p.value }));
      s.setData(clean);
    });

    chart.timeScale().fitContent();

    const ro = new ResizeObserver(() => {
      if (containerRef.current && chartRef.current) {
        chartRef.current.applyOptions({ width: containerRef.current.clientWidth });
      }
    });
    ro.observe(containerRef.current);

    return () => {
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
    };
  }, [candles, markers, overlays, priceLines, height, theme]);

  return <div ref={containerRef} className="w-full rounded-lg overflow-hidden" style={{ height }} />;
}

"""Technical indicators computed purely from OHLCV candles (no look-ahead bias)."""
from __future__ import annotations

from typing import Sequence


def _close_list(candles: Sequence[dict]) -> list[float]:
    return [float(c["close"]) for c in candles]


def sma(candles: Sequence[dict], period: int = 20) -> list[dict]:
    closes = _close_list(candles)
    out = []
    running = 0.0
    for i, c in enumerate(closes):
        running += c
        if i >= period:
            running -= closes[i - period]
        if i >= period - 1:
            out.append({"time": candles[i]["time"], "value": round(running / period, 6)})
    return out


def ema(candles: Sequence[dict], period: int = 20) -> list[dict]:
    closes = _close_list(candles)
    if len(closes) < period:
        return []
    k = 2.0 / (period + 1)
    prev = sum(closes[:period]) / period
    out = [{"time": candles[period - 1]["time"], "value": round(prev, 6)}]
    for i in range(period, len(closes)):
        prev = closes[i] * k + prev * (1 - k)
        out.append({"time": candles[i]["time"], "value": round(prev, 6)})
    return out


def rsi(candles: Sequence[dict], period: int = 14) -> list[dict]:
    closes = _close_list(candles)
    if len(closes) <= period:
        return []
    gains = []
    losses = []
    for i in range(1, period + 1):
        delta = closes[i] - closes[i - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    out = []
    rs = avg_gain / avg_loss if avg_loss > 0 else None
    val = 100.0 if rs is None else 100.0 - (100.0 / (1.0 + rs))
    out.append({"time": candles[period]["time"], "value": round(val, 2)})
    for i in range(period + 1, len(closes)):
        delta = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(delta, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-delta, 0.0)) / period
        rs = avg_gain / avg_loss if avg_loss > 0 else None
        val = 100.0 if rs is None else 100.0 - (100.0 / (1.0 + rs))
        out.append({"time": candles[i]["time"], "value": round(val, 2)})
    return out


def macd(candles: Sequence[dict], fast: int = 12, slow: int = 26, signal: int = 9) -> dict:
    fast_ema = ema(candles, fast)
    slow_ema = ema(candles, slow)
    slow_map = {p["time"]: p["value"] for p in slow_ema}
    macd_line = []
    for p in fast_ema:
        if p["time"] in slow_map:
            macd_line.append({"time": p["time"], "value": round(p["value"] - slow_map[p["time"]], 6)})
    if len(macd_line) < signal:
        return {"macd": macd_line, "signal": [], "histogram": []}
    k = 2.0 / (signal + 1)
    prev = sum(p["value"] for p in macd_line[:signal]) / signal
    signal_line = [{"time": macd_line[signal - 1]["time"], "value": round(prev, 6)}]
    for i in range(signal, len(macd_line)):
        prev = macd_line[i]["value"] * k + prev * (1 - k)
        signal_line.append({"time": macd_line[i]["time"], "value": round(prev, 6)})
    sig_map = {p["time"]: p["value"] for p in signal_line}
    hist = [
        {"time": p["time"], "value": round(p["value"] - sig_map[p["time"]], 6)}
        for p in macd_line
        if p["time"] in sig_map
    ]
    return {"macd": macd_line, "signal": signal_line, "histogram": hist}


def bollinger_bands(candles: Sequence[dict], period: int = 20, std_dev: float = 2.0) -> dict:
    closes = _close_list(candles)
    upper, middle, lower = [], [], []
    for i in range(period - 1, len(closes)):
        window = closes[i - period + 1 : i + 1]
        mean = sum(window) / period
        variance = sum((x - mean) ** 2 for x in window) / period
        sd = variance ** 0.5
        t = candles[i]["time"]
        middle.append({"time": t, "value": round(mean, 6)})
        upper.append({"time": t, "value": round(mean + std_dev * sd, 6)})
        lower.append({"time": t, "value": round(mean - std_dev * sd, 6)})
    return {"upper": upper, "middle": middle, "lower": lower}


def vwap(candles: Sequence[dict]) -> list[dict]:
    cum_pv = 0.0
    cum_vol = 0.0
    out = []
    current_day = None
    for c in candles:
        t = c["time"]
        day_key = str(t)[:10] if isinstance(t, str) else None
        if day_key and day_key != current_day:
            cum_pv = 0.0
            cum_vol = 0.0
            current_day = day_key
        tp = (float(c["high"]) + float(c["low"]) + float(c["close"])) / 3.0
        vol = max(float(c.get("volume", 0.0)), 0.0)
        cum_pv += tp * vol
        cum_vol += vol
        if cum_vol > 0:
            out.append({"time": t, "value": round(cum_pv / cum_vol, 6)})
    return out


def atr(candles: Sequence[dict], period: int = 14) -> list[dict]:
    if len(candles) <= period:
        return []
    trs = []
    for i in range(1, len(candles)):
        h = float(candles[i]["high"])
        l = float(candles[i]["low"])
        pc = float(candles[i - 1]["close"])
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if len(trs) < period:
        return []
    prev = sum(trs[:period]) / period
    out = [{"time": candles[period]["time"], "value": round(prev, 6)}]
    for i in range(period, len(trs)):
        prev = (prev * (period - 1) + trs[i]) / period
        out.append({"time": candles[i + 1]["time"], "value": round(prev, 6)})
    return out

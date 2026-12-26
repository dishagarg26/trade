"""Historical Market Data & Trade Replay API.

Transparency guarantee:
- Supports uploading verified OHLCV CSV data into `market_candles`.
- Supports opt-in synthetic candle generation explicitly tagged `data_source="synthetic_demo"`.
- Never disguises synthetic candles as real historical market prices.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.v1.helpers import serialize_trade
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import MarketCandle, Trade, User
from app.services.backtest_engine import generate_synthetic_candles
from app.services.indicators import atr, bollinger_bands, ema, macd, rsi, sma, vwap

router = APIRouter(prefix="/replay", tags=["Market Data & Trade Replay"])


class SyntheticSeriesRequest(BaseModel):
    symbol: str = "DEMO_SPY"
    timeframe: str = "1h"
    count: int = 220
    base_price: float = 520.0
    seed: int = 42


def _candle_to_chart_dict(c: MarketCandle) -> dict:
    ts = c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)
    return {
        "time": int(ts.timestamp()),
        "iso": ts.isoformat(),
        "open": float(c.open),
        "high": float(c.high),
        "low": float(c.low),
        "close": float(c.close),
        "volume": float(c.volume),
        "data_source": c.data_source,
    }


def _compute_indicators(chart_candles: list[dict], requested: list[str]) -> dict:
    out: dict = {}
    for ind in requested:
        name = ind.lower().strip()
        if name == "sma":
            out["sma20"] = sma(chart_candles, 20)
            out["sma50"] = sma(chart_candles, 50)
        elif name == "ema":
            out["ema9"] = ema(chart_candles, 9)
            out["ema21"] = ema(chart_candles, 21)
        elif name == "rsi":
            out["rsi14"] = rsi(chart_candles, 14)
        elif name == "macd":
            out["macd"] = macd(chart_candles)
        elif name == "bb":
            out["bollinger"] = bollinger_bands(chart_candles, 20, 2.0)
        elif name == "vwap":
            out["vwap"] = vwap(chart_candles)
        elif name == "atr":
            out["atr14"] = atr(chart_candles, 14)
    return out


def ensure_candles(
    db: Session,
    symbol: str,
    timeframe: str,
    data_source: str = "synthetic_demo",
    count: int = 200,
    base_price: float = 100.0,
    start_dt: Optional[datetime] = None,
) -> list[MarketCandle]:
    sym = symbol.upper().strip()
    existing = (
        db.query(MarketCandle)
        .filter(
            MarketCandle.symbol == sym,
            MarketCandle.timeframe == timeframe,
            MarketCandle.data_source == data_source,
        )
        .order_by(MarketCandle.timestamp.asc())
        .all()
    )
    if existing:
        return existing
    if data_source != "synthetic_demo":
        return []
    gen = generate_synthetic_candles(sym, timeframe=timeframe, count=count, base_price=base_price, start_dt=start_dt)
    objs = [
        MarketCandle(
            symbol=sym,
            timeframe=timeframe,
            timestamp=g["timestamp"],
            open=g["open"],
            high=g["high"],
            low=g["low"],
            close=g["close"],
            volume=g["volume"],
            data_source="synthetic_demo",
        )
        for g in gen
    ]
    db.add_all(objs)
    db.commit()
    return objs


@router.get("/symbols")
def list_available_symbols(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(MarketCandle.symbol, MarketCandle.timeframe, MarketCandle.data_source)
        .distinct()
        .all()
    )
    return [{"symbol": r[0], "timeframe": r[1], "data_source": r[2]} for r in rows]


@router.post("/candles/upload")
async def upload_candles_csv(
    file: UploadFile = File(...),
    symbol: str = Form(...),
    timeframe: str = Form("1h"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    content = await file.read()
    try:
        df = pd.read_csv(io.BytesIO(content))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid CSV file: {exc}")
    df.columns = [str(c).strip().lower() for c in df.columns]
    required = {"timestamp", "open", "high", "low", "close"}
    if not required.issubset(set(df.columns)):
        raise HTTPException(status_code=400, detail=f"CSV must contain columns: {', '.join(sorted(required))}")

    sym = symbol.upper().strip()
    inserted = 0
    for _, row in df.iterrows():
        ts = pd.to_datetime(row["timestamp"], utc=True).to_pydatetime()
        exists = db.query(MarketCandle).filter(
            MarketCandle.symbol == sym,
            MarketCandle.timeframe == timeframe,
            MarketCandle.timestamp == ts,
            MarketCandle.data_source == "csv_upload",
        ).first()
        if exists:
            continue
        db.add(MarketCandle(
            symbol=sym,
            timeframe=timeframe,
            timestamp=ts,
            open=Decimal(str(row["open"])),
            high=Decimal(str(row["high"])),
            low=Decimal(str(row["low"])),
            close=Decimal(str(row["close"])),
            volume=Decimal(str(row.get("volume", 0) or 0)),
            data_source="csv_upload",
            owner_user_id=user.id,
        ))
        inserted += 1
    db.commit()
    return {"ok": True, "symbol": sym, "timeframe": timeframe, "inserted": inserted, "data_source": "csv_upload"}


@router.post("/candles/generate-synthetic")
def generate_synthetic_endpoint(
    payload: SyntheticSeriesRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sym = payload.symbol.upper().strip()
    count = max(60, min(payload.count, 1000))
    db.query(MarketCandle).filter(
        MarketCandle.symbol == sym,
        MarketCandle.timeframe == payload.timeframe,
        MarketCandle.data_source == "synthetic_demo",
    ).delete()
    db.commit()
    candles = ensure_candles(db, sym, payload.timeframe, "synthetic_demo", count=count, base_price=payload.base_price)
    return {
        "symbol": sym,
        "timeframe": payload.timeframe,
        "count": len(candles),
        "data_source": "synthetic_demo",
        "notice": "Clearly labeled synthetic OHLCV candles generated for testing and offline replay only.",
    }


@router.get("/candles")
def get_candles(
    symbol: str,
    timeframe: str = "1h",
    data_source: str = "synthetic_demo",
    indicators: str = Query("ema,vwap,rsi"),
    limit: int = Query(300, ge=20, le=1000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    candles = ensure_candles(db, symbol, timeframe, data_source, count=min(limit, 240))
    chart = [_candle_to_chart_dict(c) for c in candles[-limit:]]
    ind_list = [i for i in indicators.split(",") if i.strip()]
    return {
        "symbol": symbol.upper().strip(),
        "timeframe": timeframe,
        "data_source": data_source,
        "is_synthetic": data_source == "synthetic_demo",
        "candles": chart,
        "indicators": _compute_indicators(chart, ind_list) if chart else {},
    }


@router.get("/trade/{trade_id}")
def get_trade_replay(
    trade_id: str,
    timeframe: str = "15m",
    indicators: str = "ema,sma,vwap,rsi,macd,bb,atr",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.user_id == user.id).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")

    # Prefer real csv_upload candles for the symbol if available
    real_candles = (
        db.query(MarketCandle)
        .filter(MarketCandle.symbol == trade.symbol, MarketCandle.timeframe == timeframe, MarketCandle.data_source != "synthetic_demo")
        .order_by(MarketCandle.timestamp.asc())
        .all()
    )
    if real_candles:
        data_source = real_candles[0].data_source
        candles = real_candles
    else:
        data_source = "synthetic_demo"
        tf_min = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}.get(timeframe, 15)
        start_dt = (trade.entry_time.replace(tzinfo=timezone.utc) if trade.entry_time.tzinfo is None else trade.entry_time) - timedelta(minutes=tf_min * 40)
        candles = ensure_candles(
            db,
            symbol=f"REPLAY_{trade.symbol}_{trade.id[:6].upper()}",
            timeframe=timeframe,
            data_source="synthetic_demo",
            count=140,
            base_price=float(trade.entry_price),
            start_dt=start_dt,
        )

    chart = [_candle_to_chart_dict(c) for c in candles]
    entry_ts = int((trade.entry_time.replace(tzinfo=timezone.utc) if trade.entry_time.tzinfo is None else trade.entry_time).timestamp())
    exit_ts = int((trade.exit_time.replace(tzinfo=timezone.utc) if trade.exit_time.tzinfo is None else trade.exit_time).timestamp()) if trade.exit_time else None

    markers = []
    if chart:
        entry_bar = min(chart, key=lambda c: abs(c["time"] - entry_ts))
        markers.append({
            "time": entry_bar["time"],
            "position": "belowBar" if trade.direction == "long" else "aboveBar",
            "color": "#10B981" if trade.direction == "long" else "#EF4444",
            "shape": "arrowUp" if trade.direction == "long" else "arrowDown",
            "text": f"ENTRY {trade.direction.upper()} @ {float(trade.entry_price):.2f}",
        })
        if exit_ts and trade.exit_price is not None:
            exit_bar = min(chart, key=lambda c: abs(c["time"] - exit_ts))
            markers.append({
                "time": exit_bar["time"],
                "position": "aboveBar" if trade.direction == "long" else "belowBar",
                "color": "#6366F1",
                "shape": "circle",
                "text": f"EXIT @ {float(trade.exit_price):.2f}",
            })

    return {
        "trade": serialize_trade(trade, include_details=True),
        "timeframe": timeframe,
        "data_source": data_source,
        "is_synthetic": data_source == "synthetic_demo",
        "notice": (
            "Displaying clearly labeled synthetic price context anchored to your trade's entry timestamp/price. Upload real CSV OHLCV data for exact historical tape."
            if data_source == "synthetic_demo"
            else f"Loaded verified candles from {data_source}."
        ),
        "candles": chart,
        "markers": markers,
        "indicators": _compute_indicators(chart, [i for i in indicators.split(",") if i.strip()]),
    }

"""Real-Time Binance Public Market Data REST & WebSocket Relay API (Phase 10)."""
from __future__ import annotations

import asyncio
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import User
from app.services.live_market_service import (
    BINANCE_WS_BASE,
    LIVE_CRYPTO_SYMBOLS,
    VALID_INTERVALS,
    compute_live_crypto_unrealized,
    fetch_live_klines,
    fetch_live_orderbook,
    fetch_live_tickers,
    normalize_ws_kline_message,
)

router = APIRouter(prefix="/live", tags=["Live Market Data"])
ws_router = APIRouter(tags=["Live Market Data WS"])


@router.get("/symbols")
def list_live_symbols(user: User = Depends(get_current_user)):
    return {
        "provider": "binance_public",
        "is_synthetic": False,
        "requires_api_key": False,
        "ws_base_url": BINANCE_WS_BASE,
        "supported_intervals": sorted(VALID_INTERVALS),
        "symbols": LIVE_CRYPTO_SYMBOLS,
        "note": "Read-only public Binance Spot market data. Real-time WebSocket connects directly from your browser to wss://stream.binance.com:9443 with automatic REST polling fallback.",
    }


@router.get("/tickers")
def get_live_tickers(
    symbols: Optional[str] = Query(default=None, description="Comma-separated Binance pairs"),
    user: User = Depends(get_current_user),
):
    sym_list = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    try:
        return fetch_live_tickers(sym_list)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.get("/klines")
def get_live_klines(
    symbol: str = Query(default="BTCUSDT"),
    interval: str = Query(default="1m"),
    limit: int = Query(default=120, ge=10, le=500),
    user: User = Depends(get_current_user),
):
    try:
        return fetch_live_klines(symbol=symbol, interval=interval, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.get("/orderbook")
def get_live_orderbook(
    symbol: str = Query(default="BTCUSDT"),
    limit: int = Query(default=15, ge=5, le=50),
    user: User = Depends(get_current_user),
):
    try:
        return fetch_live_orderbook(symbol=symbol, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.get("/positions-pnl")
def get_live_positions_pnl(
    account_id: Optional[str] = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Read-only real-time unrealized P&L and live equity for open crypto positions."""
    return compute_live_crypto_unrealized(db, user.id, account_id=account_id)


@ws_router.websocket("/ws/market/{symbol}")
async def relay_binance_kline_stream(websocket: WebSocket, symbol: str, interval: str = "1m"):
    """Persistent-host WebSocket relay forwarding real Binance public kline frames.

    Note: Vercel Serverless Python Functions do not hold indefinite WebSockets; in serverless
    deployments the frontend connects directly to Binance's public WSS endpoint with REST fallback.
    """
    await websocket.accept()
    sym = symbol.lower().replace("/", "").replace("-", "").strip()
    iv = interval.lower().strip()
    if not sym.isalnum() or iv not in VALID_INTERVALS:
        await websocket.send_json({"type": "error", "detail": "Invalid symbol or interval."})
        await websocket.close(code=1008)
        return

    upstream_url = f"{BINANCE_WS_BASE}/ws/{sym}@kline_{iv}"
    try:
        import websockets

        async with websockets.connect(upstream_url, ping_interval=20, open_timeout=10) as upstream:
            async for raw in upstream:
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                norm = normalize_ws_kline_message(msg)
                if norm:
                    await websocket.send_json(norm)
    except WebSocketDisconnect:
        return
    except asyncio.CancelledError:
        return
    except Exception as exc:
        try:
            await websocket.send_json({"type": "error", "detail": f"Upstream stream closed: {str(exc)[:180]}"})
            await websocket.close()
        except Exception:
            pass

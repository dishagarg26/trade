"""WebSocket endpoint for real-time workspace notifications & replay heartbeat."""
from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.security import decode_token

router = APIRouter(tags=["WebSockets"])


@router.websocket("/ws/live")
async def websocket_live(websocket: WebSocket):
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4401)
        return
    payload = decode_token(token, expected_type="access")
    if not payload:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    await websocket.send_json({"type": "connected", "user_id": payload["sub"]})
    try:
        while True:
            msg = await websocket.receive_json()
            if msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass

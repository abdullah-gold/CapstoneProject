"""WebSocket price stream for the app layer."""

from __future__ import annotations

import asyncio
import json
from contextlib import suppress

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from . import prices
from .errors import ApiError
from .util import now_iso

router = APIRouter(prefix="/v1")


@router.websocket("/ws/prices")
async def price_stream(websocket: WebSocket, symbols: str | None = Query(default=None)) -> None:
    """Stream current prices. Public, read-only, and explicitly labelled demo/live."""
    settings = websocket.app.state.settings
    demo = settings.data_source == "demo"
    await websocket.accept()
    send_lock = asyncio.Lock()

    async def send_json(payload: dict) -> None:
        async with send_lock:
            await websocket.send_json(payload)

    try:
        selected = prices.parse_symbols(symbols)
    except ApiError as exc:
        await send_json({"type": "error", "detail": exc.detail})
        await websocket.close(code=1008)
        return

    stop = asyncio.Event()

    async def sender() -> None:
        try:
            while not stop.is_set():
                try:
                    payload = prices.snapshot(selected, demo=demo)
                except ApiError as exc:
                    payload = {"type": "error", "detail": exc.detail}
                await send_json(payload)
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=settings.ws_price_interval_seconds)
        except (WebSocketDisconnect, RuntimeError):
            stop.set()

    sender_task = asyncio.create_task(sender())
    try:
        while not stop.is_set():
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                await send_json({"type": "error", "detail": "Send JSON text messages."})
                continue
            if not isinstance(message, dict):
                await send_json({"type": "error", "detail": "Send a JSON object."})
                continue
            mtype = message.get("type")
            if mtype == "ping":
                await send_json({"type": "pong", "updatedAt": now_iso()})
            elif mtype == "subscribe":
                requested = message.get("symbols")
                try:
                    parsed = prices.parse_symbols(requested)
                except ApiError as exc:
                    await send_json({"type": "error", "detail": exc.detail})
                    continue
                selected[:] = parsed
                try:
                    payload = prices.snapshot(selected, demo=demo)
                except ApiError as exc:
                    payload = {"type": "error", "detail": exc.detail}
                await send_json(payload)
            else:
                await send_json({"type": "error", "detail": "Unknown message type. Use ping or subscribe."})
    except WebSocketDisconnect:
        pass
    finally:
        stop.set()
        sender_task.cancel()
        with suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
            await sender_task

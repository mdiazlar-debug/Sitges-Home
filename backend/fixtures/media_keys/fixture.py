"""Media keys fixture: play/pause, seek +/-10s, next/prev, mute."""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.core.os_adapter import os_adapter

logger = logging.getLogger("sitges_home.media_keys")
router = APIRouter()

MediaAction = Literal[
    "play_pause",
    "next",
    "previous",
    "stop",
    "mute",
    "seek_backward",
    "seek_forward",
]


class MediaActionRequest(BaseModel):
    action: MediaAction


@router.post("/action")
def trigger_media_action(payload: MediaActionRequest) -> dict[str, Any]:
    result = os_adapter.send_media_key(payload.action)
    log_line = (
        f"[media_keys] action={payload.action} | ok={result.get('ok')} | "
        f"method={result.get('method')} | sizeof_input={result.get('sizeof_input')} | "
        f"inserted={result.get('inserted')}/{result.get('expected')} | "
        f"last_error={result.get('last_error')}"
    )
    logger.info(log_line)
    print(log_line, flush=True)
    if not result.get("ok"):
        raise HTTPException(
            status_code=400,
            detail=result.get("error") or f"Acción multimedia fallida: {payload.action}",
        )
    return result


def media_control(action: str) -> dict[str, Any]:
    """Ejecuta una acción multimedia del sistema (play_pause, next, previous, seek_forward, seek_backward, mute)."""
    return os_adapter.send_media_key(action)


TOOLS = [media_control]
LOCAL_HANDLERS = {"media_control": media_control}

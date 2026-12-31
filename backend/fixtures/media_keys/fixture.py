"""Media keys fixture: Windows SMTC hybrid control + SendInput fallback."""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from backend.core.os_adapter import os_adapter

logger = logging.getLogger("sitges_home.media_keys")
router = APIRouter()

MediaAction = Literal[
    "play_pause",
    "play",
    "pause",
    "next",
    "previous",
    "stop",
    "mute",
    "seek_backward",
    "seek_forward",
]


class MediaActionRequest(BaseModel):
    action: MediaAction


class MediaSeekRequest(BaseModel):
    seconds: int = Field(..., ge=-600, le=600)


@router.get("/session")
def get_media_session() -> dict[str, Any]:
    return os_adapter.get_media_session()


@router.post("/action")
def trigger_media_action(payload: MediaActionRequest) -> dict[str, Any]:
    result = os_adapter.send_media_key(payload.action)
    log_line = (
        f"[media_keys] action={payload.action} | ok={result.get('ok')} | "
        f"method={result.get('method')} | inserted={result.get('inserted')} | "
        f"last_error={result.get('last_error')} | error={result.get('error')}"
    )
    logger.info(log_line)
    print(log_line, flush=True)
    return result


@router.post("/seek")
def trigger_media_seek(payload: MediaSeekRequest) -> dict[str, Any]:
    result = os_adapter.seek_relative(payload.seconds)
    log_line = (
        f"[media_keys] seek={payload.seconds}s | ok={result.get('ok')} | "
        f"method={result.get('method')} | error={result.get('error')}"
    )
    logger.info(log_line)
    print(log_line, flush=True)
    return result


def media_control(action: str) -> dict[str, Any]:
    """Ejecuta una acción multimedia del sistema (play_pause, next, previous, stop, seek_forward, seek_backward, mute)."""
    return os_adapter.send_media_key(action)


def media_seek(seconds: int) -> dict[str, Any]:
    """Adelanta o retrocede la reproducción multimedia N segundos usando Windows SMTC."""
    return os_adapter.seek_relative(seconds)


TOOLS = [media_control, media_seek]
LOCAL_HANDLERS = {"media_control": media_control, "media_seek": media_seek}

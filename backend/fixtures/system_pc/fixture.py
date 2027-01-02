"""System PC fixture: volume, keep-awake, multi-monitor config, and power actions."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import config_manager
from backend.core.os_adapter import os_adapter

router = APIRouter()


class VolumeRequest(BaseModel):
    level: int | None = Field(default=None, ge=0, le=100)
    delta: int | None = Field(default=None, ge=-100, le=100)


class MuteRequest(BaseModel):
    muted: bool


class KeepAwakeRequest(BaseModel):
    enabled: bool
    keep_display_on: bool | None = None
    only_when_plugged_in: bool | None = None


class DisplayConfigRequest(BaseModel):
    control_monitor_id: str | None = None
    tv_monitor_id: str | None = None
    overlay_monitor_id: str | None = None
    overlay_position: Literal["top_center", "bottom_center", "top_right", "bottom_right"] = "top_center"
    header_weather_bg: bool | None = None


class PowerActionRequest(BaseModel):
    action: Literal["sleep", "shutdown", "cancel_shutdown"]


@router.get("/status")
def get_system_status() -> dict[str, Any]:
    return {
        "platform": os_adapter.platform_name,
        "volume": os_adapter.get_volume(),
        "keep_awake": os_adapter.get_keep_awake_status(),
        "power": os_adapter.get_power_status(),
        "monitors": [m.to_dict() for m in os_adapter.get_monitors()],
        "display_config": config_manager.get_section("display"),
    }


@router.post("/volume")
def set_volume(payload: VolumeRequest) -> dict[str, Any]:
    current = os_adapter.get_volume()
    if payload.level is not None:
        target = payload.level
    elif payload.delta is not None:
        target = max(0, min(100, int(current["level"]) + payload.delta))
    else:
        raise HTTPException(status_code=400, detail="Indicá 'level' o 'delta'.")
    try:
        return os_adapter.set_volume(target)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/mute")
def set_mute(payload: MuteRequest) -> dict[str, Any]:
    try:
        return os_adapter.set_mute(payload.muted)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/keep-awake")
def get_keep_awake() -> dict[str, Any]:
    return os_adapter.get_keep_awake_status()


@router.post("/keep-awake")
def update_keep_awake(payload: KeepAwakeRequest) -> dict[str, Any]:
    saved = config_manager.get_section("keep_awake")
    keep_display = (
        payload.keep_display_on
        if payload.keep_display_on is not None
        else bool(saved.get("keep_display_on", False))
    )
    only_plugged = (
        payload.only_when_plugged_in
        if payload.only_when_plugged_in is not None
        else bool(saved.get("only_when_plugged_in", True))
    )

    config_manager.update_section(
        "keep_awake",
        {
            "enabled": payload.enabled,
            "keep_display_on": keep_display,
            "only_when_plugged_in": only_plugged,
        },
    )
    status = os_adapter.set_keep_awake(
        enabled=payload.enabled,
        keep_display_on=keep_display,
        only_when_plugged_in=only_plugged,
    )
    config_manager.log_event(
        "info",
        "system_pc",
        f"Keep-Awake {'activado' if payload.enabled else 'desactivado'} (efectivo={status['effective']})",
    )
    return status


@router.get("/monitors")
def get_monitors() -> dict[str, Any]:
    return {
        "monitors": [m.to_dict() for m in os_adapter.get_monitors()],
        "display_config": config_manager.get_section("display"),
    }


@router.put("/displays")
def update_displays(payload: DisplayConfigRequest) -> dict[str, Any]:
    data = payload.model_dump()
    if data.get("header_weather_bg") is None:
        data.pop("header_weather_bg", None)
    updated = config_manager.update_section("display", data)
    return {
        "display_config": updated,
        "monitors": [m.to_dict() for m in os_adapter.get_monitors()],
    }


@router.post("/power")
def trigger_power(payload: PowerActionRequest) -> dict[str, Any]:
    return os_adapter.power_action(payload.action)


def set_pc_volume(level: int) -> dict[str, Any]:
    """Ajusta el volumen maestro de la PC entre 0 y 100."""
    return os_adapter.set_volume(level)


def toggle_keep_awake(enabled: bool) -> dict[str, Any]:
    """Activa o desactiva el modo Keep-Awake para evitar que la PC se suspenda."""
    saved = config_manager.get_section("keep_awake")
    return os_adapter.set_keep_awake(
        enabled=enabled,
        keep_display_on=bool(saved.get("keep_display_on", False)),
        only_when_plugged_in=bool(saved.get("only_when_plugged_in", True)),
    )


TOOLS = [set_pc_volume, toggle_keep_awake]
LOCAL_HANDLERS = {
    "set_pc_volume": set_pc_volume,
    "toggle_keep_awake": toggle_keep_awake,
}

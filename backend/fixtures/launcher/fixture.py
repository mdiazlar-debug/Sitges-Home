"""Launcher fixture: manages editable apps/URLs and multi-monitor launching."""

from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import config_manager
from backend.core.os_adapter import MonitorInfo, os_adapter

router = APIRouter()
_lock = threading.RLock()

SEED_APPS: list[dict[str, Any]] = [
    {
        "id": "vidbox",
        "name": "Vidbox",
        "subtitle": "Películas y series",
        "mode": "app",
        "target": "https://vidbox.ac/home",
        "args": [],
        "fullscreen": True,
        "target_display": "tv",
        "icon": "clapperboard",
        "accent": "#0EA5E9",
        "order": 0,
    },
    {
        "id": "1tube",
        "name": "1Tube",
        "subtitle": "Videos sin distracciones",
        "mode": "app",
        "target": "https://www.1tube.org/",
        "args": [],
        "fullscreen": True,
        "target_display": "tv",
        "icon": "play-circle",
        "accent": "#10B981",
        "order": 1,
    },
]


class AppEntryCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    subtitle: str = Field(default="", max_length=120)
    mode: Literal["app", "default", "exec"] = "app"
    target: str = Field(..., min_length=1, max_length=1000)
    args: list[str] = Field(default_factory=list)
    fullscreen: bool = True
    target_display: Literal["tv", "control", "current"] = "tv"
    icon: str = Field(default="globe", max_length=40)
    accent: str = Field(default="#0EA5E9", max_length=20)


class AppEntryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    subtitle: str | None = Field(default=None, max_length=120)
    mode: Literal["app", "default", "exec"] | None = None
    target: str | None = Field(default=None, min_length=1, max_length=1000)
    args: list[str] | None = None
    fullscreen: bool | None = None
    target_display: Literal["tv", "control", "current"] | None = None
    icon: str | None = Field(default=None, max_length=40)
    accent: str | None = Field(default=None, max_length=20)


class ReorderRequest(BaseModel):
    ordered_ids: list[str]


def _apps_file() -> Path:
    return config_manager.data_dir / "apps.json"


def _load_apps() -> list[dict[str, Any]]:
    with _lock:
        path = _apps_file()
        if not path.exists():
            _save_apps(SEED_APPS)
            return list(SEED_APPS)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return sorted(data, key=lambda x: x.get("order", 0))
        except Exception:
            pass
        _save_apps(SEED_APPS)
        return list(SEED_APPS)


def _save_apps(apps: list[dict[str, Any]]) -> None:
    with _lock:
        for idx, item in enumerate(apps):
            item["order"] = idx
        path = _apps_file()
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(apps, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def _resolve_target_monitor(target_display: str) -> MonitorInfo | None:
    if target_display == "current":
        return None

    monitors = os_adapter.get_monitors()
    if not monitors:
        return None

    display_cfg = config_manager.get_section("display")
    wanted_id = (
        display_cfg.get("tv_monitor_id")
        if target_display == "tv"
        else display_cfg.get("control_monitor_id")
    )

    if wanted_id:
        for mon in monitors:
            if mon.id == wanted_id:
                return mon

    # Si pidió TV y hay más de 1 monitor pero no se eligió uno manualmente, preferir el secundario
    if target_display == "tv" and len(monitors) > 1:
        for mon in monitors:
            if not mon.is_primary:
                return mon

    return monitors[0]


def launch_app_entry(entry: dict[str, Any]) -> dict[str, Any]:
    mode = entry.get("mode", "app")
    target = entry["target"]
    if mode == "app":
        monitor = _resolve_target_monitor(entry.get("target_display", "tv"))
        result = os_adapter.launch_app_url(
            url=target,
            fullscreen=bool(entry.get("fullscreen", True)),
            target_monitor=monitor,
            profile_name=f"app_{entry.get('target_display', 'tv')}",
        )
    elif mode == "default":
        result = os_adapter.launch_default_url(target)
    elif mode == "exec":
        result = os_adapter.launch_executable(target, entry.get("args", []))
    else:
        raise HTTPException(status_code=400, detail=f"Modo no soportado: {mode}")

    config_manager.log_event("info", "launcher", f"Lanzada app '{entry['name']}' ({mode})")
    return {"app": entry, "result": result}


@router.get("/apps")
def list_apps() -> dict[str, Any]:
    return {"apps": _load_apps()}


@router.post("/apps", status_code=201)
def create_app(payload: AppEntryCreate) -> dict[str, Any]:
    apps = _load_apps()
    new_entry = {
        "id": uuid.uuid4().hex[:10],
        **payload.model_dump(),
        "order": len(apps),
    }
    apps.append(new_entry)
    _save_apps(apps)
    return {"app": new_entry}


@router.put("/apps/{app_id}")
def update_app(app_id: str, payload: AppEntryUpdate) -> dict[str, Any]:
    apps = _load_apps()
    for idx, item in enumerate(apps):
        if item["id"] == app_id:
            updates = payload.model_dump(exclude_none=True)
            apps[idx] = {**item, **updates}
            _save_apps(apps)
            return {"app": apps[idx]}
    raise HTTPException(status_code=404, detail="Aplicación no encontrada")


@router.delete("/apps/{app_id}")
def delete_app(app_id: str) -> dict[str, Any]:
    apps = _load_apps()
    remaining = [item for item in apps if item["id"] != app_id]
    if len(remaining) == len(apps):
        raise HTTPException(status_code=404, detail="Aplicación no encontrada")
    _save_apps(remaining)
    return {"deleted": app_id}


@router.post("/apps/reorder")
def reorder_apps(payload: ReorderRequest) -> dict[str, Any]:
    apps = _load_apps()
    by_id = {item["id"]: item for item in apps}
    reordered: list[dict[str, Any]] = []
    for app_id in payload.ordered_ids:
        if app_id in by_id:
            reordered.append(by_id.pop(app_id))
    reordered.extend(by_id.values())
    _save_apps(reordered)
    return {"apps": reordered}


@router.post("/apps/{app_id}/launch")
def launch_app(app_id: str) -> dict[str, Any]:
    apps = _load_apps()
    for item in apps:
        if item["id"] == app_id:
            return launch_app_entry(item)
    raise HTTPException(status_code=404, detail="Aplicación no encontrada")


# --- Tool & local handler contract for Phase 2 ---
def launch_app_by_name(name: str) -> dict[str, Any]:
    """Abre una aplicación o web registrada en el lanzador por su nombre."""
    needle = name.strip().lower()
    for item in _load_apps():
        if needle in item["name"].lower() or needle == item["id"].lower():
            return launch_app_entry(item)
    return {"launched": False, "error": f"No encontré ninguna app llamada '{name}'."}


TOOLS = [launch_app_by_name]
LOCAL_HANDLERS = {"launch_app": launch_app_by_name}

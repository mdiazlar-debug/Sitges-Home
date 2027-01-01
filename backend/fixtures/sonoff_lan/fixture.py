"""Sonoff LAN / DIY mode fixture (HTTP local port 8081). Optional device_key stored in keyring."""

from __future__ import annotations

import json
import logging
import threading
import uuid
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import config_manager

logger = logging.getLogger("sitges_home.sonoff_lan")
router = APIRouter()
_lock = threading.RLock()


class SonoffDeviceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    ip: str = Field(..., min_length=3, max_length=64)
    port: int = Field(default=8081, ge=1, le=65535)
    device_id: str = Field(default="", max_length=80)
    mode: Literal["diy", "lan_v3"] = "diy"
    device_key: str = Field(default="", max_length=128)
    aliases: list[str] = Field(default_factory=list)
    favorite: bool = False


class SonoffDeviceUpdate(BaseModel):
    name: str | None = None
    ip: str | None = None
    port: int | None = None
    device_id: str | None = None
    mode: Literal["diy", "lan_v3"] | None = None
    device_key: str | None = None
    aliases: list[str] | None = None
    favorite: bool | None = None


class SonoffPowerRequest(BaseModel):
    on: bool


def _devices_path() -> Path:
    return config_manager.data_dir / "sonoff_devices.json"


def _secret_name(item_id: str) -> str:
    return f"sonoff_device_key_{item_id}"


def _load_devices() -> list[dict[str, Any]]:
    with _lock:
        path = _devices_path()
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def _save_devices(items: list[dict[str, Any]]) -> None:
    with _lock:
        sanitized = [{k: v for k, v in d.items() if k != "device_key"} for d in items]
        path = _devices_path()
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(sanitized, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def _public_device(item: dict[str, Any]) -> dict[str, Any]:
    clean = {k: v for k, v in item.items() if k != "device_key"}
    clean["has_device_key"] = bool(config_manager.get_secret(_secret_name(item["id"])))
    clean["provider"] = "sonoff_lan"
    return clean


def set_sonoff_power(item_id: str, on: bool) -> dict[str, Any]:
    items = _load_devices()
    entry = next((d for d in items if d["id"] == item_id), None)
    if entry is None:
        raise HTTPException(status_code=404, detail="Dispositivo Sonoff no encontrado.")

    url = f"http://{entry['ip']}:{entry.get('port', 8081)}/zeroconf/switch"
    payload = {"deviceid": entry.get("device_id", ""), "data": {"switch": "on" if on else "off"}}
    try:
        with httpx.Client(timeout=3.5) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            body = resp.json()
        ok = body.get("error", 0) == 0
        return {"ok": ok, "id": item_id, "name": entry["name"], "on": on, "raw": body}
    except Exception as exc:
        logger.warning("Error controlando Sonoff '%s': %s", entry["name"], exc)
        return {"ok": False, "id": item_id, "name": entry["name"], "error": str(exc)}


@router.get("/devices")
def list_devices() -> dict[str, Any]:
    return {"devices": [_public_device(d) for d in _load_devices()]}


@router.post("/devices", status_code=201)
def create_device(payload: SonoffDeviceCreate) -> dict[str, Any]:
    items = _load_devices()
    item_id = uuid.uuid4().hex[:10]
    data = payload.model_dump()
    dev_key = data.pop("device_key", "").strip()
    if dev_key:
        config_manager.set_secret(_secret_name(item_id), dev_key)
    entry = {"id": item_id, **data}
    items.append(entry)
    _save_devices(items)
    return {"device": _public_device(entry)}


@router.put("/devices/{item_id}")
def update_device(item_id: str, payload: SonoffDeviceUpdate) -> dict[str, Any]:
    items = _load_devices()
    for idx, d in enumerate(items):
        if d["id"] == item_id:
            updates = payload.model_dump(exclude_none=True)
            dev_key = updates.pop("device_key", None)
            if dev_key is not None and dev_key.strip():
                config_manager.set_secret(_secret_name(item_id), dev_key.strip())
            items[idx] = {**d, **updates}
            _save_devices(items)
            return {"device": _public_device(items[idx])}
    raise HTTPException(status_code=404, detail="Dispositivo Sonoff no encontrado.")


@router.delete("/devices/{item_id}")
def delete_device(item_id: str) -> dict[str, Any]:
    items = _load_devices()
    remaining = [d for d in items if d["id"] != item_id]
    if len(remaining) == len(items):
        raise HTTPException(status_code=404, detail="Dispositivo Sonoff no encontrado.")
    config_manager.delete_secret(_secret_name(item_id))
    _save_devices(remaining)
    return {"deleted": item_id}


@router.post("/devices/{item_id}/power")
def power_device(item_id: str, payload: SonoffPowerRequest) -> dict[str, Any]:
    return set_sonoff_power(item_id, payload.on)


@router.get("/devices/{item_id}/status")
def status_device(item_id: str) -> dict[str, Any]:
    items = _load_devices()
    entry = next((d for d in items if d["id"] == item_id), None)
    if entry is None:
        raise HTTPException(status_code=404, detail="Dispositivo Sonoff no encontrado.")
    url = f"http://{entry['ip']}:{entry.get('port', 8081)}/zeroconf/info"
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.post(url, json={"deviceid": entry.get("device_id", ""), "data": {}})
            resp.raise_for_status()
            body = resp.json()
        data = body.get("data", {})
        return {"ok": True, "online": True, "on": data.get("switch") == "on", "raw": body}
    except Exception as exc:
        return {"ok": False, "online": False, "error": str(exc)}


def control_sonoff_device(name: str, on: bool) -> dict[str, Any]:
    """Enciende o apaga un relé o enchufe Sonoff en red local por su nombre."""
    needle = name.strip().lower()
    for d in _load_devices():
        candidates = [d["name"].lower()] + [a.lower() for a in d.get("aliases", [])]
        if any(needle in c or c in needle for c in candidates):
            return set_sonoff_power(d["id"], on)
    return {"ok": False, "error": f"No encontré el dispositivo Sonoff '{name}'."}


TOOLS = [control_sonoff_device]
LOCAL_HANDLERS = {"control_sonoff_device": control_sonoff_device}

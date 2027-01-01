"""Wake-on-LAN fixture: pure Python UDP magic packet sender."""

from __future__ import annotations

import json
import re
import socket
import threading
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import config_manager

router = APIRouter()
_lock = threading.RLock()


class WolDeviceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    mac: str = Field(..., min_length=12, max_length=24)
    broadcast: str = Field(default="255.255.255.255", max_length=64)
    port: int = Field(default=9, ge=1, le=65535)
    aliases: list[str] = Field(default_factory=list)
    favorite: bool = False


class WolDeviceUpdate(BaseModel):
    name: str | None = None
    mac: str | None = None
    broadcast: str | None = None
    port: int | None = None
    aliases: list[str] | None = None
    favorite: bool | None = None


def _devices_path() -> Path:
    return config_manager.data_dir / "wol_devices.json"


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
        path = _devices_path()
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def send_magic_packet(mac: str, broadcast: str = "255.255.255.255", port: int = 9) -> dict[str, Any]:
    clean_hex = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(clean_hex) != 12:
        raise ValueError(f"Dirección MAC inválida: {mac}")
    mac_bytes = bytes.fromhex(clean_hex)
    packet = b"\xff" * 6 + mac_bytes * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (broadcast or "255.255.255.255", int(port)))
    return {"ok": True, "mac": mac, "broadcast": broadcast, "port": port, "bytes_sent": len(packet)}


@router.get("/devices")
def list_devices() -> dict[str, Any]:
    return {"devices": _load_devices()}


@router.post("/devices", status_code=201)
def create_device(payload: WolDeviceCreate) -> dict[str, Any]:
    clean_hex = re.sub(r"[^0-9a-fA-F]", "", payload.mac)
    if len(clean_hex) != 12:
        raise HTTPException(status_code=400, detail="Dirección MAC inválida (ej. AA:BB:CC:DD:EE:FF).")
    items = _load_devices()
    entry = {"id": uuid.uuid4().hex[:10], **payload.model_dump()}
    items.append(entry)
    _save_devices(items)
    return {"device": entry}


@router.put("/devices/{item_id}")
def update_device(item_id: str, payload: WolDeviceUpdate) -> dict[str, Any]:
    items = _load_devices()
    for idx, d in enumerate(items):
        if d["id"] == item_id:
            items[idx] = {**d, **payload.model_dump(exclude_none=True)}
            _save_devices(items)
            return {"device": items[idx]}
    raise HTTPException(status_code=404, detail="Equipo Wake-on-LAN no encontrado.")


@router.delete("/devices/{item_id}")
def delete_device(item_id: str) -> dict[str, Any]:
    items = _load_devices()
    remaining = [d for d in items if d["id"] != item_id]
    if len(remaining) == len(items):
        raise HTTPException(status_code=404, detail="Equipo Wake-on-LAN no encontrado.")
    _save_devices(remaining)
    return {"deleted": item_id}


@router.post("/devices/{item_id}/wake")
def wake_device(item_id: str) -> dict[str, Any]:
    entry = next((d for d in _load_devices() if d["id"] == item_id), None)
    if entry is None:
        raise HTTPException(status_code=404, detail="Equipo Wake-on-LAN no encontrado.")
    try:
        res = send_magic_packet(entry["mac"], entry.get("broadcast", "255.255.255.255"), entry.get("port", 9))
        return {**res, "name": entry["name"]}
    except Exception as exc:
        return {"ok": False, "name": entry["name"], "error": str(exc)}


def wake_lan_device(name: str) -> dict[str, Any]:
    """Envía un paquete Wake-on-LAN para encender una PC o equipo por su nombre."""
    needle = name.strip().lower()
    for d in _load_devices():
        candidates = [d["name"].lower()] + [a.lower() for a in d.get("aliases", [])]
        if any(needle in c or c in needle for c in candidates):
            return wake_device(d["id"])
    return {"ok": False, "error": f"No encontré el equipo Wake-on-LAN '{name}'."}


TOOLS = [wake_lan_device]
LOCAL_HANDLERS = {"wake_lan_device": wake_lan_device}

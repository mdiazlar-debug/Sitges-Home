"""Android TV / Google TV / TCL fixture using androidtvremote2 (PIN pairing + local certs outside repo)."""

from __future__ import annotations

import logging
import json
import threading
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import config_manager
from backend.fixtures.wake_on_lan.fixture import send_magic_packet

logger = logging.getLogger("sitges_home.android_tv")
router = APIRouter()
_lock = threading.RLock()
_pairing_sessions: dict[str, Any] = {}


class AndroidTvCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    ip: str = Field(..., min_length=3, max_length=64)
    mac: str = Field(default="", max_length=24)
    aliases: list[str] = Field(default_factory=lambda: ["tele", "televisor", "tv"])


class AndroidTvUpdate(BaseModel):
    name: str | None = None
    ip: str | None = None
    mac: str | None = None
    aliases: list[str] | None = None


class PairFinishRequest(BaseModel):
    pin: str = Field(..., min_length=4, max_length=12)


TvKeyName = Literal[
    "POWER",
    "VOLUME_UP",
    "VOLUME_DOWN",
    "MUTE",
    "MEDIA_PLAY_PAUSE",
    "DPAD_UP",
    "DPAD_DOWN",
    "DPAD_LEFT",
    "DPAD_RIGHT",
    "DPAD_CENTER",
    "BACK",
    "HOME",
]


class TvKeyRequest(BaseModel):
    key: TvKeyName


class TvLaunchAppRequest(BaseModel):
    app_link: str = Field(..., min_length=1, max_length=200)


def _tvs_path() -> Path:
    return config_manager.data_dir / "android_tvs.json"


def _certs_dir() -> Path:
    cdir = config_manager.data_dir / "certs"
    cdir.mkdir(parents=True, exist_ok=True)
    return cdir


def _cert_paths(tv_id: str) -> tuple[Path, Path]:
    cdir = _certs_dir()
    return (cdir / f"atv_{tv_id}_cert.pem", cdir / f"atv_{tv_id}_key.pem")


def _load_tvs() -> list[dict[str, Any]]:
    with _lock:
        path = _tvs_path()
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def _save_tvs(items: list[dict[str, Any]]) -> None:
    with _lock:
        path = _tvs_path()
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def _public_tv(tv: dict[str, Any]) -> dict[str, Any]:
    cert, key = _cert_paths(tv["id"])
    return {
        **tv,
        "has_certs": cert.exists() and key.exists(),
    }


def _make_remote(tv: dict[str, Any]):
    from androidtvremote2 import AndroidTVRemote

    cert, key = _cert_paths(tv["id"])
    return AndroidTVRemote(
        client_name="Sitges Home",
        certfile=str(cert),
        keyfile=str(key),
        host=tv["ip"],
    )


@router.get("/tvs")
def list_tvs() -> dict[str, Any]:
    return {"tvs": [_public_tv(t) for t in _load_tvs()]}


@router.post("/tvs", status_code=201)
def create_tv(payload: AndroidTvCreate) -> dict[str, Any]:
    items = _load_tvs()
    entry = {"id": uuid.uuid4().hex[:10], "paired": False, **payload.model_dump()}
    items.append(entry)
    _save_tvs(items)
    return {"tv": _public_tv(entry)}


@router.put("/tvs/{tv_id}")
def update_tv(tv_id: str, payload: AndroidTvUpdate) -> dict[str, Any]:
    items = _load_tvs()
    for idx, t in enumerate(items):
        if t["id"] == tv_id:
            items[idx] = {**t, **payload.model_dump(exclude_none=True)}
            _save_tvs(items)
            return {"tv": _public_tv(items[idx])}
    raise HTTPException(status_code=404, detail="TV no encontrada.")


@router.delete("/tvs/{tv_id}")
def delete_tv(tv_id: str) -> dict[str, Any]:
    items = _load_tvs()
    remaining = [t for t in items if t["id"] != tv_id]
    if len(remaining) == len(items):
        raise HTTPException(status_code=404, detail="TV no encontrada.")
    cert, key = _cert_paths(tv_id)
    cert.unlink(missing_ok=True)
    key.unlink(missing_ok=True)
    _pairing_sessions.pop(tv_id, None)
    _save_tvs(remaining)
    return {"deleted": tv_id}


@router.post("/tvs/{tv_id}/pair/start")
async def pair_start(tv_id: str) -> dict[str, Any]:
    tv = next((t for t in _load_tvs() if t["id"] == tv_id), None)
    if tv is None:
        raise HTTPException(status_code=404, detail="TV no encontrada.")
    try:
        remote = _make_remote(tv)
        await remote.async_generate_cert_if_missing()
        await remote.async_start_pairing()
        _pairing_sessions[tv_id] = remote
        return {"ok": True, "message": "Mirá el código PIN en la pantalla de la TV e ingresalo."}
    except Exception as exc:
        logger.warning("Error iniciando emparejamiento con TV '%s': %s", tv["name"], exc)
        return {"ok": False, "error": str(exc)}


@router.post("/tvs/{tv_id}/pair/finish")
async def pair_finish(tv_id: str, payload: PairFinishRequest) -> dict[str, Any]:
    remote = _pairing_sessions.get(tv_id)
    if remote is None:
        raise HTTPException(status_code=400, detail="Iniciá primero el emparejamiento para obtener el PIN.")
    try:
        await remote.async_finish_pairing(payload.pin.strip())
        _pairing_sessions.pop(tv_id, None)
        items = _load_tvs()
        for t in items:
            if t["id"] == tv_id:
                t["paired"] = True
        _save_tvs(items)
        return {"ok": True, "paired": True, "message": "TV emparejada correctamente."}
    except Exception as exc:
        logger.warning("Error finalizando emparejamiento PIN: %s", exc)
        return {"ok": False, "error": str(exc)}


async def send_tv_key_async(tv_id: str, key: str) -> dict[str, Any]:
    tv = next((t for t in _load_tvs() if t["id"] == tv_id), None)
    if tv is None:
        raise HTTPException(status_code=404, detail="TV no encontrada.")
    try:
        remote = _make_remote(tv)
        await remote.async_connect()
        try:
            remote.send_key_command(key)
        finally:
            remote.disconnect()
        return {"ok": True, "tv": tv["name"], "key": key}
    except Exception as exc:
        if key == "POWER" and tv.get("mac"):
            try:
                wol = send_magic_packet(tv["mac"])
                return {"ok": True, "tv": tv["name"], "key": key, "fallback": "wake_on_lan", "wol": wol}
            except Exception:
                pass
        return {"ok": False, "tv": tv["name"], "key": key, "error": str(exc)}


@router.post("/tvs/{tv_id}/key")
async def tv_key(tv_id: str, payload: TvKeyRequest) -> dict[str, Any]:
    return await send_tv_key_async(tv_id, payload.key)


@router.post("/tvs/{tv_id}/launch")
async def tv_launch(tv_id: str, payload: TvLaunchAppRequest) -> dict[str, Any]:
    tv = next((t for t in _load_tvs() if t["id"] == tv_id), None)
    if tv is None:
        raise HTTPException(status_code=404, detail="TV no encontrada.")
    try:
        remote = _make_remote(tv)
        await remote.async_connect()
        try:
            remote.send_launch_app_command(payload.app_link.strip())
        finally:
            remote.disconnect()
        return {"ok": True, "tv": tv["name"], "app_link": payload.app_link}
    except Exception as exc:
        return {"ok": False, "tv": tv["name"], "error": str(exc)}


def control_android_tv(action: str, tv_name: str = "") -> dict[str, Any]:
    """Envía una tecla a la Smart TV Android TV / TCL (POWER, VOLUME_UP, VOLUME_DOWN, MUTE, MEDIA_PLAY_PAUSE, HOME, BACK)."""
    import asyncio

    tvs = _load_tvs()
    if not tvs:
        return {"ok": False, "error": "No hay ninguna Smart TV configurada."}
    target = tvs[0]
    if tv_name.strip():
        needle = tv_name.strip().lower()
        for t in tvs:
            if needle in t["name"].lower() or any(needle in a.lower() for a in t.get("aliases", [])):
                target = t
                break
    return asyncio.run(send_tv_key_async(target["id"], action.upper()))


TOOLS = [control_android_tv]
LOCAL_HANDLERS = {"control_android_tv": control_android_tv}

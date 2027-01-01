"""Optional Home Assistant REST bridge. Disabled by default. Token stored exclusively in keyring."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import config_manager

logger = logging.getLogger("sitges_home.home_assistant")
router = APIRouter()
_lock = threading.RLock()

SUPPORTED_DOMAINS = ("light", "switch", "scene", "media_player", "fan", "script")
HA_TOKEN_SECRET = "home_assistant_long_lived_token"


class HaConfigUpdate(BaseModel):
    url: str = Field(..., max_length=300)
    token: str | None = Field(default=None, max_length=1000)


class HaEntityActionRequest(BaseModel):
    action: Literal["turn_on", "turn_off", "toggle"] = "toggle"
    brightness_pct: int | None = Field(default=None, ge=0, le=100)


def _ha_file() -> Path:
    return config_manager.data_dir / "ha_config.json"


def _load_ha_data() -> dict[str, Any]:
    with _lock:
        path = _ha_file()
        if not path.exists():
            return {"url": "", "entities": []}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {"url": str(data.get("url", "")), "entities": list(data.get("entities", []))}
        except Exception:
            pass
        return {"url": "", "entities": []}


def _save_ha_data(data: dict[str, Any]) -> None:
    with _lock:
        sanitized = {"url": str(data.get("url", "")).rstrip("/"), "entities": list(data.get("entities", []))}
        path = _ha_file()
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(sanitized, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def _headers() -> dict[str, str]:
    token = config_manager.get_secret(HA_TOKEN_SECRET) or ""
    if not token:
        raise RuntimeError("No hay Long-Lived Access Token configurado para Home Assistant.")
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@router.get("/config")
def get_ha_config() -> dict[str, Any]:
    data = _load_ha_data()
    return {
        "url": data["url"],
        "has_token": bool(config_manager.get_secret(HA_TOKEN_SECRET)),
        "entities_count": len(data["entities"]),
    }


@router.put("/config")
def save_ha_config(payload: HaConfigUpdate) -> dict[str, Any]:
    data = _load_ha_data()
    data["url"] = payload.url.strip().rstrip("/")
    if payload.token is not None:
        if payload.token.strip():
            config_manager.set_secret(HA_TOKEN_SECRET, payload.token.strip())
        else:
            config_manager.delete_secret(HA_TOKEN_SECRET)
    _save_ha_data(data)
    return get_ha_config()


@router.post("/test")
def test_ha_connection() -> dict[str, Any]:
    data = _load_ha_data()
    if not data["url"]:
        return {"ok": False, "error": "Configurá primero la URL de Home Assistant."}
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(f"{data['url']}/api/", headers=_headers())
            resp.raise_for_status()
            body = resp.json()
        return {"ok": True, "message": body.get("message", "Home Assistant conectado.")}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@router.post("/sync")
def sync_ha_entities() -> dict[str, Any]:
    data = _load_ha_data()
    if not data["url"]:
        raise HTTPException(status_code=400, detail="Configurá la URL de Home Assistant primero.")
    try:
        with httpx.Client(timeout=8.0) as client:
            resp = client.get(f"{data['url']}/api/states", headers=_headers())
            resp.raise_for_status()
            states = resp.json()

        entities: list[dict[str, Any]] = []
        for item in states:
            eid = str(item.get("entity_id", ""))
            domain = eid.split(".", 1)[0] if "." in eid else ""
            if domain not in SUPPORTED_DOMAINS:
                continue
            attrs = item.get("attributes") or {}
            entities.append(
                {
                    "entity_id": eid,
                    "domain": domain,
                    "name": str(attrs.get("friendly_name") or eid),
                    "state": str(item.get("state", "unknown")),
                    "aliases": [],
                }
            )
        data["entities"] = entities
        _save_ha_data(data)
        return {"ok": True, "imported": len(entities), "entities": entities}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "entities": []}


@router.get("/entities")
def list_ha_entities() -> dict[str, Any]:
    return {"entities": _load_ha_data()["entities"]}


def call_ha_entity_action(entity_id: str, action: str = "toggle", brightness_pct: int | None = None) -> dict[str, Any]:
    data = _load_ha_data()
    if not data["url"]:
        return {"ok": False, "error": "Home Assistant no está configurado."}
    domain = entity_id.split(".", 1)[0] if "." in entity_id else "homeassistant"
    service = "turn_on" if domain in ("scene", "script") else action
    body: dict[str, Any] = {"entity_id": entity_id}
    if brightness_pct is not None and domain == "light" and service == "turn_on":
        body["brightness_pct"] = brightness_pct
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(
                f"{data['url']}/api/services/{domain}/{service}",
                headers=_headers(),
                json=body,
            )
            resp.raise_for_status()
        return {"ok": True, "entity_id": entity_id, "service": f"{domain}.{service}"}
    except Exception as exc:
        return {"ok": False, "entity_id": entity_id, "error": str(exc)}


@router.post("/entities/{entity_id:path}/action")
def action_ha_entity(entity_id: str, payload: HaEntityActionRequest) -> dict[str, Any]:
    return call_ha_entity_action(entity_id, payload.action, payload.brightness_pct)


def control_ha_entity(name: str, action: str = "turn_on") -> dict[str, Any]:
    """Controla una entidad importada de Home Assistant por su nombre (turn_on, turn_off, toggle)."""
    needle = name.strip().lower()
    for ent in _load_ha_data()["entities"]:
        candidates = [ent["name"].lower(), ent["entity_id"].lower()] + [a.lower() for a in ent.get("aliases", [])]
        if any(needle in c or c in needle for c in candidates):
            return call_ha_entity_action(ent["entity_id"], action)
    return {"ok": False, "error": f"No encontré la entidad de Home Assistant '{name}'."}


TOOLS = [control_ha_entity]
LOCAL_HANDLERS = {"control_ha_entity": control_ha_entity}

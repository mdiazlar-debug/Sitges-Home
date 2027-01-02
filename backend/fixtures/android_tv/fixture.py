"""Android TV / Google TV / TCL fixture using androidtvremote2 (PIN pairing + local certs outside repo)."""

from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import config_manager
from backend.fixtures.wake_on_lan.fixture import send_magic_packet

logger = logging.getLogger("sitges_home.android_tv")
router = APIRouter()
_lock = threading.RLock()
_pairing_sessions: dict[str, Any] = {}

# Teclas básicas siempre disponibles
BASIC_TV_KEYS = (
    "POWER",
    "DPAD_UP",
    "DPAD_DOWN",
    "DPAD_LEFT",
    "DPAD_RIGHT",
    "DPAD_CENTER",
    "BACK",
    "HOME",
    "VOLUME_UP",
    "VOLUME_DOWN",
)

# Catálogo configurable de botones extra (androidtvremote2)
TV_EXTRA_BUTTON_CATALOG: list[dict[str, str]] = [
    # Audio / sistema
    {"key": "VOLUME_MUTE", "label": "Silenciar audio", "group": "Audio y sistema"},
    {"key": "TV_INPUT", "label": "Entradas (Input)", "group": "Audio y sistema"},
    {"key": "TV_INPUT_HDMI_1", "label": "HDMI 1", "group": "Entradas directas"},
    {"key": "TV_INPUT_HDMI_2", "label": "HDMI 2", "group": "Entradas directas"},
    {"key": "TV_INPUT_HDMI_3", "label": "HDMI 3", "group": "Entradas directas"},
    {"key": "TV_INPUT_HDMI_4", "label": "HDMI 4", "group": "Entradas directas"},
    {"key": "TV_INPUT_COMPOSITE_1", "label": "AV / Compuesto 1", "group": "Entradas directas"},
    {"key": "MENU", "label": "Menú", "group": "Audio y sistema"},
    {"key": "SETTINGS", "label": "Ajustes", "group": "Audio y sistema"},
    {"key": "INFO", "label": "Info", "group": "Audio y sistema"},
    {"key": "TV", "label": "TV en vivo", "group": "Audio y sistema"},
    {"key": "GUIDE", "label": "Guía (EPG)", "group": "Audio y sistema"},
    {"key": "CAPTIONS", "label": "Subtítulos", "group": "Audio y sistema"},
    {"key": "SEARCH", "label": "Búsqueda", "group": "Audio y sistema"},
    {"key": "VOICE_ASSIST", "label": "Asistente de voz", "group": "Audio y sistema"},
    # Canales
    {"key": "CHANNEL_UP", "label": "Canal +", "group": "Canales"},
    {"key": "CHANNEL_DOWN", "label": "Canal −", "group": "Canales"},
    # Multimedia
    {"key": "MEDIA_PLAY_PAUSE", "label": "Play / Pausa", "group": "Multimedia"},
    {"key": "MEDIA_REWIND", "label": "Retroceder", "group": "Multimedia"},
    {"key": "MEDIA_FAST_FORWARD", "label": "Adelantar", "group": "Multimedia"},
    {"key": "MEDIA_STOP", "label": "Detener", "group": "Multimedia"},
    {"key": "MEDIA_PREVIOUS", "label": "Anterior", "group": "Multimedia"},
    {"key": "MEDIA_NEXT", "label": "Siguiente", "group": "Multimedia"},
]

TV_NUMPAD_KEYS = ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9")
TV_COLOR_KEYS = ("PROG_RED", "PROG_GREEN", "PROG_YELLOW", "PROG_BLUE")

ALLOWED_TV_KEYS: set[str] = (
    set(BASIC_TV_KEYS)
    | {b["key"] for b in TV_EXTRA_BUTTON_CATALOG}
    | set(TV_NUMPAD_KEYS)
    | set(TV_COLOR_KEYS)
)

TV_BUTTON_LABELS: dict[str, str] = {
    **{b["key"]: b["label"] for b in TV_EXTRA_BUTTON_CATALOG},
    "PROG_RED": "Rojo",
    "PROG_GREEN": "Verde",
    "PROG_YELLOW": "Amarillo",
    "PROG_BLUE": "Azul",
}

DEFAULT_APP_SHORTCUTS: list[dict[str, Any]] = [
    {"id": "netflix", "name": "Netflix", "url": "https://www.netflix.com/title", "enabled": True},
    {"id": "prime_video", "name": "Prime Video", "url": "https://app.primevideo.com", "enabled": True},
    {"id": "youtube", "name": "YouTube", "url": "https://www.youtube.com", "enabled": True},
    {"id": "disney_plus", "name": "Disney+", "url": "https://www.disneyplus.com", "enabled": True},
]

TV_PRESETS: dict[str, dict[str, Any]] = {
    "google_tv_minimal": {
        "id": "google_tv_minimal",
        "name": "Google TV minimal",
        "description": "Controles básicos + Silenciar audio + Entradas (Input).",
        "enabled_buttons": ["VOLUME_MUTE", "TV_INPUT"],
        "show_numpad_drawer": False,
        "enable_default_apps": False,
    },
    "tcl_google_tv": {
        "id": "tcl_google_tv",
        "name": "TCL Google TV",
        "description": "Replica el control físico TCL: Input, Menú, Ajustes, TV, Info, Canales, Búsqueda, 123 + Colores y apps.",
        "enabled_buttons": [
            "VOLUME_MUTE",
            "TV_INPUT",
            "MENU",
            "SETTINGS",
            "TV",
            "INFO",
            "CHANNEL_UP",
            "CHANNEL_DOWN",
            "SEARCH",
        ],
        "show_numpad_drawer": True,
        "enable_default_apps": True,
    },
    "multimedia": {
        "id": "multimedia",
        "name": "Multimedia",
        "description": "Controles básicos + Silenciar, Subtítulos y transporte multimedia completo.",
        "enabled_buttons": [
            "VOLUME_MUTE",
            "CAPTIONS",
            "MEDIA_PLAY_PAUSE",
            "MEDIA_REWIND",
            "MEDIA_FAST_FORWARD",
            "MEDIA_PREVIOUS",
            "MEDIA_NEXT",
        ],
        "show_numpad_drawer": False,
        "enable_default_apps": True,
    },
    "completo": {
        "id": "completo",
        "name": "Completo",
        "description": "Todos los botones estándar + panel 123 + Colores y atajos de apps.",
        "enabled_buttons": [b["key"] for b in TV_EXTRA_BUTTON_CATALOG],
        "show_numpad_drawer": True,
        "enable_default_apps": True,
    },
}

_VALID_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]{1,24}$")
_BLOCKED_SCHEMES = {"javascript", "data", "file", "vbscript", "blob", "about"}


def validate_tv_key(key: str) -> str:
    clean = str(key or "").strip().upper()
    if clean not in ALLOWED_TV_KEYS:
        raise HTTPException(
            status_code=400,
            detail=f"Tecla de TV no permitida: '{key}'. Usá solo códigos válidos de androidtvremote2 (ej. VOLUME_MUTE).",
        )
    return clean


def validate_app_deep_link(raw_url: str) -> str:
    url = str(raw_url or "").strip()
    if not url or len(url) > 300 or any(ch in url for ch in ("\r", "\n", "\t", " ")):
        raise HTTPException(status_code=400, detail="URL / deep link inválido.")
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if not scheme or scheme in _BLOCKED_SCHEMES or not _VALID_SCHEME_RE.match(scheme):
        raise HTTPException(
            status_code=400,
            detail=f"Esquema de deep link no permitido: '{scheme or 'vacío'}'. Usá http://, https:// o un esquema de app válido.",
        )
    if scheme in ("http", "https"):
        if not parsed.netloc:
            raise HTTPException(status_code=400, detail="La URL http/https debe incluir un dominio válido.")
    else:
        if not (parsed.netloc or parsed.path):
            raise HTTPException(status_code=400, detail="El deep link de app debe incluir destino.")
    return url


def _default_remote_config() -> dict[str, Any]:
    preset = TV_PRESETS["google_tv_minimal"]
    return {
        "preset_id": preset["id"],
        "enabled_buttons": list(preset["enabled_buttons"]),
        "same_buttons_on_remote": True,
        "remote_enabled_buttons": list(preset["enabled_buttons"]),
        "app_shortcuts": [{**a, "enabled": False} for a in DEFAULT_APP_SHORTCUTS],
        "show_numpad_drawer": False,
    }


def _normalize_remote_config(raw: Any) -> dict[str, Any]:
    base = _default_remote_config()
    if not isinstance(raw, dict):
        return base

    preset_id = str(raw.get("preset_id") or base["preset_id"])
    enabled_buttons = [
        k for k in (raw.get("enabled_buttons") or []) if isinstance(k, str) and k in ALLOWED_TV_KEYS
    ]
    same_on_remote = bool(raw.get("same_buttons_on_remote", True))
    remote_enabled = [
        k for k in (raw.get("remote_enabled_buttons") or []) if isinstance(k, str) and k in ALLOWED_TV_KEYS
    ]
    if same_on_remote:
        remote_enabled = list(enabled_buttons)

    shortcuts: list[dict[str, Any]] = []
    if isinstance(raw.get("app_shortcuts"), list):
        for s in raw["app_shortcuts"]:
            if not isinstance(s, dict):
                continue
            name = str(s.get("name") or "").strip()[:48]
            url = str(s.get("url") or "").strip()[:300]
            if not name or not url:
                continue
            shortcuts.append(
                {
                    "id": str(s.get("id") or uuid.uuid4().hex[:8]),
                    "name": name,
                    "url": url,
                    "enabled": bool(s.get("enabled", True)),
                }
            )
    else:
        shortcuts = base["app_shortcuts"]

    return {
        "preset_id": preset_id,
        "enabled_buttons": enabled_buttons,
        "same_buttons_on_remote": same_on_remote,
        "remote_enabled_buttons": remote_enabled,
        "app_shortcuts": shortcuts,
        "show_numpad_drawer": bool(raw.get("show_numpad_drawer", False)),
    }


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


class TvAppShortcutPayload(BaseModel):
    id: str | None = None
    name: str = Field(..., min_length=1, max_length=48)
    url: str = Field(..., min_length=1, max_length=300)
    enabled: bool = True


class TvRemoteConfigUpdate(BaseModel):
    preset_id: str | None = None
    enabled_buttons: list[str] | None = None
    same_buttons_on_remote: bool | None = None
    remote_enabled_buttons: list[str] | None = None
    app_shortcuts: list[TvAppShortcutPayload] | None = None
    show_numpad_drawer: bool | None = None


class PairFinishRequest(BaseModel):
    pin: str = Field(..., min_length=4, max_length=12)


class TvKeyRequest(BaseModel):
    key: str = Field(..., min_length=1, max_length=40)


class TvLaunchAppRequest(BaseModel):
    app_link: str = Field(..., min_length=1, max_length=300)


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
    rcfg = _normalize_remote_config(tv.get("remote_config"))
    return {
        **tv,
        "remote_config": rcfg,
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


@router.get("/catalog")
def get_tv_catalog() -> dict[str, Any]:
    return {
        "buttons": TV_EXTRA_BUTTON_CATALOG,
        "numpad_keys": list(TV_NUMPAD_KEYS),
        "color_keys": list(TV_COLOR_KEYS),
        "presets": list(TV_PRESETS.values()),
        "default_app_shortcuts": DEFAULT_APP_SHORTCUTS,
    }


@router.get("/tvs")
def list_tvs() -> dict[str, Any]:
    return {"tvs": [_public_tv(t) for t in _load_tvs()]}


@router.post("/tvs", status_code=201)
def create_tv(payload: AndroidTvCreate) -> dict[str, Any]:
    items = _load_tvs()
    entry = {
        "id": uuid.uuid4().hex[:10],
        "paired": False,
        "remote_config": _default_remote_config(),
        **payload.model_dump(),
    }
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


@router.put("/tvs/{tv_id}/remote-config")
def update_tv_remote_config(tv_id: str, payload: TvRemoteConfigUpdate) -> dict[str, Any]:
    items = _load_tvs()
    for idx, t in enumerate(items):
        if t["id"] == tv_id:
            cur = _normalize_remote_config(t.get("remote_config"))
            updates = payload.model_dump(exclude_none=True)

            if "enabled_buttons" in updates:
                cur["enabled_buttons"] = [validate_tv_key(k) for k in updates["enabled_buttons"]]
            if "same_buttons_on_remote" in updates:
                cur["same_buttons_on_remote"] = bool(updates["same_buttons_on_remote"])
            if "remote_enabled_buttons" in updates:
                cur["remote_enabled_buttons"] = [validate_tv_key(k) for k in updates["remote_enabled_buttons"]]
            if cur["same_buttons_on_remote"]:
                cur["remote_enabled_buttons"] = list(cur["enabled_buttons"])
            if "preset_id" in updates:
                cur["preset_id"] = str(updates["preset_id"])
            if "show_numpad_drawer" in updates:
                cur["show_numpad_drawer"] = bool(updates["show_numpad_drawer"])
            if "app_shortcuts" in updates:
                validated_shortcuts = []
                for s in updates["app_shortcuts"]:
                    validated_shortcuts.append(
                        {
                            "id": str(s.get("id") or uuid.uuid4().hex[:8]),
                            "name": str(s["name"]).strip()[:48],
                            "url": validate_app_deep_link(s["url"]),
                            "enabled": bool(s.get("enabled", True)),
                        }
                    )
                cur["app_shortcuts"] = validated_shortcuts

            items[idx] = {**t, "remote_config": cur}
            _save_tvs(items)
            return {"ok": True, "tv": _public_tv(items[idx])}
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
    clean_key = validate_tv_key(key)
    tv = next((t for t in _load_tvs() if t["id"] == tv_id), None)
    if tv is None:
        raise HTTPException(status_code=404, detail="TV no encontrada.")
    host = str(tv.get("ip") or "")
    try:
        remote = _make_remote(tv)
        await remote.async_connect()
        try:
            remote.send_key_command(clean_key)
        finally:
            remote.disconnect()
        logger.info("[tv] key=%s host=%s ok=True", clean_key, host)
        return {"ok": True, "tv": tv["name"], "key": clean_key}
    except Exception as exc:
        if clean_key == "POWER" and tv.get("mac"):
            try:
                wol = send_magic_packet(tv["mac"])
                logger.info("[tv] key=%s host=%s ok=True fallback=wake_on_lan", clean_key, host)
                return {"ok": True, "tv": tv["name"], "key": clean_key, "fallback": "wake_on_lan", "wol": wol}
            except Exception:
                pass
        logger.warning("[tv] key=%s host=%s ok=False error=%s", clean_key, host, type(exc).__name__)
        return {"ok": False, "tv": tv["name"], "key": clean_key, "error": str(exc)}


async def launch_tv_app_async(tv_id: str, app_link: str) -> dict[str, Any]:
    clean_url = validate_app_deep_link(app_link)
    tv = next((t for t in _load_tvs() if t["id"] == tv_id), None)
    if tv is None:
        raise HTTPException(status_code=404, detail="TV no encontrada.")
    try:
        remote = _make_remote(tv)
        await remote.async_connect()
        try:
            remote.send_launch_app_command(clean_url)
        finally:
            remote.disconnect()
        return {"ok": True, "tv": tv["name"], "app_link": clean_url}
    except Exception as exc:
        return {"ok": False, "tv": tv["name"], "app_link": clean_url, "error": str(exc)}


@router.post("/tvs/{tv_id}/key")
async def tv_key(tv_id: str, payload: TvKeyRequest) -> dict[str, Any]:
    return await send_tv_key_async(tv_id, payload.key)


@router.post("/tvs/{tv_id}/launch")
async def tv_launch(tv_id: str, payload: TvLaunchAppRequest) -> dict[str, Any]:
    return await launch_tv_app_async(tv_id, payload.app_link)


def control_android_tv(action: str, tv_name: str = "") -> dict[str, Any]:
    """Envía una tecla a la Smart TV Android TV / TCL (POWER, VOLUME_UP, VOLUME_DOWN, VOLUME_MUTE, MEDIA_PLAY_PAUSE, HOME, BACK, etc.)."""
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
    act = action.strip().upper()
    if act == "MUTE":
        act = "VOLUME_MUTE"
    return asyncio.run(send_tv_key_async(target["id"], act))


TOOLS = [control_android_tv]
LOCAL_HANDLERS = {"control_android_tv": control_android_tv}

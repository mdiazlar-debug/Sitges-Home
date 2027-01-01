"""Launcher fixture: manages editable apps/URLs and multi-monitor launching."""

from __future__ import annotations

import base64
import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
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
        "aliases": ["vid box", "bitbox", "beatbox"],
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
        "aliases": ["one tube", "un tubo"],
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
    custom_icon: str | None = Field(default=None, max_length=120)
    accent: str = Field(default="#0EA5E9", max_length=20)
    aliases: list[str] = Field(default_factory=list)


class AppEntryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    subtitle: str | None = Field(default=None, max_length=120)
    mode: Literal["app", "default", "exec"] | None = None
    target: str | None = Field(default=None, min_length=1, max_length=1000)
    args: list[str] | None = None
    fullscreen: bool | None = None
    target_display: Literal["tv", "control", "current"] | None = None
    icon: str | None = Field(default=None, max_length=40)
    custom_icon: str | None = Field(default=None, max_length=120)
    accent: str | None = Field(default=None, max_length=20)
    aliases: list[str] | None = None


class FetchIconRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2000)


class ReorderRequest(BaseModel):
    ordered_ids: list[str]


MAX_FETCH_ICON_BYTES = 512 * 1024
MAX_UPLOAD_ICON_BYTES = 1024 * 1024


def _icons_dir() -> Path:
    d = config_manager.data_dir / "icons"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _detect_image_extension(data: bytes) -> str | None:
    """Valida bytes mágicos reales de PNG, ICO, JPG o WEBP. Rechaza HTML, SVG y binarios desconocidos."""
    if not data or len(data) < 12:
        return None
    head_low = data[:64].lstrip().lower()
    if head_low.startswith((b"<!doctype", b"<html", b"<svg", b"<?xml")):
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:4] == b"\x00\x00\x01\x00":
        return ".ico"
    return None


def _extract_icon_candidates(html_text: str, base_url: str) -> list[str]:
    candidates: list[str] = []
    for tag_m in re.finditer(r"<link\b[^>]*>", html_text, flags=re.IGNORECASE):
        tag = tag_m.group(0)
        rel_m = re.search(r"""rel\s*=\s*["']([^"']+)["']""", tag, flags=re.IGNORECASE)
        href_m = re.search(r"""href\s*=\s*["']([^"']+)["']""", tag, flags=re.IGNORECASE)
        if not rel_m or not href_m:
            continue
        rel = rel_m.group(1).lower()
        if any(k in rel for k in ("apple-touch-icon", "shortcut icon", "icon")):
            href = href_m.group(1).strip()
            if href and not href.lower().startswith("data:"):
                full = urljoin(base_url, href)
                if full not in candidates:
                    candidates.append(full)
    parsed = urlparse(base_url)
    fallback_ico = f"{parsed.scheme}://{parsed.netloc}/favicon.ico"
    if fallback_ico not in candidates:
        candidates.append(fallback_ico)
    return candidates


def _save_icon_bytes(data: bytes, prefix: str, max_bytes: int) -> dict[str, Any]:
    if len(data) > max_bytes:
        limit_kb = max_bytes // 1024
        raise HTTPException(status_code=400, detail=f"La imagen supera el límite permitido ({limit_kb} KB).")
    ext = _detect_image_extension(data)
    if ext is None:
        raise HTTPException(
            status_code=400,
            detail="Formato de imagen no válido. Solo se permiten PNG, ICO, JPG o WEBP.",
        )
    filename = f"{prefix}_{uuid.uuid4().hex[:12]}{ext}"
    out_path = _icons_dir() / filename
    out_path.write_bytes(data)
    return {
        "ok": True,
        "filename": filename,
        "url": f"/api/fixtures/launcher/icons/{filename}",
    }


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
                for item in data:
                    if "aliases" not in item:
                        if item.get("id") == "vidbox":
                            item["aliases"] = ["vid box", "bitbox", "beatbox"]
                        elif item.get("id") == "1tube":
                            item["aliases"] = ["one tube", "un tubo"]
                        else:
                            item["aliases"] = []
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
            updates = payload.model_dump(exclude_unset=True)
            apps[idx] = {**item, **updates}
            _save_apps(apps)
            return {"app": apps[idx]}
    raise HTTPException(status_code=404, detail="Aplicación no encontrada")


@router.post("/fetch-icon")
def fetch_site_icon(payload: FetchIconRequest) -> dict[str, Any]:
    raw_url = (payload.url or "").strip()
    parsed = urlparse(raw_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Ingresá una URL http:// o https:// válida.")

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SitgesHome/1.0"}
    candidates: list[str] = []
    try:
        with httpx.Client(timeout=5.0, follow_redirects=True, headers=headers) as client:
            try:
                page_resp = client.get(raw_url)
                if page_resp.status_code < 400:
                    ctype = (page_resp.headers.get("content-type") or "").lower()
                    if "html" in ctype or b"<link" in page_resp.content[:8192].lower():
                        html_text = page_resp.text[:200_000]
                        candidates = _extract_icon_candidates(html_text, str(page_resp.url))
            except Exception:
                pass

            fallback_ico = f"{parsed.scheme}://{parsed.netloc}/favicon.ico"
            if fallback_ico not in candidates:
                candidates.append(fallback_ico)

            for cand_url in candidates[:8]:
                try:
                    icon_resp = client.get(cand_url)
                    if icon_resp.status_code >= 400:
                        continue
                    data = icon_resp.content
                    if not data or len(data) > MAX_FETCH_ICON_BYTES:
                        continue
                    if _detect_image_extension(data) is not None:
                        return _save_icon_bytes(data, prefix="site", max_bytes=MAX_FETCH_ICON_BYTES)
                except Exception:
                    continue
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"No se pudo conectar al sitio: {exc}") from exc

    raise HTTPException(
        status_code=400,
        detail="No se encontró un ícono de imagen válido (PNG/ICO/JPG/WEBP) en ese sitio.",
    )


@router.post("/upload-icon")
async def upload_custom_icon(request: Request) -> dict[str, Any]:
    ctype = (request.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        body = await request.json()
        b64 = str(body.get("data_base64") or "").strip()
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        try:
            data = base64.b64decode(b64)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Datos base64 inválidos.") from exc
    else:
        data = await request.body()

    if not data:
        raise HTTPException(status_code=400, detail="No se recibieron datos de imagen.")
    return _save_icon_bytes(data, prefix="custom", max_bytes=MAX_UPLOAD_ICON_BYTES)


@router.get("/icons/{filename}")
def serve_custom_icon(filename: str) -> FileResponse:
    if (
        not filename
        or ".." in filename
        or "/" in filename
        or "\\" in filename
        or not re.fullmatch(r"[A-Za-z0-9_.-]+", filename)
    ):
        raise HTTPException(status_code=400, detail="Nombre de archivo inválido.")
    icons_root = _icons_dir().resolve()
    target_path = (icons_root / filename).resolve()
    if target_path.parent != icons_root or not target_path.is_file():
        raise HTTPException(status_code=404, detail="Ícono no encontrado.")
    return FileResponse(target_path)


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

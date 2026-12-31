"""Sitges Home FastAPI sidecar entrypoint."""

from __future__ import annotations

import asyncio
import os
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from backend.core.branding import BRANDING, get_branding_dict
from backend.core.config import config_manager
from backend.core.fixture_loader import fixture_loader
from backend.core.os_adapter import os_adapter

START_TIME = time.monotonic()


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, event: str, payload: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        message = {"event": event, "payload": payload}
        for ws in list(self._connections):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)


ws_manager = ConnectionManager()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Restaurar Keep-Awake guardado al iniciar
    ka = config_manager.get_section("keep_awake")
    if ka.get("enabled"):
        os_adapter.set_keep_awake(
            enabled=True,
            keep_display_on=bool(ka.get("keep_display_on", False)),
            only_when_plugged_in=bool(ka.get("only_when_plugged_in", True)),
        )
    config_manager.log_event("info", "main", f"{BRANDING.app_name} backend iniciado")
    try:
        yield
    finally:
        # Garantizar que al cerrar la app se restaure el estado normal de suspensión del SO
        os_adapter.set_keep_awake(enabled=False)
        config_manager.log_event("info", "main", f"{BRANDING.app_name} backend detenido")


app = FastAPI(
    title=BRANDING.app_name,
    version=BRANDING.app_version,
    description=BRANDING.description,
    lifespan=lifespan,
)

# Cargar fixtures dinámicamente ANTES de CORSMiddleware para que CORS quede como capa externa
# (garantizando respuestas 200 en OPTIONS y cabeceras CORS incluso en respuestas 503)
fixture_loader.discover_and_register(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:1420",
        "http://localhost:1420",
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ToggleFixtureRequest(BaseModel):
    enabled: bool


class MicMuteRequest(BaseModel):
    muted: bool


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "app": BRANDING.app_name,
        "slug": BRANDING.app_slug,
        "version": BRANDING.app_version,
        "license": BRANDING.app_license,
        "platform": os_adapter.platform_name,
        "uptime_seconds": round(time.monotonic() - START_TIME, 2),
    }


@app.get("/api/branding")
def get_branding() -> dict[str, Any]:
    return get_branding_dict()


@app.get("/api/auth/status")
def get_auth_status() -> dict[str, Any]:
    """Estado de sesión actual. En Fase 1 siempre opera en Modo Invitado (solo local)."""
    return config_manager.get_auth_status()


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    return {
        "config": config_manager.get_all(),
        "data_dir": str(config_manager.data_dir),
    }


@app.patch("/api/config/{section}")
def patch_config_section(section: str, updates: dict[str, Any]) -> dict[str, Any]:
    allowed = {"display", "keep_awake", "system", "remote", "onboarding"}
    if section not in allowed:
        raise HTTPException(status_code=400, detail=f"Sección de configuración no editable: {section}")
    updated = config_manager.update_section(section, updates)
    return {"section": section, "value": updated}


@app.get("/api/fixtures")
def list_fixtures() -> dict[str, Any]:
    return {"fixtures": fixture_loader.list_fixtures()}


@app.post("/api/fixtures/{fixture_id}/toggle")
async def toggle_fixture(fixture_id: str, payload: ToggleFixtureRequest) -> dict[str, Any]:
    updated = fixture_loader.set_enabled(fixture_id, payload.enabled)
    await ws_manager.broadcast("fixture_updated", updated)
    return {"fixture": updated}


@app.post("/api/system/mic-mute")
async def set_mic_mute(payload: MicMuteRequest) -> dict[str, Any]:
    updated = config_manager.update_section("system", {"mic_muted": payload.muted})
    await ws_manager.broadcast("mic_state", {"muted": bool(updated.get("mic_muted", False))})
    return {"muted": bool(updated.get("mic_muted", False))}


@app.get("/api/system/overview")
def get_system_overview() -> dict[str, Any]:
    monitors = [m.to_dict() for m in os_adapter.get_monitors()]
    display_cfg = config_manager.get_section("display")
    tv_monitor = None
    if display_cfg.get("tv_monitor_id"):
        tv_monitor = next((m for m in monitors if m["id"] == display_cfg["tv_monitor_id"]), None)
    if tv_monitor is None and len(monitors) > 1:
        tv_monitor = next((m for m in monitors if not m["is_primary"]), monitors[0])
    if tv_monitor is None and monitors:
        tv_monitor = monitors[0]

    fixtures = fixture_loader.list_fixtures()
    system_cfg = config_manager.get_section("system")

    return {
        "branding": get_branding_dict(),
        "auth": config_manager.get_auth_status(),
        "platform": os_adapter.platform_name,
        "volume": os_adapter.get_volume(),
        "keep_awake": os_adapter.get_keep_awake_status(),
        "power": os_adapter.get_power_status(),
        "monitors": monitors,
        "display_config": display_cfg,
        "tv_monitor": tv_monitor,
        "mic_muted": bool(system_cfg.get("mic_muted", False)),
        "fixtures_active": sum(1 for f in fixtures if f["enabled"]),
        "fixtures_total": len(fixtures),
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await ws_manager.connect(websocket)
    try:
        await websocket.send_json({"event": "connected", "payload": get_system_overview()})
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_json({"event": "pong", "payload": {}})
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("SITGES_HOME_HOST", BRANDING.default_host)
    port = int(os.environ.get("SITGES_HOME_PORT", str(BRANDING.default_port)))
    uvicorn.run(app, host=host, port=port)

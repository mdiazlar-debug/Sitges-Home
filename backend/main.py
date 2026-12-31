"""Sitges Home FastAPI sidecar entrypoint (Phase 1 + Phase 2)."""

from __future__ import annotations

import asyncio
import os
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.core.ai_providers import ai_provider_manager
from backend.core.branding import BRANDING, get_branding_dict
from backend.core.config import config_manager
from backend.core.fixture_loader import fixture_loader
from backend.core.model_manager import model_manager
from backend.core.os_adapter import os_adapter
from backend.core.router import LAYER1_REFERENCE, hybrid_router
from backend.core.voice_engine import voice_engine

START_TIME = time.monotonic()


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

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

    def broadcast_threadsafe(self, event: str, payload: dict[str, Any]) -> None:
        if self._loop and self._loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(self.broadcast(event, payload), self._loop)
            except Exception:
                pass


ws_manager = ConnectionManager()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ws_manager.set_loop(asyncio.get_running_loop())

    # Conectar callbacks de progreso de modelos y estados del motor de voz al WebSocket
    model_manager.set_progress_callback(
        lambda payload: ws_manager.broadcast_threadsafe("model_download", payload)
    )
    voice_engine.set_callbacks(
        state_callback=lambda _state, payload: ws_manager.broadcast_threadsafe("voice_state", payload),
        command_handler=lambda text: hybrid_router.route(text, simulate=False),
    )

    # Restaurar Keep-Awake guardado al iniciar
    ka = config_manager.get_section("keep_awake")
    if ka.get("enabled"):
        os_adapter.set_keep_awake(
            enabled=True,
            keep_display_on=bool(ka.get("keep_display_on", False)),
            only_when_plugged_in=bool(ka.get("only_when_plugged_in", True)),
        )

    # Si la escucha continua estaba habilitada y el modelo Vosk está instalado, iniciar automáticamente
    voice_cfg = config_manager.get_section("voice")
    if voice_cfg.get("enabled") and model_manager.get_vosk_model_path() is not None:
        voice_engine.start_listening()

    config_manager.log_event("info", "main", f"{BRANDING.app_name} backend iniciado")
    try:
        yield
    finally:
        voice_engine.stop_listening()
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


class ValidateWakeWordRequest(BaseModel):
    phrase: str = Field(..., max_length=80)


class TtsTestRequest(BaseModel):
    text: str = Field(default="Hola, soy Sitges Home. Así suena mi voz configurada.", max_length=300)
    preset: str | None = None
    rate: float | None = Field(default=None, ge=0.75, le=1.5)


class RouterTestRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)
    simulate: bool = True


class ShutdownConfirmRequest(BaseModel):
    confirmed: bool


class OverlayTestRequest(BaseModel):
    monitor_id: str | None = None
    overlay_position: str | None = None


class ProviderKeyRequest(BaseModel):
    api_key: str


class DefaultProviderRequest(BaseModel):
    provider_id: str


class PrefixesRequest(BaseModel):
    prefixes: list[str]


# =============================================================================
# Core & System endpoints (Phase 1)
# =============================================================================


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
    return config_manager.get_auth_status()


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    return {
        "config": config_manager.get_all(),
        "data_dir": str(config_manager.data_dir),
    }


@app.patch("/api/config/{section}")
def patch_config_section(section: str, updates: dict[str, Any]) -> dict[str, Any]:
    allowed = {"display", "keep_awake", "system", "remote", "onboarding", "voice"}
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
    muted = bool(updated.get("mic_muted", False))
    await ws_manager.broadcast("mic_state", {"muted": muted})
    await ws_manager.broadcast("voice_state", voice_engine.get_status())
    return {"muted": muted}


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
        "voice": voice_engine.get_status(),
        "media_session": os_adapter.get_media_session(),
        "fixtures_active": sum(1 for f in fixtures if f["enabled"]),
        "fixtures_total": len(fixtures),
    }


# =============================================================================
# Phase 2: Models, Voice Engine, TTS, Hybrid Router & Multi-AI BYOK
# =============================================================================


@app.get("/api/voice/models")
def list_voice_models() -> dict[str, Any]:
    return {"models": model_manager.list_models(), "models_dir": str(model_manager.models_dir)}


@app.post("/api/voice/models/{model_id}/download")
def download_voice_model(model_id: str) -> dict[str, Any]:
    try:
        return model_manager.start_download(model_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/voice/models/{model_id}/cancel")
def cancel_voice_model(model_id: str) -> dict[str, Any]:
    return model_manager.cancel_download(model_id)


@app.delete("/api/voice/models/{model_id}")
def delete_voice_model(model_id: str) -> dict[str, Any]:
    try:
        return model_manager.delete_model(model_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/voice/status")
def get_voice_status() -> dict[str, Any]:
    return voice_engine.get_status()


@app.get("/api/voice/microphones")
def get_microphones() -> dict[str, Any]:
    return {"microphones": voice_engine.list_microphones()}


@app.patch("/api/voice/config")
async def update_voice_config(updates: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "enabled",
        "wake_word",
        "wake_word_aliases",
        "wake_debug_log",
        "mic_device_index",
        "whisper_size",
        "ducking_enabled",
        "pause_media_on_wake",
        "feedback_mode",
        "tts_engine",
        "tts_preset",
        "tts_voice",
        "tts_rate",
        "overlay_auto_hide_seconds",
        "overlay_monitor_mode",
        "global_mute_shortcut",
    }
    safe = {k: v for k, v in updates.items() if k in allowed}
    updated = config_manager.update_section("voice", safe)
    await ws_manager.broadcast("voice_state", voice_engine.get_status())
    return {"config": updated, "status": voice_engine.get_status()}


@app.post("/api/voice/validate-wake-word")
def validate_wake_word(payload: ValidateWakeWordRequest) -> dict[str, Any]:
    return voice_engine.validate_wake_word(payload.phrase)


@app.post("/api/voice/start")
async def start_voice() -> dict[str, Any]:
    res = voice_engine.start_listening()
    await ws_manager.broadcast("voice_state", voice_engine.get_status())
    return res


@app.post("/api/voice/stop")
async def stop_voice() -> dict[str, Any]:
    res = voice_engine.stop_listening()
    await ws_manager.broadcast("voice_state", voice_engine.get_status())
    return res


@app.post("/api/voice/wake-test/start")
def start_wake_test() -> dict[str, Any]:
    return voice_engine.start_wake_test()


@app.post("/api/voice/wake-test/stop")
def stop_wake_test() -> dict[str, Any]:
    return voice_engine.stop_wake_test()


@app.post("/api/voice/push-to-talk/start")
def ptt_start() -> dict[str, Any]:
    try:
        return voice_engine.push_to_talk_start()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"No se pudo abrir el micrófono: {exc}") from exc


@app.post("/api/voice/push-to-talk/stop")
async def ptt_stop() -> dict[str, Any]:
    return voice_engine.push_to_talk_stop()


@app.post("/api/voice/overlay/test")
async def test_overlay_position(payload: OverlayTestRequest | None = None) -> dict[str, Any]:
    await ws_manager.broadcast(
        "voice_state",
        {
            "state": "response",
            "overlay_test": True,
            "preview_monitor_id": payload.monitor_id if payload else None,
            "preview_position": payload.overlay_position if payload else None,
            "transcript": "Vista previa de posición",
            "response": "Así se verá el overlay de Sitges Home en la pantalla elegida.",
            "terminal": True,
            "auto_hide_seconds": 3,
        },
    )
    return {"ok": True, "auto_hide_seconds": 3}


@app.get("/api/voice/tts/voices")
async def get_tts_voices() -> dict[str, Any]:
    return await voice_engine.list_tts_presets_async()


@app.post("/api/voice/tts/test")
async def test_tts(payload: TtsTestRequest) -> dict[str, Any]:
    # "Probar voz" no debe abrir ni trabar el overlay ni alterar el estado de escucha pasiva
    return await voice_engine.speak_async(
        text=payload.text,
        preset_override=payload.preset,
        rate_override=payload.rate,
        force_spoken=True,
        emit_overlay=False,
    )


@app.get("/api/router/reference")
def get_router_reference() -> dict[str, Any]:
    return {"commands": LAYER1_REFERENCE}


@app.post("/api/router/test")
async def test_router(payload: RouterTestRequest) -> dict[str, Any]:
    result = await asyncio.to_thread(hybrid_router.route, payload.text, payload.simulate)
    if not payload.simulate:
        await ws_manager.broadcast(
            "voice_state",
            {
                "state": "confirm_pending" if result.get("requires_confirmation") else voice_engine.get_status()["state"],
                "transcript": payload.text,
                "response": result.get("response", ""),
                "requires_confirmation": bool(result.get("requires_confirmation")),
                "confirmation_action": result.get("confirmation_action"),
            },
        )
    return result


@app.post("/api/router/confirm-shutdown")
async def confirm_shutdown(payload: ShutdownConfirmRequest) -> dict[str, Any]:
    result = hybrid_router.confirm_shutdown(payload.confirmed, simulate=False)
    await ws_manager.broadcast(
        "voice_state",
        {
            "state": "listening" if voice_engine.get_status()["running"] else "idle",
            "response": result.get("response", ""),
            "requires_confirmation": False,
        },
    )
    return result


@app.get("/api/ai/providers")
def list_ai_providers() -> dict[str, Any]:
    return ai_provider_manager.list_providers()


@app.patch("/api/ai/providers/{provider_id}")
def update_ai_provider(provider_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    try:
        return {"provider": ai_provider_manager.update_provider(provider_id, updates)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.put("/api/ai/providers/{provider_id}/key")
def set_ai_provider_key(provider_id: str, payload: ProviderKeyRequest) -> dict[str, Any]:
    try:
        saved = ai_provider_manager.set_api_key(provider_id, payload.api_key)
        return {"ok": saved, "provider": ai_provider_manager.get_provider(provider_id)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/ai/providers/{provider_id}/key")
def delete_ai_provider_key(provider_id: str) -> dict[str, Any]:
    try:
        deleted = ai_provider_manager.delete_api_key(provider_id)
        return {"ok": deleted, "provider": ai_provider_manager.get_provider(provider_id)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/ai/providers/{provider_id}/test")
async def test_ai_provider(provider_id: str) -> dict[str, Any]:
    return await asyncio.to_thread(ai_provider_manager.test_connection, provider_id)


@app.put("/api/ai/default")
def set_default_ai_provider(payload: DefaultProviderRequest) -> dict[str, Any]:
    try:
        return ai_provider_manager.set_default_provider(payload.provider_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/ai/prefixes")
def set_ai_prefixes(payload: PrefixesRequest) -> dict[str, Any]:
    return {"explicit_prefixes": ai_provider_manager.set_explicit_prefixes(payload.prefixes)}


# =============================================================================
# WebSocket realtime channel
# =============================================================================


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

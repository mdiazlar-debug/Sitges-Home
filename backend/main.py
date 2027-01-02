"""Sitges Home FastAPI sidecar entrypoint (Phase 1 + Phase 2)."""

from __future__ import annotations

import asyncio
import base64
import os
import sys
import time
import webbrowser
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.core.ai_providers import ai_provider_manager
from backend.core.backup import (
    build_backup_filename,
    export_backup_bytes,
    import_backup_bytes,
    preview_backup_bytes,
)
from backend.core.branding import BRANDING, get_branding_dict
from backend.core.conditional_rules import conditional_rules_manager
from backend.core.config import config_manager
from backend.core.fixture_loader import fixture_loader
from backend.core.google_auth import google_auth_manager
from backend.core.logging_control import logging_controller
from backend.core.mobile_remote import remote_manager
from backend.core.model_manager import model_manager
from backend.core.os_adapter import os_adapter
from backend.core.presence import presence_manager
from backend.core.radio_ambient import radio_ambient_manager
from backend.core.router import LAYER1_REFERENCE, _collect_all_domotics_candidates, hybrid_router
from backend.core.scheduler import automation_manager, compute_sun_times
from backend.core.share import share_manager
from backend.core.voice_engine import voice_engine
from backend.core.weather import network_info_service, weather_service

START_TIME = time.monotonic()


def _configure_runtime_logging() -> None:
    """Inicializa el handler rotativo dinámico en %APPDATA%\\sitges-home\\logs\\backend.log."""
    logging_controller.configure()


_configure_runtime_logging()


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


def maybe_start_voice_on_boot() -> dict[str, Any]:
    """Inicia la escucha de voz al arrancar si voice_auto_listen_on_start está activado (nunca bloquea el inicio)."""
    voice_cfg = config_manager.get_section("voice")
    if not bool(voice_cfg.get("voice_auto_listen_on_start", False)):
        return {"attempted": False, "started": False, "warning": None}
    if model_manager.get_vosk_model_path() is None:
        warn = "Auto-escucha al abrir omitida: falta descargar el modelo Vosk español."
        print(f"[voice-boot] {warn}", flush=True)
        config_manager.log_event("warning", "voice", warn)
        return {"attempted": True, "started": False, "warning": warn}
    try:
        res = voice_engine.start_listening()
        if not res.get("ok"):
            warn = f"Auto-escucha al abrir no pudo iniciar: {res.get('error') or 'error desconocido'}"
            print(f"[voice-boot] {warn}", flush=True)
            config_manager.log_event("warning", "voice", warn)
            return {"attempted": True, "started": False, "warning": warn}
        return {"attempted": True, "started": True, "warning": None}
    except Exception as exc:
        warn = f"Auto-escucha al abrir falló (micrófono/audio): {exc}"
        print(f"[voice-boot] {warn}", flush=True)
        config_manager.log_event("warning", "voice", warn)
        return {"attempted": True, "started": False, "warning": warn}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ws_manager.set_loop(asyncio.get_running_loop())

    def _collect_stt_prompt_terms() -> list[str]:
        terms: list[str] = []
        try:
            from backend.fixtures.launcher.fixture import _load_apps

            for a in _load_apps():
                terms.append(a["name"])
                terms.extend(a.get("aliases", []))
        except Exception:
            pass
        for dev, names in _collect_all_domotics_candidates():
            terms.extend(names)
        for sc in automation_manager.list_scenes():
            terms.append(sc["name"])
            terms.extend(sc.get("aliases", []))
        return terms

    # Conectar callbacks de progreso de modelos, scheduler y estados del motor de voz al WebSocket
    model_manager.set_progress_callback(
        lambda payload: ws_manager.broadcast_threadsafe("model_download", payload)
    )
    voice_engine.set_callbacks(
        state_callback=lambda _state, payload: ws_manager.broadcast_threadsafe("voice_state", payload),
        command_handler=lambda text: hybrid_router.route(text, simulate=False),
        prompt_context_provider=_collect_stt_prompt_terms,
    )
    automation_manager.set_callbacks(
        event_callback=lambda ev, payload: ws_manager.broadcast_threadsafe(ev, payload),
        tts_callback=lambda text, source="scene": asyncio.run(
            voice_engine.speak_async(text, emit_overlay=False, tts_source=source)
        ),
    )
    presence_manager.set_tts_callback(
        lambda text: asyncio.run(voice_engine.speak_async(text, emit_overlay=False, tts_source="presence"))
    )
    conditional_rules_manager.set_tts_callback(
        lambda text: asyncio.run(voice_engine.speak_async(text, emit_overlay=False, tts_source="rule"))
    )
    radio_ambient_manager.set_state_callback(
        lambda state: ws_manager.broadcast("radio_state", state)
    )
    automation_manager.start()

    # Restaurar Keep-Awake guardado al iniciar
    ka = config_manager.get_section("keep_awake")
    if ka.get("enabled"):
        os_adapter.set_keep_awake(
            enabled=True,
            keep_display_on=bool(ka.get("keep_display_on", False)),
            only_when_plugged_in=bool(ka.get("only_when_plugged_in", True)),
        )

    # Conectar avisos de fallback / reactivación / sugerencia Ollama al canal WebSocket
    ai_provider_manager.set_notice_callback(lambda payload: ws_manager.broadcast_threadsafe("ai_notice", payload))
    google_auth_manager.set_event_callback(lambda payload: ws_manager.broadcast_threadsafe("auth_updated", payload))

    # Si voice_auto_listen_on_start está habilitado, iniciar la escucha sin bloquear el arranque
    maybe_start_voice_on_boot()

    config_manager.log_event("info", "main", f"{BRANDING.app_name} backend iniciado")
    try:
        yield
    finally:
        remote_manager.stop()
        automation_manager.stop()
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


class OpenUrlRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2000)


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


class PriorityOrderRequest(BaseModel):
    order: list[str]


class FallbackSettingsRequest(BaseModel):
    auto_fallback: bool | None = None
    fallback_tts_notice: bool | None = None


class OverlayColorRequest(BaseModel):
    color: str = Field(..., min_length=7, max_length=7)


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
    allowed = {"display", "keep_awake", "system", "remote", "onboarding", "voice", "location"}
    if section not in allowed:
        raise HTTPException(status_code=400, detail=f"Sección de configuración no editable: {section}")
    updated = config_manager.update_section(section, updates)
    if section == "location":
        weather_service.invalidate_cache()
        automation_manager.sync_all_jobs()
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


@app.post("/api/system/open-url")
def open_external_url(payload: OpenUrlRequest) -> dict[str, Any]:
    raw_url = (payload.url or "").strip()
    parsed = urlparse(raw_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        err = f"URL inválida o esquema no permitido (solo http/https): {raw_url}"
        print(f"[open-url] url={raw_url!r} | ok=False | error={err}", flush=True)
        raise HTTPException(status_code=400, detail=err)

    try:
        if sys.platform == "win32":
            os.startfile(raw_url)  # type: ignore[attr-defined]
        else:
            opened = webbrowser.open(raw_url)
            if not opened:
                raise RuntimeError("No se pudo iniciar el navegador predeterminado.")
        print(f"[open-url] url={raw_url!r} | ok=True | error=None", flush=True)
        return {"ok": True, "url": raw_url}
    except Exception as exc:
        err = str(exc)
        print(f"[open-url] url={raw_url!r} | ok=False | error={err}", flush=True)
        return {"ok": False, "url": raw_url, "error": err}


@app.get("/api/system/weather")
async def get_system_weather(refresh: bool = False) -> dict[str, Any]:
    return await asyncio.to_thread(weather_service.get_weather, refresh)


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

    favorites = [dev for dev, _ in _collect_all_domotics_candidates() if dev.get("favorite")][:6]
    quick_scenes = [s for s in automation_manager.list_scenes() if s.get("enabled")][:4]
    active_timers = automation_manager.list_timers(only_active=True)
    schedules = [s for s in automation_manager.list_schedules() if s.get("enabled") and s.get("next_run_at")]
    schedules.sort(key=lambda s: s["next_run_at"] or "")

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
        "location": config_manager.get_section("location"),
        "solar": automation_manager.get_local_sun_times(),
        "network": network_info_service.get_network_info(),
        "domotics_favorites": favorites,
        "scenes_quick": quick_scenes,
        "active_timers": active_timers,
        "next_schedule": schedules[0] if schedules else None,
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
        "voice_auto_listen_on_start",
        "voice_follow_up_after_reply",
        "whisper_vocab_hints",
        "wake_word",
        "wake_word_aliases",
        "wake_debug_log",
        "mic_device_index",
        "mic_sensitivity_floor",
        "whisper_size",
        "stt_cloud_groq_enabled",
        "ducking_enabled",
        "pause_media_on_wake",
        "barge_in_enabled",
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
    if "whisper_size" in safe:
        voice_engine.preload_whisper_async()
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


class StopSpeakingRequest(BaseModel):
    reason: str = "button"


@app.post("/api/voice/stop-speaking")
async def stop_speaking(payload: StopSpeakingRequest | None = None) -> dict[str, Any]:
    return voice_engine.stop_speaking(payload.reason if payload else "button")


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
                "state": "confirm_pending" if result.get("requires_confirmation") else "response",
                "transcript": payload.text,
                "response": result.get("response", ""),
                "requires_confirmation": bool(result.get("requires_confirmation")),
                "confirmation_action": result.get("confirmation_action"),
                "source_layer": result.get("source_layer"),
                "provider_id": result.get("provider_id"),
                "provider_label": result.get("provider_label"),
                "accent_color": result.get("accent_color"),
                "terminal": not bool(result.get("requires_confirmation")),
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


@app.get("/api/ai/providers/{provider_id}/models")
async def get_ai_provider_models(provider_id: str, refresh: bool = False) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(ai_provider_manager.get_models_for_provider, provider_id, refresh)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/ai/providers/{provider_id}/models/refresh")
async def refresh_ai_provider_models(provider_id: str) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(ai_provider_manager.get_models_for_provider, provider_id, True)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/ai/providers/{provider_id}/retry")
def retry_ai_provider_now(provider_id: str) -> dict[str, Any]:
    try:
        return {"ok": True, "provider": ai_provider_manager.clear_provider_cooldown(provider_id)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.put("/api/ai/priority")
def set_ai_priority(payload: PriorityOrderRequest) -> dict[str, Any]:
    return {"priority_order": ai_provider_manager.set_priority_order(payload.order)}


@app.put("/api/ai/fallback")
def set_ai_fallback_settings(payload: FallbackSettingsRequest) -> dict[str, Any]:
    return ai_provider_manager.set_fallback_settings(
        auto_fallback=payload.auto_fallback,
        fallback_tts_notice=payload.fallback_tts_notice,
    )


@app.put("/api/ai/overlay-color/layer1")
def set_layer1_overlay_color(payload: OverlayColorRequest) -> dict[str, Any]:
    try:
        return {"overlay_color_layer1": ai_provider_manager.set_layer1_overlay_color(payload.color)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/ai/ollama/status")
async def get_ollama_status() -> dict[str, Any]:
    return await asyncio.to_thread(ai_provider_manager.check_ollama_status)


# =============================================================================
# Phase 3: Scenes, Schedules, Solar & Timers
# =============================================================================


class ScenePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    icon: str = "sparkles"
    accent: str = "#0EA5E9"
    aliases: list[str] = Field(default_factory=list)
    steps: list[dict[str, Any]] = Field(default_factory=list)
    announcement: str = ""
    enabled: bool = True


class SchedulePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    trigger_type: str = "fixed"  # fixed | sunrise | sunset
    time_hhmm: str | None = "20:00"
    offset_minutes: int = 0
    days: list[str] = Field(default_factory=lambda: ["mon", "tue", "wed", "thu", "fri", "sat", "sun"])
    action_type: str = "scene"  # scene | device
    action_payload: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    retry_on_offline: bool = False
    retry_window_minutes: int = Field(default=120, ge=5, le=720)


class TimerCreatePayload(BaseModel):
    duration_seconds: int = Field(..., ge=1, le=86400)
    label: str = ""
    action: dict[str, Any] = Field(default_factory=dict)


class StopwatchStartPayload(BaseModel):
    label: str = ""


@app.get("/api/scenes")
def list_scenes() -> dict[str, Any]:
    return {"scenes": automation_manager.list_scenes()}


@app.post("/api/scenes", status_code=201)
def create_scene(payload: ScenePayload) -> dict[str, Any]:
    return {"scene": automation_manager.create_scene(payload.model_dump())}


@app.put("/api/scenes/{scene_id}")
def update_scene(scene_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    updated = automation_manager.update_scene(scene_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail="Escena no encontrada.")
    return {"scene": updated}


@app.delete("/api/scenes/{scene_id}")
def delete_scene(scene_id: str) -> dict[str, Any]:
    if not automation_manager.delete_scene(scene_id):
        raise HTTPException(status_code=404, detail="Escena no encontrada.")
    return {"deleted": scene_id}


@app.post("/api/scenes/{scene_id}/run")
async def run_scene(scene_id: str) -> dict[str, Any]:
    res = await asyncio.to_thread(automation_manager.run_scene, scene_id, "manual")
    if res.get("disabled"):
        raise HTTPException(status_code=409, detail=res.get("error") or "La escena está deshabilitada.")
    return res


@app.get("/api/schedules")
def list_schedules() -> dict[str, Any]:
    return {"schedules": automation_manager.list_schedules(), "solar": automation_manager.get_local_sun_times()}


@app.post("/api/schedules", status_code=201)
def create_schedule(payload: SchedulePayload) -> dict[str, Any]:
    return {"schedule": automation_manager.create_schedule(payload.model_dump())}


@app.put("/api/schedules/{sched_id}")
def update_schedule(sched_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    updated = automation_manager.update_schedule(sched_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail="Horario no encontrado.")
    return {"schedule": updated}


@app.delete("/api/schedules/{sched_id}")
def delete_schedule(sched_id: str) -> dict[str, Any]:
    if not automation_manager.delete_schedule(sched_id):
        raise HTTPException(status_code=404, detail="Horario no encontrado.")
    return {"deleted": sched_id}


@app.post("/api/schedules/{sched_id}/run")
async def run_schedule(sched_id: str) -> dict[str, Any]:
    return await asyncio.to_thread(automation_manager.run_schedule_now, sched_id)


@app.get("/api/solar")
def get_solar(lat: float | None = None, lon: float | None = None, tz: str = "America/Argentina/Buenos_Aires") -> dict[str, Any]:
    if lat is not None and lon is not None:
        return {"configured": True, **compute_sun_times(lat, lon, tz)}
    return automation_manager.get_local_sun_times()


@app.get("/api/timers")
def list_timers(only_active: bool = False) -> dict[str, Any]:
    return {"timers": automation_manager.list_timers(only_active=only_active)}


@app.post("/api/timers", status_code=201)
def create_timer(payload: TimerCreatePayload) -> dict[str, Any]:
    return {"timer": automation_manager.create_timer(payload.duration_seconds, payload.label, payload.action)}


@app.delete("/api/timers/{timer_id}")
def cancel_timer(timer_id: str) -> dict[str, Any]:
    return automation_manager.cancel_timer(timer_id)


@app.get("/api/stopwatch")
def get_stopwatch() -> dict[str, Any]:
    return automation_manager.get_stopwatch_status()


@app.post("/api/stopwatch/start")
def start_stopwatch(payload: StopwatchStartPayload | None = None) -> dict[str, Any]:
    return automation_manager.start_stopwatch(payload.label if payload else "")


@app.post("/api/stopwatch/stop")
def stop_stopwatch() -> dict[str, Any]:
    return automation_manager.stop_stopwatch()


@app.delete("/api/stopwatch/logs/{log_id}")
def delete_stopwatch_log(log_id: str) -> dict[str, Any]:
    if not automation_manager.delete_stopwatch_log(log_id):
        raise HTTPException(status_code=404, detail="Registro de cronómetro no encontrado.")
    return {"deleted": log_id}


class VacuumCommandPayload(BaseModel):
    code: str = Field(..., min_length=1, max_length=64)
    value: Any


@app.get("/api/domotics/vacuums")
async def list_domotics_vacuums(refresh: bool = False) -> dict[str, Any]:
    from backend.fixtures.tuya_lan.fixture import list_vacuums

    vacuums = await asyncio.to_thread(list_vacuums, refresh)
    return {"vacuums": vacuums}


@app.post("/api/domotics/vacuums/{device_id}/command")
async def send_domotics_vacuum_command(device_id: str, payload: VacuumCommandPayload) -> dict[str, Any]:
    from backend.fixtures.tuya_lan.fixture import send_vacuum_command

    return await asyncio.to_thread(send_vacuum_command, device_id, payload.code.strip(), payload.value)


class AdvancedDeviceConfigPayload(BaseModel):
    display_name: str | None = Field(default=None, max_length=80)
    actions: list[dict[str, Any]] | None = None
    show_on_dashboard: bool | None = None
    show_on_remote: bool | None = None


class AdvancedDeviceActionPayload(BaseModel):
    code: str = Field(..., min_length=1, max_length=64)
    value: Any


@app.get("/api/domotics/advanced-devices")
async def list_advanced_devices(
    refresh: bool = False,
    only_dashboard: bool = False,
    only_remote: bool = False,
) -> dict[str, Any]:
    from backend.core.advanced_devices import advanced_device_manager

    devices = await asyncio.to_thread(
        advanced_device_manager.list_devices, refresh, only_dashboard, only_remote
    )
    return {"devices": devices}


@app.put("/api/domotics/advanced-devices/{device_id}/config")
async def update_advanced_device_config(
    device_id: str,
    payload: AdvancedDeviceConfigPayload,
) -> dict[str, Any]:
    from backend.core.advanced_devices import advanced_device_manager

    data = payload.model_dump(exclude_none=True)
    device = await asyncio.to_thread(advanced_device_manager.save_config, device_id, data)
    return {"ok": True, "device": device}


@app.post("/api/domotics/advanced-devices/{device_id}/action")
async def execute_advanced_device_action(
    device_id: str,
    payload: AdvancedDeviceActionPayload,
) -> dict[str, Any]:
    from backend.core.advanced_devices import advanced_device_manager

    return await asyncio.to_thread(
        advanced_device_manager.execute_action, device_id, payload.code.strip(), payload.value
    )


# =============================================================================
# Phase 4: Encrypted Backup (.sitgesbackup), Optional Google OAuth/Drive, LAN Mobile Remote
# =============================================================================


class BackupExportPayload(BaseModel):
    password: str = Field(..., min_length=8, max_length=256)
    include_secrets: bool = True


class BackupImportPayload(BaseModel):
    password: str = Field(..., min_length=1, max_length=256)
    data_base64: str = Field(..., min_length=16)
    restore_secrets: bool = True
    mode: str = Field(default="merge", pattern="^(merge|replace)$")
    sections: dict[str, bool] | None = None


class BackupPreviewPayload(BaseModel):
    password: str = Field(..., min_length=1, max_length=256)
    data_base64: str = Field(..., min_length=16)


class GoogleClientConfigPayload(BaseModel):
    raw_json: str = Field(..., min_length=10)


class DriveRestorePayload(BaseModel):
    file_id: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1, max_length=256)
    mode: str = Field(default="merge", pattern="^(merge|replace)$")
    sections: dict[str, bool] | None = None


class RemoteStartPayload(BaseModel):
    port: int | None = None
    selected_ip: str | None = None


class RemoteIpPayload(BaseModel):
    ip: str = Field(..., min_length=4, max_length=64)


@app.post("/api/backup/export")
async def export_backup(payload: BackupExportPayload) -> Response:
    try:
        raw_bytes, meta = await asyncio.to_thread(
            export_backup_bytes, payload.password, payload.include_secrets
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    filename = str(meta.get("filename") or build_backup_filename(payload.include_secrets))
    return Response(
        content=raw_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/backup/preview")
async def preview_backup(payload: BackupPreviewPayload) -> dict[str, Any]:
    try:
        raw_bytes = base64.b64decode(payload.data_base64)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Archivo de respaldo codificado de forma inválida.") from exc
    try:
        return await asyncio.to_thread(preview_backup_bytes, raw_bytes, payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/backup/import")
async def import_backup(payload: BackupImportPayload) -> dict[str, Any]:
    try:
        raw_bytes = base64.b64decode(payload.data_base64)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Archivo de respaldo codificado de forma inválida.") from exc
    try:
        return await asyncio.to_thread(
            import_backup_bytes,
            raw_bytes,
            payload.password,
            None,
            payload.restore_secrets,
            mode=payload.mode,
            sections=payload.sections,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        import logging, traceback

        logging.getLogger("sitges_home.backup").error(
            "Fallo en /api/backup/import:\n%s", traceback.format_exc()
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/auth/google/status")
def google_auth_status() -> dict[str, Any]:
    return google_auth_manager.get_status()


@app.post("/api/auth/google/client-config")
def google_save_client_config(payload: GoogleClientConfigPayload) -> dict[str, Any]:
    try:
        return google_auth_manager.save_client_config(payload.raw_json)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/auth/google/client-config")
def google_delete_client_config() -> dict[str, Any]:
    return google_auth_manager.remove_client_config()


@app.post("/api/auth/google/login")
def google_start_login() -> dict[str, Any]:
    return google_auth_manager.start_oauth_login(open_browser=True)


@app.post("/api/auth/google/logout")
def google_logout() -> dict[str, Any]:
    return google_auth_manager.logout()


@app.get("/api/auth/google/drive/backups")
async def google_list_backups() -> dict[str, Any]:
    try:
        files = await asyncio.to_thread(google_auth_manager.list_drive_backups)
        return {"ok": True, "files": files}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/auth/google/drive/upload")
async def google_upload_backup(payload: BackupExportPayload) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(
            google_auth_manager.upload_backup_to_drive, payload.password, payload.include_secrets
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _download_drive_backup_bytes(file_id: str) -> bytes:
    import httpx
    from backend.core.google_auth import GOOGLE_DRIVE_FILES_URI

    token = google_auth_manager._get_valid_access_token()
    with httpx.Client(timeout=30.0) as client:
        resp = client.get(
            f"{GOOGLE_DRIVE_FILES_URI}/{file_id}",
            params={"alt": "media"},
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        return resp.content


@app.post("/api/auth/google/drive/preview")
async def google_preview_backup(payload: DriveRestorePayload) -> dict[str, Any]:
    try:
        raw = await asyncio.to_thread(_download_drive_backup_bytes, payload.file_id)
        return await asyncio.to_thread(preview_backup_bytes, raw, payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"No se pudo inspeccionar el respaldo de Drive: {exc}") from exc


@app.post("/api/auth/google/drive/restore")
async def google_restore_backup(payload: DriveRestorePayload) -> dict[str, Any]:
    try:
        raw = await asyncio.to_thread(_download_drive_backup_bytes, payload.file_id)
        return await asyncio.to_thread(
            import_backup_bytes,
            raw,
            payload.password,
            None,
            True,
            mode=payload.mode,
            sections=payload.sections,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        import logging, traceback

        logging.getLogger("sitges_home.backup").error(
            "Fallo en /api/auth/google/drive/restore:\n%s", traceback.format_exc()
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/auth/google/drive/backups/{file_id}")
async def google_delete_backup(file_id: str) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(google_auth_manager.delete_drive_backup, file_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/remote/status")
def get_remote_status() -> dict[str, Any]:
    return remote_manager.get_status()


@app.post("/api/remote/start")
async def start_remote_server(payload: RemoteStartPayload | None = None) -> dict[str, Any]:
    return await asyncio.to_thread(
        remote_manager.start,
        payload.port if payload else None,
        payload.selected_ip if payload else None,
    )


@app.post("/api/remote/stop")
async def stop_remote_server() -> dict[str, Any]:
    return await asyncio.to_thread(remote_manager.stop)


@app.post("/api/remote/ip")
def set_remote_ip(payload: RemoteIpPayload) -> dict[str, Any]:
    return remote_manager.set_selected_ip(payload.ip)


@app.post("/api/remote/pin/regenerate")
def regenerate_remote_pin() -> dict[str, Any]:
    remote_manager.regenerate_pin()
    return remote_manager.get_status()


@app.delete("/api/remote/sessions/{session_id}")
def revoke_remote_session(session_id: str) -> dict[str, Any]:
    if not remote_manager.revoke_session(session_id):
        raise HTTPException(status_code=404, detail="Sesión no encontrada.")
    return {"revoked": session_id, "status": remote_manager.get_status()}


@app.delete("/api/remote/sessions")
def revoke_all_remote_sessions() -> dict[str, Any]:
    count = remote_manager.revoke_all_sessions()
    return {"revoked_count": count, "status": remote_manager.get_status()}


# =============================================================================
# LAN Drop (Compartir)
# =============================================================================


class ShareTextPayload(BaseModel):
    text: str = Field(..., min_length=1, max_length=50000)
    sender_name: str = Field(default="PC Principal", max_length=48)
    target_name: str = Field(default="Todos", max_length=48)


class ShareSettingsPayload(BaseModel):
    max_file_mb: int | None = Field(default=None, ge=1, le=4096)
    retention_hours: int | None = Field(default=None, ge=0, le=2160)


@app.get("/api/share/items")
def list_share_items(peer: str | None = None) -> dict[str, Any]:
    return share_manager.list_items(peer_name=peer)


@app.post("/api/share/text", status_code=201)
async def create_share_text(payload: ShareTextPayload) -> dict[str, Any]:
    item = share_manager.create_text_item(payload.text, payload.sender_name, payload.target_name)
    await ws_manager.broadcast("share_updated", {"action": "created", "item": item})
    return {"ok": True, "item": item}


@app.post("/api/share/upload", status_code=201)
async def upload_share_file(
    request: Request,
    filename: str | None = None,
    sender_name: str | None = None,
    target_name: str | None = None,
) -> dict[str, Any]:
    fname = request.headers.get("x-file-name") or filename or "archivo"
    sender = request.headers.get("x-sender-name") or sender_name or "PC Principal"
    target = request.headers.get("x-target-name") or target_name or "Todos"
    ctype = request.headers.get("content-type") or "application/octet-stream"
    item = await share_manager.save_stream_upload(
        request,
        filename=fname,
        content_type=ctype,
        sender_name=sender,
        target_name=target,
    )
    await ws_manager.broadcast("share_updated", {"action": "created", "item": item})
    return {"ok": True, "item": item}


@app.get("/api/share/files/{item_id}")
def download_share_file(item_id: str, request: Request, inline: bool = False) -> Response:
    return share_manager.build_file_response(item_id, request, inline=inline)


@app.delete("/api/share/items/{item_id}")
async def delete_share_item(item_id: str) -> dict[str, Any]:
    if not share_manager.delete_item(item_id):
        raise HTTPException(status_code=404, detail="Elemento compartido no encontrado.")
    await ws_manager.broadcast("share_updated", {"action": "deleted", "id": item_id})
    return {"ok": True, "deleted": item_id}


@app.delete("/api/share/items")
async def clear_share_items() -> dict[str, Any]:
    count = share_manager.clear_all()
    await ws_manager.broadcast("share_updated", {"action": "cleared", "count": count})
    return {"ok": True, "deleted_count": count}


@app.patch("/api/share/settings")
def update_share_settings(payload: ShareSettingsPayload) -> dict[str, Any]:
    return {"ok": True, "settings": share_manager.update_settings(payload.max_file_mb, payload.retention_hours)}


class LoggingConfigPayload(BaseModel):
    verbose_logging: bool


@app.get("/api/system/logging")
def get_logging_status() -> dict[str, Any]:
    return logging_controller.get_status()


@app.patch("/api/system/logging")
def update_logging_config(payload: LoggingConfigPayload) -> dict[str, Any]:
    return logging_controller.set_verbose(payload.verbose_logging)


@app.post("/api/system/logging/clear")
def clear_logging_file() -> dict[str, Any]:
    return logging_controller.clear_log()


@app.post("/api/system/logging/open-folder")
def open_logging_folder() -> dict[str, Any]:
    return logging_controller.open_logs_folder()


@app.post("/api/share/items/{item_id}/open-tv")
async def open_share_item_on_tv(item_id: str) -> dict[str, Any]:
    return await asyncio.to_thread(share_manager.open_on_tv, item_id)


# =============================================================================
# Reglas condicionales locales (solar offset / clima / auto-apagado por duración)
# =============================================================================


class ConditionalRulePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    enabled: bool = True
    trigger_type: str = Field(..., pattern="^(solar|weather|duration)$")
    trigger_config: dict[str, Any] = Field(default_factory=dict)
    conditions: dict[str, Any] = Field(default_factory=dict)
    action: dict[str, Any] = Field(default_factory=dict)


@app.get("/api/rules")
def list_conditional_rules() -> dict[str, Any]:
    return {"rules": conditional_rules_manager.list_rules()}


@app.post("/api/rules", status_code=201)
def create_conditional_rule(payload: ConditionalRulePayload) -> dict[str, Any]:
    try:
        rule = conditional_rules_manager.create_rule(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    automation_manager.sync_all_jobs()
    return {"ok": True, "rule": rule}


@app.put("/api/rules/{rule_id}")
def update_conditional_rule(rule_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        rule = conditional_rules_manager.update_rule(rule_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not rule:
        raise HTTPException(status_code=404, detail="Regla condicional no encontrada.")
    automation_manager.sync_all_jobs()
    return {"ok": True, "rule": rule}


@app.delete("/api/rules/{rule_id}")
def delete_conditional_rule(rule_id: str) -> dict[str, Any]:
    if not conditional_rules_manager.delete_rule(rule_id):
        raise HTTPException(status_code=404, detail="Regla condicional no encontrada.")
    automation_manager.sync_all_jobs()
    return {"ok": True, "deleted": rule_id}


@app.post("/api/rules/{rule_id}/test")
async def test_conditional_rule(rule_id: str) -> dict[str, Any]:
    res = await asyncio.to_thread(conditional_rules_manager.execute_rule, rule_id, True)
    if not res.get("ok") and res.get("error") == "Regla no encontrada.":
        raise HTTPException(status_code=404, detail=res["error"])
    return res


# =============================================================================
# Presencia automática por Wi-Fi + Saludo de bienvenida
# =============================================================================


class PresenceDevicePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    ip: str = Field(default="", max_length=64)
    mac: str = Field(default="", max_length=32)
    enabled: bool = True


@app.get("/api/presence/status")
def get_presence_status() -> dict[str, Any]:
    return presence_manager.get_status()


@app.patch("/api/presence/config")
async def patch_presence_config(payload: dict[str, Any]) -> dict[str, Any]:
    cfg = presence_manager.update_config(payload)
    status = presence_manager.get_status()
    await ws_manager.broadcast("presence_state", status)
    return {"ok": True, "config": cfg, "status": status}


@app.post("/api/presence/devices", status_code=201)
async def create_presence_device(payload: PresenceDevicePayload) -> dict[str, Any]:
    try:
        dev = presence_manager.add_device(payload.name, payload.ip, payload.mac, payload.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    status = presence_manager.get_status()
    await ws_manager.broadcast("presence_state", status)
    return {"ok": True, "device": dev, "status": status}


@app.put("/api/presence/devices/{device_id}")
async def update_presence_device(device_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        dev = presence_manager.update_device(device_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not dev:
        raise HTTPException(status_code=404, detail="Dispositivo de presencia no encontrado.")
    status = presence_manager.get_status()
    await ws_manager.broadcast("presence_state", status)
    return {"ok": True, "device": dev, "status": status}


@app.delete("/api/presence/devices/{device_id}")
async def delete_presence_device(device_id: str) -> dict[str, Any]:
    if not presence_manager.delete_device(device_id):
        raise HTTPException(status_code=404, detail="Dispositivo de presencia no encontrado.")
    status = presence_manager.get_status()
    await ws_manager.broadcast("presence_state", status)
    return {"ok": True, "deleted": device_id, "status": status}


@app.post("/api/presence/simulate-arrival")
async def simulate_presence_arrival() -> dict[str, Any]:
    res = await asyncio.to_thread(presence_manager.simulate_arrival)
    await ws_manager.broadcast("presence_state", presence_manager.get_status())
    return res


@app.post("/api/presence/poll")
async def poll_presence_now() -> dict[str, Any]:
    res = await asyncio.to_thread(presence_manager.poll_once)
    status = presence_manager.get_status()
    await ws_manager.broadcast("presence_state", status)
    return {"ok": True, "poll": res, "status": status}


# =============================================================================
# Radios en vivo y Sonidos ambiente (Web Audio API + fade-out)
# =============================================================================


class RadioStationPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    url: str = Field(..., min_length=1, max_length=2048)
    favorite: bool = False
    source: str = Field(default="manual", max_length=32)
    station_uuid: str | None = Field(default=None, max_length=80)
    country_code: str = Field(default="", max_length=8)
    tags: str = Field(default="", max_length=240)
    codec: str = Field(default="", max_length=24)
    bitrate: int = Field(default=0, ge=0, le=10000)
    is_hls: bool | None = None
    favicon_url: str | None = Field(default=None, max_length=2048)
    volume_offset: float = Field(default=1.0, ge=0.3, le=1.5)


class RadioPreviewPayload(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)
    title: str = Field(default="Vista previa", max_length=120)
    is_hls: bool = False
    station_uuid: str | None = Field(default=None, max_length=80)


class RadioImportM3uPayload(BaseModel):
    text: str = Field(..., min_length=1)


class RadioStreamTestPayload(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)


class RadioPlayPayload(BaseModel):
    source_type: str = Field(..., pattern="^(ambient|radio)$")
    source_id: str = Field(..., min_length=1, max_length=64)
    volume: float | None = Field(default=None, ge=0.0, le=1.0)
    sleep_minutes: int | None = Field(default=None, ge=0, le=720)
    fade_seconds: int | None = Field(default=None, ge=5, le=600)


class RadioVolumePayload(BaseModel):
    volume: float = Field(..., ge=0.0, le=1.0)


class RadioSleepPayload(BaseModel):
    minutes: float = Field(..., ge=0.0, le=720.0)
    fade_seconds: int = Field(default=60, ge=5, le=600)


class RadioPinPayload(BaseModel):
    pinned: bool


@app.get("/api/radio/status")
def get_radio_status() -> dict[str, Any]:
    return {
        "state": radio_ambient_manager.get_state(),
        "stations": radio_ambient_manager.list_stations(),
    }


@app.post("/api/radio/stations", status_code=201)
def create_radio_station(payload: RadioStationPayload) -> dict[str, Any]:
    try:
        st = radio_ambient_manager.create_station(
            payload.name,
            payload.url,
            payload.favorite,
            source=payload.source,
            station_uuid=payload.station_uuid,
            country_code=payload.country_code,
            tags=payload.tags,
            codec=payload.codec,
            bitrate=payload.bitrate,
            is_hls=payload.is_hls,
            favicon_url=payload.favicon_url,
            volume_offset=payload.volume_offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "station": st, "stations": radio_ambient_manager.list_stations()}


@app.put("/api/radio/stations/{station_id}")
async def update_radio_station(station_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        st = radio_ambient_manager.update_station(
            station_id,
            name=payload.get("name"),
            url=payload.get("url"),
            favorite=payload.get("favorite"),
            tags=payload.get("tags"),
            codec=payload.get("codec"),
            bitrate=payload.get("bitrate"),
            is_hls=payload.get("is_hls"),
            favicon_url=payload.get("favicon_url"),
            volume_offset=payload.get("volume_offset"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not st:
        raise HTTPException(status_code=404, detail="Emisora no encontrada.")
    await ws_manager.broadcast("radio_state", radio_ambient_manager.get_state())
    return {"ok": True, "station": st, "stations": radio_ambient_manager.list_stations()}


@app.post("/api/radio/stations/{station_id}/refresh")
async def refresh_radio_station(station_id: str) -> dict[str, Any]:
    try:
        st = await radio_ambient_manager.refresh_station(station_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"ok": True, "station": st, "stations": radio_ambient_manager.list_stations()}


@app.post("/api/radio/stations/import-m3u")
def import_radio_m3u(payload: RadioImportM3uPayload) -> dict[str, Any]:
    try:
        return radio_ambient_manager.import_playlist_text(payload.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/radio/stations/export-m3u")
def export_radio_m3u() -> Response:
    m3u_text = radio_ambient_manager.export_m3u_text()
    return Response(
        content=m3u_text.encode("utf-8"),
        media_type="audio/x-mpegurl; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="sitges-home-radios.m3u"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/api/radio/browser/search")
async def search_radio_browser(
    q: str = "",
    countrycode: str = "AR",
    tag: str = "",
    codec: str = "",
    bitrate_min: int = 0,
    hidebroken: bool = True,
    order: str = "clickcount",
    limit: int = 30,
    offset: int = 0,
    include_hls: bool = True,
) -> dict[str, Any]:
    try:
        saved = radio_ambient_manager.get_saved_uuids()
        items = await radio_ambient_manager.browser.search(
            q=q,
            countrycode=countrycode,
            tag=tag,
            codec=codec,
            bitrate_min=bitrate_min,
            hidebroken=hidebroken,
            order=order,
            limit=limit,
            offset=offset,
            include_hls=include_hls,
            saved_uuids=saved,
        )
        return {"ok": True, "stations": items, "count": len(items)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Radio Browser no disponible: {exc}") from exc


@app.get("/api/radio/browser/tags")
async def get_radio_browser_tags(q: str = "", limit: int = 24) -> dict[str, Any]:
    tags = await radio_ambient_manager.browser.get_tags(q=q, limit=limit)
    return {"ok": True, "tags": tags}


@app.post("/api/radio/browser/click/{station_uuid}")
async def click_radio_browser_station(station_uuid: str) -> dict[str, Any]:
    ok = await radio_ambient_manager.browser.notify_click(station_uuid)
    return {"ok": ok}


@app.post("/api/radio/preview")
async def preview_radio_stream(payload: RadioPreviewPayload) -> dict[str, Any]:
    try:
        st = await radio_ambient_manager.play_preview(
            url=payload.url,
            title=payload.title,
            is_hls=payload.is_hls,
            station_uuid=payload.station_uuid,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "state": st}


@app.delete("/api/radio/stations/{station_id}")
def delete_radio_station(station_id: str) -> dict[str, Any]:
    if not radio_ambient_manager.delete_station(station_id):
        raise HTTPException(status_code=404, detail="Emisora no encontrada.")
    return {"ok": True, "deleted": station_id, "stations": radio_ambient_manager.list_stations()}


@app.post("/api/radio/stations/test")
async def test_radio_stream(payload: RadioStreamTestPayload) -> dict[str, Any]:
    return await radio_ambient_manager.test_stream_url(payload.url)


@app.post("/api/radio/play")
async def play_radio_or_ambient(payload: RadioPlayPayload) -> dict[str, Any]:
    try:
        if payload.source_type == "ambient":
            st = await radio_ambient_manager.play_ambient(
                payload.source_id,
                volume=payload.volume,
                sleep_minutes=payload.sleep_minutes,
                fade_seconds=payload.fade_seconds,
            )
        else:
            st = await radio_ambient_manager.play_station(
                payload.source_id,
                volume=payload.volume,
                sleep_minutes=payload.sleep_minutes,
                fade_seconds=payload.fade_seconds,
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "state": st}


@app.post("/api/radio/stop")
async def stop_radio_or_ambient() -> dict[str, Any]:
    st = await radio_ambient_manager.stop(reason="manual")
    return {"ok": True, "state": st}


@app.post("/api/radio/volume")
async def set_radio_volume(payload: RadioVolumePayload) -> dict[str, Any]:
    st = await radio_ambient_manager.set_volume(payload.volume)
    return {"ok": True, "state": st}


@app.post("/api/radio/sleep-timer")
async def set_radio_sleep_timer(payload: RadioSleepPayload) -> dict[str, Any]:
    st = await radio_ambient_manager.set_sleep_timer(payload.minutes, payload.fade_seconds)
    return {"ok": True, "state": st}


@app.patch("/api/radio/pin")
async def set_radio_pin(payload: RadioPinPayload) -> dict[str, Any]:
    radio_ambient_manager.set_pinned_on_dashboard(payload.pinned)
    st = radio_ambient_manager.get_state()
    await ws_manager.broadcast("radio_state", st)
    return {"ok": True, "state": st}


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

    _configure_runtime_logging()
    host = os.environ.get("SITGES_HOME_HOST", BRANDING.default_host)
    port = int(os.environ.get("SITGES_HOME_PORT", str(BRANDING.default_port)))
    uvicorn.run(
        app,
        host=host,
        port=port,
        reload=False,
        log_config=None,
        access_log=False,
    )

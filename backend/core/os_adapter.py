"""Cross-platform OS adapter.

Full Windows implementation in Phase 1; clean stubs prepared for Linux and macOS.
All OS-specific syscalls (audio, media keys, monitors, browser launching, keep-awake,
power state) are isolated in this module.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from backend.core.config import config_manager

logger = logging.getLogger("sitges_home.os_adapter")


@dataclass
class MonitorInfo:
    id: str
    index: int
    name: str
    x: int
    y: int
    width: int
    height: int
    is_primary: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class OSAdapter(ABC):
    platform_name: str = sys.platform

    @abstractmethod
    def get_monitors(self) -> list[MonitorInfo]:
        ...

    @abstractmethod
    def get_power_status(self) -> dict[str, Any]:
        ...

    @abstractmethod
    def set_keep_awake(
        self,
        enabled: bool,
        keep_display_on: bool = False,
        only_when_plugged_in: bool = True,
    ) -> dict[str, Any]:
        ...

    @abstractmethod
    def get_keep_awake_status(self) -> dict[str, Any]:
        ...

    @abstractmethod
    def get_volume(self) -> dict[str, Any]:
        ...

    @abstractmethod
    def set_volume(self, level: int) -> dict[str, Any]:
        ...

    @abstractmethod
    def set_mute(self, muted: bool) -> dict[str, Any]:
        ...

    @abstractmethod
    def send_media_key(self, action: str) -> dict[str, Any]:
        ...

    @abstractmethod
    def get_media_session(self) -> dict[str, Any]:
        ...

    @abstractmethod
    def seek_relative(self, seconds: int) -> dict[str, Any]:
        ...

    @abstractmethod
    def launch_app_url(
        self,
        url: str,
        fullscreen: bool = True,
        target_monitor: MonitorInfo | None = None,
        profile_name: str = "tv_app",
    ) -> dict[str, Any]:
        ...

    @abstractmethod
    def launch_default_url(self, url: str) -> dict[str, Any]:
        ...

    @abstractmethod
    def launch_executable(self, command: str, args: list[str] | None = None) -> dict[str, Any]:
        ...

    @abstractmethod
    def power_action(self, action: str) -> dict[str, Any]:
        ...


# =============================================================================
# Windows Implementation (Phase 1 - Full)
# =============================================================================

if sys.platform == "win32":
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    ES_DISPLAY_REQUIRED = 0x00000002

    INPUT_KEYBOARD = 1
    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002

    VK_MEDIA_NEXT_TRACK = 0xB0
    VK_MEDIA_PREV_TRACK = 0xB1
    VK_MEDIA_STOP = 0xB2
    VK_MEDIA_PLAY_PAUSE = 0xB3
    VK_VOLUME_MUTE = 0xAD
    VK_VOLUME_DOWN = 0xAE
    VK_VOLUME_UP = 0xAF
    VK_LEFT = 0x25
    VK_RIGHT = 0x27

    SWP_NOZORDER = 0x0004
    SWP_SHOWWINDOW = 0x0040
    MONITORINFOF_PRIMARY = 0x00000001

    ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", ctypes.wintypes.LONG),
            ("dy", ctypes.wintypes.LONG),
            ("mouseData", ctypes.wintypes.DWORD),
            ("dwFlags", ctypes.wintypes.DWORD),
            ("time", ctypes.wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.wintypes.WORD),
            ("wScan", ctypes.wintypes.WORD),
            ("dwFlags", ctypes.wintypes.DWORD),
            ("time", ctypes.wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", ctypes.wintypes.DWORD),
            ("wParamL", ctypes.wintypes.WORD),
            ("wParamH", ctypes.wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", _MOUSEINPUT),
            ("ki", _KEYBDINPUT),
            ("hi", _HARDWAREINPUT),
        ]

    class _INPUT(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.wintypes.DWORD),
            ("union", _INPUT_UNION),
        ]

    class _RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", ctypes.wintypes.DWORD),
            ("rcMonitor", _RECT),
            ("rcWork", _RECT),
            ("dwFlags", ctypes.wintypes.DWORD),
            ("szDevice", ctypes.c_wchar * 32),
        ]

    class _SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_byte),
            ("BatteryFlag", ctypes.c_byte),
            ("BatteryLifePercent", ctypes.c_byte),
            ("SystemStatusFlag", ctypes.c_byte),
            ("BatteryLifeTime", ctypes.wintypes.DWORD),
            ("BatteryFullLifeTime", ctypes.wintypes.DWORD),
        ]


class WindowsOSAdapter(OSAdapter):
    platform_name = "windows"

    def __init__(self) -> None:
        self._keep_awake_enabled = False
        self._keep_display_on = False
        self._only_when_plugged_in = True
        self._keep_awake_effective = False
        self._audio_lock = threading.Lock()

    def get_monitors(self) -> list[MonitorInfo]:
        monitors: list[MonitorInfo] = []
        user32 = ctypes.windll.user32

        MonitorEnumProc = ctypes.WINFUNCTYPE(
            ctypes.c_int,
            ctypes.wintypes.HMONITOR,
            ctypes.wintypes.HDC,
            ctypes.POINTER(_RECT),
            ctypes.wintypes.LPARAM,
        )

        def _callback(hmonitor, _hdc, _lprect, _lparam):
            info = _MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
            if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
                idx = len(monitors) + 1
                is_primary = bool(info.dwFlags & MONITORINFOF_PRIMARY)
                rect = info.rcMonitor
                width = rect.right - rect.left
                height = rect.bottom - rect.top
                dev = info.szDevice or f"DISPLAY{idx}"
                clean_id = dev.replace("\\", "").replace(".", "") or f"display_{idx}"
                label = f"Pantalla {idx} ({width}×{height})" + (" · Principal" if is_primary else " · Secundaria")
                monitors.append(
                    MonitorInfo(
                        id=clean_id,
                        index=idx,
                        name=label,
                        x=rect.left,
                        y=rect.top,
                        width=width,
                        height=height,
                        is_primary=is_primary,
                    )
                )
            return 1

        try:
            user32.EnumDisplayMonitors(0, 0, MonitorEnumProc(_callback), 0)
        except Exception:
            logger.exception("Error enumerando monitores con EnumDisplayMonitors")

        if not monitors:
            monitors.append(
                MonitorInfo(
                    id="DISPLAY1",
                    index=1,
                    name="Pantalla 1 (Principal)",
                    x=0,
                    y=0,
                    width=1920,
                    height=1080,
                    is_primary=True,
                )
            )
        return monitors

    def get_power_status(self) -> dict[str, Any]:
        status = _SYSTEM_POWER_STATUS()
        try:
            ok = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
            if ok:
                ac_online = status.ACLineStatus == 1
                has_battery = status.BatteryFlag != 128 and status.BatteryFlag != 255
                percent = None if status.BatteryLifePercent == 255 else int(status.BatteryLifePercent)
                return {
                    "ac_plugged_in": ac_online,
                    "has_battery": has_battery,
                    "battery_percent": percent,
                }
        except Exception:
            logger.exception("Error leyendo GetSystemPowerStatus")
        return {"ac_plugged_in": True, "has_battery": False, "battery_percent": None}

    def set_keep_awake(
        self,
        enabled: bool,
        keep_display_on: bool = False,
        only_when_plugged_in: bool = True,
    ) -> dict[str, Any]:
        self._keep_awake_enabled = enabled
        self._keep_display_on = keep_display_on
        self._only_when_plugged_in = only_when_plugged_in

        power = self.get_power_status()
        should_prevent_sleep = enabled and (not only_when_plugged_in or power["ac_plugged_in"])

        flags = ES_CONTINUOUS
        if should_prevent_sleep:
            flags |= ES_SYSTEM_REQUIRED
            if keep_display_on:
                flags |= ES_DISPLAY_REQUIRED

        try:
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
            self._keep_awake_effective = should_prevent_sleep
        except Exception:
            logger.exception("Error llamando SetThreadExecutionState")
            self._keep_awake_effective = False

        return self.get_keep_awake_status()

    def get_keep_awake_status(self) -> dict[str, Any]:
        power = self.get_power_status()
        return {
            "enabled": self._keep_awake_enabled,
            "effective": self._keep_awake_effective,
            "keep_display_on": self._keep_display_on,
            "only_when_plugged_in": self._only_when_plugged_in,
            "ac_plugged_in": power["ac_plugged_in"],
            "battery_percent": power["battery_percent"],
        }

    # --- Audio maestro Windows (pycaw con inicialización COM por hilo) ---
    def _with_audio_endpoint(self, fn):
        """Executes `fn(endpoint)` with proper per-thread COM lifecycle."""
        with self._audio_lock:
            import comtypes
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

            comtypes.CoInitialize()
            try:
                device = AudioUtilities.GetSpeakers()
                if device is None:
                    raise RuntimeError("No se encontró un dispositivo de salida de audio predeterminado.")

                # pycaw >= 2025 expone device.EndpointVolume directamente; soporte fallback para versiones previas
                endpoint = getattr(device, "EndpointVolume", None)
                if endpoint is None:
                    interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                    endpoint = cast(interface, POINTER(IAudioEndpointVolume))

                return fn(endpoint)
            finally:
                comtypes.CoUninitialize()

    def get_volume(self) -> dict[str, Any]:
        try:
            def _read(endpoint):
                level = round(float(endpoint.GetMasterVolumeLevelScalar()) * 100)
                muted = bool(endpoint.GetMute())
                return {"level": level, "muted": muted, "backend": "pycaw"}

            return self._with_audio_endpoint(_read)
        except Exception as exc:
            logger.exception("Error leyendo volumen del sistema con pycaw")
            return {"level": 0, "muted": False, "backend": "error", "error": str(exc)}

    def set_volume(self, level: int) -> dict[str, Any]:
        clamped = max(0, min(100, int(level)))
        scalar = clamped / 100.0
        try:
            def _write(endpoint):
                endpoint.SetMasterVolumeLevelScalar(scalar, None)
                actual_level = round(float(endpoint.GetMasterVolumeLevelScalar()) * 100)
                muted = bool(endpoint.GetMute())
                return {"level": actual_level, "muted": muted, "backend": "pycaw"}

            return self._with_audio_endpoint(_write)
        except Exception as exc:
            logger.exception("Error estableciendo volumen del sistema a %s%% con pycaw", clamped)
            raise RuntimeError(f"No se pudo ajustar el volumen del sistema: {exc}") from exc

    def set_mute(self, muted: bool) -> dict[str, Any]:
        try:
            def _mute(endpoint):
                endpoint.SetMute(1 if muted else 0, None)
                actual_level = round(float(endpoint.GetMasterVolumeLevelScalar()) * 100)
                actual_muted = bool(endpoint.GetMute())
                return {"level": actual_level, "muted": actual_muted, "backend": "pycaw"}

            return self._with_audio_endpoint(_mute)
        except Exception as exc:
            logger.exception("Error estableciendo mute=%s con pycaw", muted)
            raise RuntimeError(f"No se pudo cambiar el estado de silencio: {exc}") from exc

    def duck_other_audio_sessions(self, factor: float = 0.25) -> list[tuple[int, float]]:
        """Baja el volumen únicamente de otras sesiones de audio (excluyendo Sitges Home)."""
        saved: list[tuple[int, float]] = []
        my_pid = os.getpid()
        with self._audio_lock:
            try:
                import comtypes
                from pycaw.pycaw import AudioUtilities

                comtypes.CoInitialize()
                try:
                    for sess in AudioUtilities.GetAllSessions():
                        proc = getattr(sess, "Process", None)
                        if proc is None or proc.pid == my_pid:
                            continue
                        vol = getattr(sess, "SimpleAudioVolume", None)
                        if vol is None:
                            continue
                        cur = float(vol.GetMasterVolume())
                        if cur > factor:
                            saved.append((proc.pid, cur))
                            vol.SetMasterVolume(max(0.05, min(1.0, cur * factor)), None)
                finally:
                    comtypes.CoUninitialize()
            except Exception as exc:
                logger.debug("Per-session ducking no disponible, usando fallback maestro: %s", exc)
        return saved

    def restore_ducked_audio_sessions(self, saved: list[tuple[int, float]]) -> None:
        if not saved:
            return
        restore_map = dict(saved)
        with self._audio_lock:
            try:
                import comtypes
                from pycaw.pycaw import AudioUtilities

                comtypes.CoInitialize()
                try:
                    for sess in AudioUtilities.GetAllSessions():
                        proc = getattr(sess, "Process", None)
                        if proc is None or proc.pid not in restore_map:
                            continue
                        vol = getattr(sess, "SimpleAudioVolume", None)
                        if vol is not None:
                            vol.SetMasterVolume(restore_map[proc.pid], None)
                finally:
                    comtypes.CoUninitialize()
            except Exception as exc:
                logger.debug("Error restaurando sesiones ducked: %s", exc)

    # --- Teclas multimedia con Win32 SendInput (KEYBDINPUT + KEYEVENTF_EXTENDEDKEY) ---
    # Nota técnica (Fase 2/3): para controlar sesiones multimedia activas y seek ±10s sin
    # depender del foco de ventana, se podrá integrar Windows SMTC
    # (GlobalSystemMediaTransportControls) si hay wheels compatibles para la versión de Python.
    def _get_user32(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SendInput.argtypes = [
            ctypes.wintypes.UINT,
            ctypes.POINTER(_INPUT),
            ctypes.c_int,
        ]
        user32.SendInput.restype = ctypes.wintypes.UINT
        user32.SendMessageTimeoutW.argtypes = [
            ctypes.wintypes.HWND,
            ctypes.wintypes.UINT,
            ctypes.wintypes.WPARAM,
            ctypes.wintypes.LPARAM,
            ctypes.wintypes.UINT,
            ctypes.wintypes.UINT,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        user32.SendMessageTimeoutW.restype = ctypes.wintypes.LPARAM
        return user32

    def _send_vk(self, vk_code: int, extended: bool = True) -> dict[str, Any]:
        user32 = self._get_user32()
        down_flags = KEYEVENTF_EXTENDEDKEY if extended else 0
        up_flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if extended else 0)

        inp_down = _INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUT_UNION(
                ki=_KEYBDINPUT(
                    wVk=vk_code,
                    wScan=0,
                    dwFlags=down_flags,
                    time=0,
                    dwExtraInfo=0,
                )
            ),
        )
        inp_up = _INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUT_UNION(
                ki=_KEYBDINPUT(
                    wVk=vk_code,
                    wScan=0,
                    dwFlags=up_flags,
                    time=0,
                    dwExtraInfo=0,
                )
            ),
        )

        size = ctypes.sizeof(_INPUT)
        ctypes.set_last_error(0)
        sent_down = int(user32.SendInput(1, ctypes.byref(inp_down), size))
        err_down = ctypes.get_last_error() if sent_down < 1 else 0

        time.sleep(0.03)

        ctypes.set_last_error(0)
        sent_up = int(user32.SendInput(1, ctypes.byref(inp_up), size))
        err_up = ctypes.get_last_error() if sent_up < 1 else 0

        inserted = sent_down + sent_up
        last_error = err_down or err_up
        ok = inserted == 2

        if not ok:
            logger.error(
                "SendInput falló para vk=0x%X (sizeof_input=%s, inserted=%s/2, last_error=%s)",
                vk_code,
                size,
                inserted,
                last_error,
            )

        return {
            "ok": ok,
            "sizeof_input": size,
            "inserted": inserted,
            "expected": 2,
            "last_error": last_error,
        }

    def _send_appcommand_fallback(self, appcommand: int) -> dict[str, Any]:
        """Fallback WM_APPCOMMAND vía SendMessageTimeoutW si SendInput no logra inyectar eventos."""
        WM_APPCOMMAND = 0x0319
        SMTO_ABORTIFHUNG = 0x0002
        HWND_BROADCAST = 0xFFFF

        user32 = self._get_user32()
        target = user32.GetForegroundWindow() or user32.GetShellWindow() or HWND_BROADCAST
        result = ctypes.c_size_t(0)
        ctypes.set_last_error(0)
        sent = user32.SendMessageTimeoutW(
            target,
            WM_APPCOMMAND,
            target,
            appcommand << 16,
            SMTO_ABORTIFHUNG,
            250,
            ctypes.byref(result),
        )
        err = ctypes.get_last_error() if not sent else 0
        return {"ok": bool(sent), "method": "WM_APPCOMMAND", "last_error": err}

    # --- Windows SMTC (GlobalSystemMediaTransportControls) + fallback SendInput ---
    def _run_smtc_coro(self, coro_fn):
        """Ejecuta una corrutina WinRT SMTC en un event loop aislado y seguro para hilos."""
        import asyncio
        from concurrent.futures import ThreadPoolExecutor

        def _runner():
            loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(loop)
                return loop.run_until_complete(coro_fn())
            finally:
                loop.close()

        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(_runner).result(timeout=4.0)

    def _smtc_status_name(self, status_val: Any) -> str:
        name = getattr(status_val, "name", None)
        if name:
            return name.title()
        mapping = {0: "Closed", 1: "Opened", 2: "Changing", 3: "Stopped", 4: "Playing", 5: "Paused"}
        try:
            return mapping.get(int(status_val), "Unknown")
        except Exception:
            return "Unknown"

    def get_media_session(self) -> dict[str, Any]:
        empty = {
            "available": False,
            "active": False,
            "app_id": None,
            "title": None,
            "artist": None,
            "album": None,
            "status": "None",
            "position_seconds": None,
            "duration_seconds": None,
            "capabilities": {
                "can_play_pause": False,
                "can_next": False,
                "can_previous": False,
                "can_stop": False,
                "can_seek": False,
            },
            "sessions_count": 0,
        }
        try:
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as MediaManager,
            )
        except Exception as exc:
            empty["error"] = f"WinRT SMTC no disponible: {exc}"
            return empty

        async def _query():
            manager = await MediaManager.request_async()
            sessions = list(manager.get_sessions())
            current = manager.get_current_session() or (sessions[0] if sessions else None)
            if current is None:
                return {**empty, "available": True, "sessions_count": len(sessions)}

            playback = current.get_playback_info()
            controls = playback.controls if playback else None
            timeline = current.get_timeline_properties()

            title = artist = album = None
            try:
                props = await current.try_get_media_properties_async()
                if props:
                    title = props.title or None
                    artist = props.artist or None
                    album = props.album_title or None
            except Exception:
                pass

            pos_sec = dur_sec = None
            has_timeline = False
            if timeline is not None:
                try:
                    pos_td = timeline.position
                    end_td = timeline.end_time
                    pos_sec = round(pos_td.total_seconds(), 1) if hasattr(pos_td, "total_seconds") else round(pos_td.duration / 10_000_000, 1)
                    dur_sec = round(end_td.total_seconds(), 1) if hasattr(end_td, "total_seconds") else round(end_td.duration / 10_000_000, 1)
                    has_timeline = dur_sec is not None and dur_sec > 0
                except Exception:
                    pass

            can_play_pause = bool(
                controls
                and (
                    getattr(controls, "is_play_pause_toggle_enabled", False)
                    or getattr(controls, "is_play_enabled", False)
                    or getattr(controls, "is_pause_enabled", False)
                )
            )
            can_next = bool(controls and getattr(controls, "is_next_enabled", False))
            can_previous = bool(controls and getattr(controls, "is_previous_enabled", False))
            can_stop = bool(controls and getattr(controls, "is_stop_enabled", False))
            can_seek = bool(controls and getattr(controls, "is_playback_position_enabled", False) and has_timeline)

            return {
                "available": True,
                "active": True,
                "app_id": current.source_app_user_model_id or None,
                "title": title,
                "artist": artist,
                "album": album,
                "status": self._smtc_status_name(playback.playback_status if playback else None),
                "position_seconds": pos_sec,
                "duration_seconds": dur_sec,
                "capabilities": {
                    "can_play_pause": can_play_pause,
                    "can_next": can_next,
                    "can_previous": can_previous,
                    "can_stop": can_stop,
                    "can_seek": can_seek,
                },
                "sessions_count": len(sessions),
            }

        try:
            return self._run_smtc_coro(_query)
        except Exception as exc:
            logger.warning("Error consultando Windows SMTC: %s", exc)
            empty["error"] = str(exc)
            return empty

    def _try_smtc_action(self, action: str) -> dict[str, Any] | None:
        try:
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as MediaManager,
            )
        except Exception:
            return None

        async def _exec():
            manager = await MediaManager.request_async()
            sessions = list(manager.get_sessions())
            current = manager.get_current_session() or (sessions[0] if sessions else None)
            if current is None:
                return None

            ok = False
            if action == "play_pause":
                ok = bool(await current.try_toggle_play_pause_async())
            elif action == "play":
                ok = bool(await current.try_play_async())
            elif action == "pause":
                ok = bool(await current.try_pause_async())
            elif action == "next":
                ok = bool(await current.try_skip_next_async())
            elif action == "previous":
                ok = bool(await current.try_skip_previous_async())
            elif action == "stop":
                ok = bool(await current.try_stop_async())
            else:
                return None

            if ok:
                return {
                    "ok": True,
                    "action": action,
                    "method": "SMTC",
                    "app_id": current.source_app_user_model_id or None,
                }
            return None

        try:
            return self._run_smtc_coro(_exec)
        except Exception as exc:
            logger.debug("SMTC action '%s' falló, usando fallback SendInput: %s", action, exc)
            return None

    def seek_relative(self, seconds: int) -> dict[str, Any]:
        """Salto relativo ±N segundos usando exclusivamente Windows SMTC (nunca roba foco)."""
        try:
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as MediaManager,
            )
        except Exception as exc:
            return {
                "ok": False,
                "action": "seek_relative",
                "seconds": seconds,
                "method": "SMTC",
                "error": f"Windows SMTC no está disponible: {exc}",
            }

        async def _seek():
            manager = await MediaManager.request_async()
            sessions = list(manager.get_sessions())
            current = manager.get_current_session() or (sessions[0] if sessions else None)
            if current is None:
                return {
                    "ok": False,
                    "action": "seek_relative",
                    "seconds": seconds,
                    "method": "SMTC",
                    "error": "No hay ninguna sesión multimedia activa en Windows.",
                }

            playback = current.get_playback_info()
            controls = playback.controls if playback else None
            timeline = current.get_timeline_properties()
            can_seek = bool(controls and getattr(controls, "is_playback_position_enabled", False))
            if not can_seek or timeline is None:
                return {
                    "ok": False,
                    "action": "seek_relative",
                    "seconds": seconds,
                    "method": "SMTC",
                    "app_id": current.source_app_user_model_id or None,
                    "error": "El reproductor activo no soporta salto de tiempo (±10s) vía Windows SMTC.",
                }

            pos_td = timeline.position
            end_td = timeline.end_time
            pos_sec = pos_td.total_seconds() if hasattr(pos_td, "total_seconds") else pos_td.duration / 10_000_000
            end_sec = end_td.total_seconds() if hasattr(end_td, "total_seconds") else end_td.duration / 10_000_000
            if end_sec <= 0:
                return {
                    "ok": False,
                    "action": "seek_relative",
                    "seconds": seconds,
                    "method": "SMTC",
                    "app_id": current.source_app_user_model_id or None,
                    "error": "La sesión multimedia actual no expone línea de tiempo válida.",
                }

            target_sec = max(0.0, min(end_sec, pos_sec + float(seconds)))
            target_ticks = int(target_sec * 10_000_000)
            ok = bool(await current.try_change_playback_position_async(target_ticks))
            return {
                "ok": ok,
                "action": "seek_relative",
                "seconds": seconds,
                "method": "SMTC",
                "app_id": current.source_app_user_model_id or None,
                "position_seconds": round(target_sec, 1),
                "duration_seconds": round(end_sec, 1),
                "error": None if ok else "El reproductor rechazó el cambio de posición.",
            }

        try:
            return self._run_smtc_coro(_seek)
        except Exception as exc:
            logger.warning("Error ejecutando SMTC seek_relative(%s): %s", seconds, exc)
            return {
                "ok": False,
                "action": "seek_relative",
                "seconds": seconds,
                "method": "SMTC",
                "error": f"Error en SMTC seek: {exc}",
            }

    def send_media_key(self, action: str) -> dict[str, Any]:
        # Seek ±10s exclusivamente vía SMTC (nunca enviar flechas a la ventana de Sitges Home)
        if action == "seek_backward":
            return self.seek_relative(-10)
        if action == "seek_forward":
            return self.seek_relative(10)

        # Intentar Windows SMTC primero para acciones de transporte
        if action in ("play_pause", "play", "pause", "next", "previous", "stop"):
            smtc_res = self._try_smtc_action(action)
            if smtc_res is not None and smtc_res.get("ok"):
                return smtc_res

        global_media_map = {
            "play_pause": (VK_MEDIA_PLAY_PAUSE, 14),  # APPCOMMAND_MEDIA_PLAY_PAUSE
            "play": (VK_MEDIA_PLAY_PAUSE, 14),
            "pause": (VK_MEDIA_PLAY_PAUSE, 14),
            "next": (VK_MEDIA_NEXT_TRACK, 11),        # APPCOMMAND_MEDIA_NEXTTRACK
            "previous": (VK_MEDIA_PREV_TRACK, 12),    # APPCOMMAND_MEDIA_PREVIOUSTRACK
            "stop": (VK_MEDIA_STOP, 13),              # APPCOMMAND_MEDIA_STOP
            "mute": (VK_VOLUME_MUTE, 8),              # APPCOMMAND_VOLUME_MUTE
            "volume_up": (VK_VOLUME_UP, 10),          # APPCOMMAND_VOLUME_UP
            "volume_down": (VK_VOLUME_DOWN, 9),       # APPCOMMAND_VOLUME_DOWN
        }

        if action in global_media_map:
            vk, appcmd = global_media_map[action]
            res = self._send_vk(vk, extended=True)
            if not res["ok"]:
                fb = self._send_appcommand_fallback(appcmd)
                if fb["ok"]:
                    return {**res, **fb, "action": action}
                return {
                    **res,
                    "action": action,
                    "method": "SendInput",
                    "error": f"SendInput inyectó {res['inserted']}/2 eventos (last_error={res['last_error']})",
                }
            return {**res, "action": action, "method": "SendInput"}

        return {"ok": False, "action": action, "error": f"Acción multimedia inválida: {action}"}

    def _find_chromium_binary(self) -> str | None:
        candidates = [
            os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"), "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"), "Microsoft", "Edge", "Application", "msedge.exe"),
        ]
        for path in candidates:
            if path and os.path.exists(path):
                return path
        for exe in ("chrome", "msedge", "brave"):
            found = shutil.which(exe)
            if found:
                return found
        return None

    def _relocate_pid_window_async(self, pid: int, monitor: MonitorInfo) -> None:
        """Best-effort Win32 SetWindowPos fallback to ensure the launched app lands on the TV monitor."""

        def _worker() -> None:
            user32 = ctypes.windll.user32
            EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

            for _ in range(12):
                time.sleep(0.35)
                found_hwnds: list[int] = []

                def _cb(hwnd, _lparam):
                    if not user32.IsWindowVisible(hwnd):
                        return True
                    win_pid = ctypes.wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
                    if win_pid.value == pid:
                        found_hwnds.append(hwnd)
                    return True

                user32.EnumWindows(EnumWindowsProc(_cb), 0)
                if found_hwnds:
                    for hwnd in found_hwnds:
                        user32.SetWindowPos(
                            hwnd,
                            0,
                            monitor.x,
                            monitor.y,
                            monitor.width,
                            monitor.height,
                            SWP_NOZORDER | SWP_SHOWWINDOW,
                        )
                    return

        threading.Thread(target=_worker, daemon=True).start()

    def launch_app_url(
        self,
        url: str,
        fullscreen: bool = True,
        target_monitor: MonitorInfo | None = None,
        profile_name: str = "tv_app",
    ) -> dict[str, Any]:
        browser_bin = self._find_chromium_binary()
        if not browser_bin:
            webbrowser.open(url)
            return {
                "launched": True,
                "mode": "default_fallback",
                "url": url,
                "message": "No se encontró Chrome/Edge; abierto en el navegador predeterminado.",
            }

        profile_dir = config_manager.browser_profiles_dir / profile_name
        profile_dir.mkdir(parents=True, exist_ok=True)

        args = [
            browser_bin,
            f"--user-data-dir={profile_dir}",
            f"--app={url}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if target_monitor is not None:
            args.append(f"--window-position={target_monitor.x},{target_monitor.y}")
            args.append(f"--window-size={target_monitor.width},{target_monitor.height}")
        if fullscreen:
            args.append("--start-fullscreen")

        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if target_monitor is not None:
            self._relocate_pid_window_async(proc.pid, target_monitor)

        return {
            "launched": True,
            "mode": "app",
            "pid": proc.pid,
            "browser": Path(browser_bin).name,
            "url": url,
            "fullscreen": fullscreen,
            "monitor": target_monitor.to_dict() if target_monitor else None,
        }

    def launch_default_url(self, url: str) -> dict[str, Any]:
        webbrowser.open(url)
        return {"launched": True, "mode": "default", "url": url}

    def launch_executable(self, command: str, args: list[str] | None = None) -> dict[str, Any]:
        cmd = [command] + (args or [])
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"launched": True, "mode": "exec", "pid": proc.pid, "command": command}

    def power_action(self, action: str) -> dict[str, Any]:
        if action == "sleep":
            ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
            return {"ok": True, "action": "sleep"}
        if action == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "5"])
            return {"ok": True, "action": "shutdown", "delay_seconds": 5}
        if action == "cancel_shutdown":
            subprocess.Popen(["shutdown", "/a"])
            return {"ok": True, "action": "cancel_shutdown"}
        return {"ok": False, "error": f"Acción de energía no soportada: {action}"}


# =============================================================================
# Stubs for Linux and macOS (prepared for future phases)
# =============================================================================


class PosixStubOSAdapter(OSAdapter):
    platform_name = sys.platform

    def __init__(self) -> None:
        self._keep_awake_enabled = False
        self._volume = 50
        self._muted = False

    def get_monitors(self) -> list[MonitorInfo]:
        return [
            MonitorInfo(
                id="DISPLAY1",
                index=1,
                name="Pantalla principal (stub)",
                x=0,
                y=0,
                width=1920,
                height=1080,
                is_primary=True,
            )
        ]

    def get_power_status(self) -> dict[str, Any]:
        return {"ac_plugged_in": True, "has_battery": False, "battery_percent": None}

    def set_keep_awake(
        self,
        enabled: bool,
        keep_display_on: bool = False,
        only_when_plugged_in: bool = True,
    ) -> dict[str, Any]:
        self._keep_awake_enabled = enabled
        return {
            "enabled": enabled,
            "effective": enabled,
            "keep_display_on": keep_display_on,
            "only_when_plugged_in": only_when_plugged_in,
            "ac_plugged_in": True,
            "battery_percent": None,
        }

    def get_keep_awake_status(self) -> dict[str, Any]:
        return {
            "enabled": self._keep_awake_enabled,
            "effective": self._keep_awake_enabled,
            "keep_display_on": False,
            "only_when_plugged_in": True,
            "ac_plugged_in": True,
            "battery_percent": None,
        }

    def get_volume(self) -> dict[str, Any]:
        return {"level": self._volume, "muted": self._muted, "backend": "stub"}

    def set_volume(self, level: int) -> dict[str, Any]:
        self._volume = max(0, min(100, int(level)))
        return {"level": self._volume, "muted": self._muted, "backend": "stub"}

    def set_mute(self, muted: bool) -> dict[str, Any]:
        self._muted = muted
        return {"level": self._volume, "muted": self._muted, "backend": "stub"}

    def send_media_key(self, action: str) -> dict[str, Any]:
        return {"ok": True, "action": action, "method": "stub"}

    def get_media_session(self) -> dict[str, Any]:
        return {
            "available": False,
            "active": False,
            "app_id": None,
            "title": None,
            "artist": None,
            "album": None,
            "status": "None",
            "position_seconds": None,
            "duration_seconds": None,
            "capabilities": {
                "can_play_pause": False,
                "can_next": False,
                "can_previous": False,
                "can_stop": False,
                "can_seek": False,
            },
            "sessions_count": 0,
        }

    def seek_relative(self, seconds: int) -> dict[str, Any]:
        return {"ok": False, "action": "seek_relative", "seconds": seconds, "method": "stub", "error": "Stub POSIX"}

    def launch_app_url(
        self,
        url: str,
        fullscreen: bool = True,
        target_monitor: MonitorInfo | None = None,
        profile_name: str = "tv_app",
    ) -> dict[str, Any]:
        webbrowser.open(url)
        return {"launched": True, "mode": "stub", "url": url}

    def launch_default_url(self, url: str) -> dict[str, Any]:
        webbrowser.open(url)
        return {"launched": True, "mode": "default", "url": url}

    def launch_executable(self, command: str, args: list[str] | None = None) -> dict[str, Any]:
        proc = subprocess.Popen([command] + (args or []))
        return {"launched": True, "mode": "exec", "pid": proc.pid, "command": command}

    def power_action(self, action: str) -> dict[str, Any]:
        return {"ok": False, "error": f"Stub {self.platform_name}: acción '{action}' pendiente"}


def create_os_adapter() -> OSAdapter:
    if sys.platform == "win32":
        return WindowsOSAdapter()
    return PosixStubOSAdapter()


os_adapter: OSAdapter = create_os_adapter()

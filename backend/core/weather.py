"""Real weather service using Open-Meteo (no API key required) with 20-minute memory cache
and Windows network info helper (Wi-Fi SSID / Ethernet via netsh with CREATE_NO_WINDOW).
"""

from __future__ import annotations

import logging
import re
import socket
import subprocess
import sys
import threading
import time
from typing import Any

import httpx

from backend.core.config import config_manager

logger = logging.getLogger("sitges_home.weather")

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_CACHE_TTL_S = 20 * 60  # 20 minutos
NET_CACHE_TTL_S = 15.0  # 15 segundos


def map_wmo_code(code: int | None, is_day: bool = True) -> tuple[str, str]:
    """Mapea códigos WMO de Open-Meteo a (descripción corta en español, clave de ícono Lucide)."""
    if code is None:
        return ("Sin datos", "cloud")
    if code == 0:
        return ("Despejado", "sun" if is_day else "moon")
    if code == 1:
        return ("Mayormente despejado", "sun" if is_day else "moon")
    if code == 2:
        return ("Parcialmente nublado", "cloud-sun" if is_day else "cloud-moon")
    if code == 3:
        return ("Nublado", "cloud")
    if code in (45, 48):
        return ("Niebla", "cloud-fog")
    if code in (51, 53, 55, 56, 57):
        return ("Llovizna", "cloud-drizzle")
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return ("Lluvia", "cloud-rain")
    if code in (71, 73, 75, 77, 85, 86):
        return ("Nieve", "snowflake")
    if code in (95, 96, 99):
        return ("Tormenta", "cloud-lightning")
    return ("Nublado", "cloud")


class WeatherService:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cache: dict[str, Any] | None = None
        self._cache_key: tuple[float, float, str] | None = None
        self._cache_expires_at: float = 0.0

    def invalidate_cache(self) -> None:
        with self._lock:
            self._cache = None
            self._cache_key = None
            self._cache_expires_at = 0.0

    def get_weather(self, force_refresh: bool = False) -> dict[str, Any]:
        loc = config_manager.get_section("location")
        lat = loc.get("latitude")
        lon = loc.get("longitude")
        tz = str(loc.get("timezone") or "America/Argentina/Buenos_Aires").strip()
        city = str(loc.get("city_name") or "").strip()

        if lat is None or lon is None:
            return {
                "available": False,
                "reason": "missing_location",
                "message": "Configurá latitud y longitud en Ajustes → Ubicación local.",
            }

        lat_f = float(lat)
        lon_f = float(lon)
        key = (round(lat_f, 4), round(lon_f, 4), tz)

        with self._lock:
            if (
                not force_refresh
                and self._cache is not None
                and self._cache_key == key
                and time.monotonic() < self._cache_expires_at
            ):
                return dict(self._cache)

        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.get(
                    OPEN_METEO_URL,
                    params={
                        "latitude": lat_f,
                        "longitude": lon_f,
                        "timezone": tz,
                        "current": "temperature_2m,apparent_temperature,weather_code,is_day,relative_humidity_2m,wind_speed_10m",
                        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                        "forecast_days": 2,
                    },
                )
                resp.raise_for_status()
                raw = resp.json()

            cur = raw.get("current") or {}
            daily = raw.get("daily") or {}

            is_day = bool(cur.get("is_day", 1))
            wcode = int(cur.get("weather_code")) if cur.get("weather_code") is not None else None
            cond_text, icon_key = map_wmo_code(wcode, is_day=is_day)

            d_dates = daily.get("time") or []
            d_max = daily.get("temperature_2m_max") or []
            d_min = daily.get("temperature_2m_min") or []
            d_precip = daily.get("precipitation_probability_max") or []
            d_codes = daily.get("weather_code") or []

            def _day_block(idx: int) -> dict[str, Any] | None:
                if idx >= len(d_max) or idx >= len(d_min):
                    return None
                dc = int(d_codes[idx]) if idx < len(d_codes) and d_codes[idx] is not None else None
                d_label, d_icon = map_wmo_code(dc, is_day=True)
                return {
                    "date": d_dates[idx] if idx < len(d_dates) else None,
                    "temp_max": round(float(d_max[idx]), 1) if d_max[idx] is not None else None,
                    "temp_min": round(float(d_min[idx]), 1) if d_min[idx] is not None else None,
                    "precipitation_probability_max": (
                        int(d_precip[idx]) if idx < len(d_precip) and d_precip[idx] is not None else None
                    ),
                    "weather_code": dc,
                    "condition": d_label,
                    "icon": d_icon,
                }

            result = {
                "available": True,
                "city_name": city or None,
                "latitude": lat_f,
                "longitude": lon_f,
                "timezone": tz,
                "current": {
                    "temperature": round(float(cur["temperature_2m"]), 1) if cur.get("temperature_2m") is not None else None,
                    "apparent_temperature": (
                        round(float(cur["apparent_temperature"]), 1)
                        if cur.get("apparent_temperature") is not None
                        else None
                    ),
                    "humidity": int(cur["relative_humidity_2m"]) if cur.get("relative_humidity_2m") is not None else None,
                    "wind_speed": round(float(cur["wind_speed_10m"]), 1) if cur.get("wind_speed_10m") is not None else None,
                    "weather_code": wcode,
                    "is_day": is_day,
                    "condition": cond_text,
                    "icon": icon_key,
                },
                "today": _day_block(0),
                "tomorrow": _day_block(1),
                "fetched_at": time.time(),
            }
            with self._lock:
                self._cache = result
                self._cache_key = key
                self._cache_expires_at = time.monotonic() + WEATHER_CACHE_TTL_S
            return dict(result)
        except Exception as exc:
            logger.warning("No se pudo obtener clima Open-Meteo: %s", exc)
            return {
                "available": False,
                "reason": "fetch_error",
                "message": "Sin conexión con el servicio de clima.",
            }

    def build_voice_weather_context(self) -> str | None:
        """Devuelve un resumen compacto del clima real cacheado para inyectar en Capa 2."""
        w = self.get_weather()
        if not w.get("available"):
            return None
        cur = w.get("current") or {}
        today = w.get("today") or {}
        tomorrow = w.get("tomorrow") or {}
        loc_desc = w.get("city_name") or f"lat {w.get('latitude')}, lon {w.get('longitude')}"
        parts = [
            f"Datos reales de clima (Open-Meteo) para la ubicación configurada ({loc_desc}): "
            f"Ahora {cur.get('temperature')}°C ({cur.get('condition')}, sensación {cur.get('apparent_temperature')}°C, "
            f"humedad {cur.get('humidity')}%, viento {cur.get('wind_speed')} km/h)."
        ]
        if today:
            parts.append(
                f"Hoy: máx {today.get('temp_max')}°C, mín {today.get('temp_min')}°C, "
                f"probabilidad de lluvia {today.get('precipitation_probability_max')}% ({today.get('condition')})."
            )
        if tomorrow:
            parts.append(
                f"Mañana: máx {tomorrow.get('temp_max')}°C, mín {tomorrow.get('temp_min')}°C, "
                f"probabilidad de lluvia {tomorrow.get('precipitation_probability_max')}% ({tomorrow.get('condition')})."
            )
        parts.append(
            "Si el usuario pregunta por otra ciudad distinta a la configurada, aclará honestamente que solo tenés datos reales de la ubicación configurada."
        )
        return " ".join(parts)


def parse_netsh_wlan_output(text: str) -> dict[str, Any]:
    """Parsea salida de `netsh wlan show interfaces` en inglés o español ignorando BSSID."""
    connected = False
    ssid: str | None = None

    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if ":" not in line:
            continue
        key, val = [part.strip() for part in line.split(":", 1)]
        key_low = key.lower()
        val_low = val.lower()

        if key_low in ("state", "estado"):
            if val_low in ("connected", "conectado"):
                connected = True
            elif val_low in ("disconnected", "desconectado"):
                connected = False
        elif key_low == "ssid":
            # Ignorar BSSID estrictamente (key_low == "ssid" nunca matchea "bssid")
            if val:
                ssid = val

    return {"connected": connected, "ssid": ssid if connected else None}


def _decode_windows_cmd_bytes(raw: bytes) -> str:
    for enc in ("utf-8", "cp850", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def detect_primary_lan_ip() -> str | None:
    """Devuelve la IPv4 LAN real del equipo priorizando interfaces físicas (descarta 127.x y 169.254.x)."""
    # 1. Reutilizar detector inteligente de interfaces LAN (prioriza Wi-Fi/Ethernet real sobre Docker/WSL/Hyper-V/VPN)
    try:
        from backend.core.mobile_remote import detect_lan_ips

        candidates = detect_lan_ips()
        for ip in candidates:
            if ip and not ip.startswith(("127.", "169.254.")):
                return ip
    except Exception:
        pass

    # 2. Fallback por ruta por defecto (UDP connect sin enviar paquetes)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith(("127.", "169.254.")):
                return ip
        finally:
            s.close()
    except Exception:
        pass
    return None


class NetworkInfoService:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cache: dict[str, Any] | None = None
        self._expires_at: float = 0.0

    def _has_default_route(self) -> bool:
        return detect_primary_lan_ip() is not None

    def get_network_info(self, force_refresh: bool = False) -> dict[str, Any]:
        with self._lock:
            if not force_refresh and self._cache is not None and time.monotonic() < self._expires_at:
                return dict(self._cache)

        local_ip = detect_primary_lan_ip()
        online = local_ip is not None
        remote_port = int(config_manager.get_section("remote").get("port", 8766) or 8766)
        if not online:
            info = {"online": False, "net_type": "offline", "ssid": None, "ip": None, "remote_port": remote_port}
        elif sys.platform == "win32":
            info = self._probe_windows_network()
            info["ip"] = local_ip
            info["remote_port"] = remote_port
        else:
            info = {"online": True, "net_type": "unknown", "ssid": None, "ip": local_ip, "remote_port": remote_port}

        with self._lock:
            self._cache = info
            self._expires_at = time.monotonic() + NET_CACHE_TTL_S
        return dict(info)

    def _probe_windows_network(self) -> dict[str, Any]:
        try:
            proc = subprocess.run(
                ["netsh", "wlan", "show", "interfaces"],
                capture_output=True,
                timeout=2.0,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            text = _decode_windows_cmd_bytes(proc.stdout or b"")
            parsed = parse_netsh_wlan_output(text)
            if parsed["connected"]:
                return {"online": True, "net_type": "wifi", "ssid": parsed["ssid"]}
            return {"online": True, "net_type": "ethernet", "ssid": None}
        except Exception:
            return {"online": True, "net_type": "unknown", "ssid": None}


weather_service = WeatherService()
network_info_service = NetworkInfoService()

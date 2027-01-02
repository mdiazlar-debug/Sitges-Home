"""Automatic Wi-Fi presence detection (LAN ping + ARP, CREATE_NO_WINDOW) and welcome greeting."""

from __future__ import annotations

import logging
import re
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Callable

from backend.core.config import config_manager

logger = logging.getLogger("sitges_home.presence")

_MAC_RE = re.compile(r"([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}")
_IP_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")

DEFAULT_PRESENCE_CONFIG: dict[str, Any] = {
    "enabled": False,
    "poll_interval_seconds": 45,
    "away_after_minutes": 12,
    "present_hits_required": 2,
    "startup_grace_seconds": 60,
    "greeting_enabled": True,
    "greeting_text": "Hola, bienvenido a casa",
    "greeting_include_time": True,
    "greeting_include_weather": True,
    "greeting_check_devices": [],
    "quiet_hours_enabled": True,
    "quiet_start_hhmm": "23:00",
    "quiet_end_hhmm": "08:00",
    "greeting_cooldown_minutes": 120,
    "arrive_action": {"type": "none", "only_at_night": False},
    "leave_action": {"type": "none"},
}


def normalize_mac(raw: str | None) -> str:
    if not raw:
        return ""
    cleaned = re.sub(r"[^0-9a-fA-F]", "", str(raw)).lower()
    if len(cleaned) != 12:
        return ""
    return ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))


def is_in_hhmm_window(now_hhmm: str, start_hhmm: str, end_hhmm: str) -> bool:
    """Devuelve True si now_hhmm cae dentro de [start_hhmm, end_hhmm], soportando cruce de medianoche."""
    def _to_min(s: str) -> int:
        hh, mm = [int(x) for x in s.strip().split(":", 1)]
        return hh * 60 + mm

    try:
        now_m = _to_min(now_hhmm)
        s_m = _to_min(start_hhmm)
        e_m = _to_min(end_hhmm)
    except Exception:
        return False

    if s_m == e_m:
        return True
    if s_m < e_m:
        return s_m <= now_m < e_m
    return now_m >= s_m or now_m < e_m


def ping_host_lan(ip: str, timeout_ms: int = 600) -> bool:
    """Ejecuta ping rápido sin abrir ventana CMD en Windows (CREATE_NO_WINDOW)."""
    clean_ip = str(ip or "").strip()
    if not clean_ip:
        return False
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        cmd = (
            ["ping", "-n", "1", "-w", str(timeout_ms), clean_ip]
            if sys.platform == "win32"
            else ["ping", "-c", "1", "-W", "1", clean_ip]
        )
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=2.5,
            creationflags=flags,
            errors="replace",
        )
        return proc.returncode == 0
    except Exception:
        return False


def read_arp_table() -> dict[str, str]:
    """Lee tabla ARP local (`arp -a`) con CREATE_NO_WINDOW; devuelve {ip: mac_normalizada}."""
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        proc = subprocess.run(
            ["arp", "-a"],
            capture_output=True,
            text=True,
            timeout=2.5,
            creationflags=flags,
            errors="replace",
        )
        mapping: dict[str, str] = {}
        for line in proc.stdout.splitlines():
            ip_m = _IP_RE.search(line)
            mac_m = _MAC_RE.search(line)
            if ip_m and mac_m:
                mac = normalize_mac(mac_m.group(0))
                if mac and mac != "ff:ff:ff:ff:ff:ff":
                    mapping[ip_m.group(1)] = mac
        return mapping
    except Exception:
        return {}


class PresenceManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._started_at: float = time.time()
        self._initialized: bool = False
        self._was_home: bool | None = None
        self._last_greeting_at: float = 0.0
        self._last_transition: str | None = None
        self._tts_callback: Callable[[str], None] | None = None
        self._event_callback: Callable[[str, dict[str, Any]], None] | None = None
        self._ensure_schema()

    def set_callbacks(
        self,
        tts_callback: Callable[[str], None] | None = None,
        event_callback: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self._tts_callback = tts_callback
        self._event_callback = event_callback

    def set_tts_callback(self, cb: Callable[[str], None] | None) -> None:
        self._tts_callback = cb

    def poll_once(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.evaluate_poll(*args, **kwargs)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(config_manager.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS presence_devices (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        ip TEXT NOT NULL DEFAULT '',
                        mac TEXT NOT NULL DEFAULT '',
                        enabled INTEGER NOT NULL DEFAULT 1,
                        is_present INTEGER NOT NULL DEFAULT 0,
                        consecutive_hits INTEGER NOT NULL DEFAULT 0,
                        last_seen_at REAL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    def get_config(self) -> dict[str, Any]:
        saved = config_manager.get_section("presence")
        merged = dict(DEFAULT_PRESENCE_CONFIG)
        if isinstance(saved, dict):
            merged.update(saved)
        return merged

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        cur = self.get_config()
        for k, v in updates.items():
            if k in DEFAULT_PRESENCE_CONFIG:
                cur[k] = v
        cur["poll_interval_seconds"] = max(30, min(300, int(cur.get("poll_interval_seconds", 45))))
        cur["away_after_minutes"] = max(1, min(180, int(cur.get("away_after_minutes", 12))))
        cur["present_hits_required"] = max(1, min(5, int(cur.get("present_hits_required", 2))))
        cur["greeting_cooldown_minutes"] = max(1, min(1440, int(cur.get("greeting_cooldown_minutes", 120))))
        config_manager.update_section("presence", cur)
        return cur

    def list_devices(self) -> list[dict[str, Any]]:
        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute("SELECT * FROM presence_devices ORDER BY created_at ASC").fetchall()
            finally:
                conn.close()
        out = []
        for r in rows:
            ts = r["last_seen_at"]
            out.append(
                {
                    "id": str(r["id"]),
                    "name": str(r["name"]),
                    "ip": str(r["ip"] or ""),
                    "mac": str(r["mac"] or ""),
                    "enabled": bool(r["enabled"]),
                    "is_present": bool(r["is_present"]),
                    "consecutive_hits": int(r["consecutive_hits"] or 0),
                    "last_seen_at": datetime.fromtimestamp(float(ts)).isoformat(timespec="seconds") if ts else None,
                    "last_seen_ts": float(ts) if ts else None,
                }
            )
        return out

    def create_device(self, name: str, ip: str = "", mac: str = "", enabled: bool = True) -> dict[str, Any]:
        clean_name = str(name or "").strip()[:60]
        clean_ip = str(ip or "").strip()[:48]
        clean_mac = normalize_mac(mac)
        if not clean_name:
            raise ValueError("El nombre del teléfono es obligatorio.")
        if not clean_ip and not clean_mac:
            raise ValueError("Ingresá al menos una IP local o una dirección MAC.")
        dev_id = uuid.uuid4().hex[:10]
        now_iso = datetime.now().isoformat(timespec="seconds")
        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    """
                    INSERT INTO presence_devices (id, name, ip, mac, enabled, is_present, consecutive_hits, last_seen_at, created_at)
                    VALUES (?, ?, ?, ?, ?, 0, 0, NULL, ?)
                    """,
                    (dev_id, clean_name, clean_ip, clean_mac, 1 if enabled else 0, now_iso),
                )
                conn.commit()
            finally:
                conn.close()
        return next(d for d in self.list_devices() if d["id"] == dev_id)

    add_device = create_device

    def update_device(self, dev_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        self._ensure_schema()
        devs = self.list_devices()
        cur = next((d for d in devs if d["id"] == dev_id), None)
        if cur is None:
            return None
        name = str(updates.get("name", cur["name"])).strip()[:60] or cur["name"]
        ip = str(updates.get("ip", cur["ip"])).strip()[:48]
        mac = normalize_mac(updates["mac"]) if "mac" in updates else cur["mac"]
        enabled = bool(updates.get("enabled", cur["enabled"]))
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    "UPDATE presence_devices SET name=?, ip=?, mac=?, enabled=? WHERE id=?",
                    (name, ip, mac, 1 if enabled else 0, dev_id),
                )
                conn.commit()
            finally:
                conn.close()
        return next((d for d in self.list_devices() if d["id"] == dev_id), None)

    def delete_device(self, dev_id: str) -> bool:
        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                cur = conn.execute("DELETE FROM presence_devices WHERE id = ?", (dev_id,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def is_home(self) -> bool:
        devs = [d for d in self.list_devices() if d["enabled"]]
        if not devs:
            return True  # Si no hay dispositivos de presencia configurados, no bloquear reglas
        return any(d["is_present"] for d in devs)

    def get_status(self) -> dict[str, Any]:
        devs = self.list_devices()
        enabled_devs = [d for d in devs if d["enabled"]]
        any_home = any(d["is_present"] for d in enabled_devs)
        last_seen_ts = max((d["last_seen_ts"] or 0.0 for d in enabled_devs), default=0.0)
        return {
            "home": any_home,
            "state": "home" if any_home else ("away" if enabled_devs else "unknown"),
            "state_label": "En casa" if any_home else ("Ausente" if enabled_devs else "Sin dispositivos"),
            "last_seen_at": (
                datetime.fromtimestamp(last_seen_ts).isoformat(timespec="seconds")
                if last_seen_ts > 0
                else None
            ),
            "last_transition": self._last_transition,
            "last_transition_at": self._last_transition,
            "last_greeting_at": (
                datetime.fromtimestamp(self._last_greeting_at).isoformat(timespec="seconds")
                if self._last_greeting_at > 0
                else None
            ),
            "startup_stabilized": self._initialized,
            "devices": [
                {**d, "present": bool(d.get("is_present"))} for d in devs
            ],
            "config": self.get_config(),
        }

    def _is_night_now(self) -> bool:
        try:
            from backend.core.scheduler import automation_manager

            solar = automation_manager.get_local_sun_times()
            if solar.get("configured") and solar.get("sunrise_hhmm") and solar.get("sunset_hhmm"):
                now_hhmm = datetime.now().strftime("%H:%M")
                return is_in_hhmm_window(now_hhmm, str(solar["sunset_hhmm"]), str(solar["sunrise_hhmm"]))
        except Exception:
            pass
        h = datetime.now().hour
        return h >= 20 or h < 7

    def build_greeting_message(self, cfg: dict[str, Any] | None = None) -> str:
        c = cfg or self.get_config()
        parts: list[str] = [str(c.get("greeting_text") or "Hola, bienvenido a casa").strip().rstrip(".") + "."]

        if c.get("greeting_include_time", True):
            parts.append(f"Son las {datetime.now().strftime('%H:%M')}.")

        if c.get("greeting_include_weather", True):
            try:
                from backend.core.weather import weather_service

                w = weather_service.get_weather(force_refresh=False)
                if w.get("available") and isinstance(w.get("current"), dict):
                    cur = w["current"]
                    temp = cur.get("temperature")
                    cond = cur.get("condition")
                    if temp is not None:
                        parts.append(f"Hace {temp} grados, {str(cond or '').lower()}.")
            except Exception:
                pass

        check_ids = set(c.get("greeting_check_devices") or [])
        if check_ids:
            try:
                from backend.fixtures.tuya_lan.fixture import _load_devices

                left_on = [
                    str(d.get("name"))
                    for d in _load_devices()
                    if d.get("id") in check_ids and d.get("is_on") is True
                ]
                if left_on:
                    parts.append(f"Aviso: quedó encendido {', '.join(left_on)}.")
            except Exception:
                pass

        return " ".join(p for p in parts if p)

    def _run_configured_action(self, action: dict[str, Any], label: str) -> dict[str, Any]:
        if not isinstance(action, dict):
            return {"ok": True, "skipped": True}
        atype = str(action.get("type") or "none")
        if atype == "none":
            return {"ok": True, "skipped": True}
        if action.get("only_at_night") and not self._is_night_now():
            logger.info("[presence] %s omitida (solo de noche).", label)
            return {"ok": True, "skipped": True, "reason": "not_night"}

        if atype == "scene":
            scene_id = str(action.get("scene_id") or "")
            if not scene_id:
                return {"ok": False, "error": "Escena no configurada."}
            from backend.core.scheduler import automation_manager

            res = automation_manager.run_scene(scene_id, source=f"presence:{label}")
            if not res.get("ok"):
                logger.warning("[presence] escena '%s' omitida en %s: %s", scene_id, label, res.get("error"))
            return res

        if atype == "device":
            prov = str(action.get("provider") or "tuya_lan")
            dev_id = str(action.get("device_id") or "")
            on = bool(action.get("on", True))
            if not dev_id:
                return {"ok": False, "error": "Dispositivo no configurado."}
            try:
                if prov == "tuya_lan":
                    from backend.fixtures.tuya_lan.fixture import set_tuya_power

                    return set_tuya_power(dev_id, on)
                if prov == "sonoff_lan":
                    from backend.fixtures.sonoff_lan.fixture import set_sonoff_power

                    return set_sonoff_power(dev_id, on)
            except Exception as exc:
                logger.warning("[presence] error accionando dispositivo '%s': %s", dev_id, exc)
                return {"ok": False, "error": str(exc)}
        return {"ok": False, "error": f"Acción no soportada: {atype}"}

    def _trigger_arrival(
        self,
        now_ts: float,
        now_hhmm: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        cfg = self.get_config()
        hhmm = now_hhmm or datetime.now().strftime("%H:%M")
        greeting_spoken: str | None = None
        greeting_skipped_reason: str | None = None

        if cfg.get("greeting_enabled", True):
            in_quiet = bool(cfg.get("quiet_hours_enabled", True)) and is_in_hhmm_window(
                hhmm,
                str(cfg.get("quiet_start_hhmm") or "23:00"),
                str(cfg.get("quiet_end_hhmm") or "08:00"),
            )
            cooldown_s = int(cfg.get("greeting_cooldown_minutes", 120)) * 60
            in_cooldown = (now_ts - self._last_greeting_at) < cooldown_s if self._last_greeting_at > 0 else False

            if not force and in_quiet:
                greeting_skipped_reason = "quiet_hours"
                logger.info("[presence] saludo omitido por horario silencioso (%s).", hhmm)
            elif not force and in_cooldown:
                greeting_skipped_reason = "cooldown"
                logger.info("[presence] saludo omitido por cooldown activo.")
            else:
                greeting_spoken = self.build_greeting_message(cfg)
                self._last_greeting_at = now_ts
                logger.info("[presence] saludo de llegada disparado: %r", greeting_spoken)
                if self._tts_callback:
                    try:
                        self._tts_callback(greeting_spoken)
                    except Exception as exc:
                        logger.warning("[presence] error reproduciendo saludo TTS: %s", exc)

        action_res = self._run_configured_action(cfg.get("arrive_action") or {}, "arrive")
        return {
            "ok": True,
            "greeting_spoken": greeting_spoken,
            "greeting_skipped_reason": greeting_skipped_reason,
            "action_result": action_res,
        }

    def simulate_arrival(self) -> dict[str, Any]:
        res = self._trigger_arrival(now_ts=time.time(), force=True)
        res["greeting"] = res.get("greeting_spoken")
        res["spoke"] = bool(res.get("greeting_spoken"))
        return res

    def evaluate_poll(
        self,
        ping_fn: Callable[[str], bool] | None = None,
        arp_fn: Callable[[], dict[str, str]] | None = None,
        now_ts: float | None = None,
        now_hhmm: str | None = None,
    ) -> dict[str, Any]:
        cfg = self.get_config()
        if not cfg.get("enabled", False):
            return {"ok": True, "skipped": True, "reason": "disabled"}

        devs = [d for d in self.list_devices() if d["enabled"]]
        if not devs:
            return {"ok": True, "skipped": True, "reason": "no_devices"}

        now = float(now_ts if now_ts is not None else time.time())
        do_ping = ping_fn or ping_host_lan
        do_arp = arp_fn or read_arp_table
        arp_map = do_arp()
        arp_macs = set(arp_map.values())

        hits_needed = max(1, int(cfg.get("present_hits_required", 2)))
        away_after_s = max(60, int(cfg.get("away_after_minutes", 12)) * 60)
        grace_s = max(0, int(cfg.get("startup_grace_seconds", 60)))

        with self._lock:
            conn = self._conn()
            try:
                for d in devs:
                    ip = d["ip"]
                    mac = d["mac"]
                    detected = False
                    if ip and do_ping(ip):
                        detected = True
                    elif mac and mac in arp_macs:
                        detected = True

                    is_present = bool(d["is_present"])
                    hits = int(d["consecutive_hits"])
                    last_seen = d["last_seen_ts"]

                    if detected:
                        hits += 1
                        last_seen = now
                        if hits >= hits_needed:
                            is_present = True
                    else:
                        hits = 0
                        if is_present:
                            if last_seen is None or (now - last_seen) >= away_after_s:
                                is_present = False

                    conn.execute(
                        "UPDATE presence_devices SET is_present=?, consecutive_hits=?, last_seen_at=? WHERE id=?",
                        (1 if is_present else 0, hits, last_seen, d["id"]),
                    )
                conn.commit()
            finally:
                conn.close()

        refreshed = [d for d in self.list_devices() if d["enabled"]]
        any_home = any(d["is_present"] for d in refreshed)

        # Arranque limpio: durante la estabilización inicial NO disparar saludos ni acciones
        if not self._initialized or (now - self._started_at) < grace_s:
            self._was_home = any_home
            if (now - self._started_at) >= grace_s:
                self._initialized = True
            return {"ok": True, "home": any_home, "transition": None, "stabilizing": True}

        prev = self._was_home
        self._was_home = any_home
        transition = None
        outcome: dict[str, Any] = {}

        if prev is False and any_home is True:
            transition = "arrived"
            self._last_transition = f"Llegada · {datetime.fromtimestamp(now).strftime('%H:%M')}"
            logger.info("[presence] transición Ausente -> Presente")
            outcome = self._trigger_arrival(now_ts=now, now_hhmm=now_hhmm, force=False)
        elif prev is True and any_home is False:
            transition = "left"
            self._last_transition = f"Salida · {datetime.fromtimestamp(now).strftime('%H:%M')}"
            logger.info("[presence] transición Presente -> Ausente")
            outcome = {"action_result": self._run_configured_action(cfg.get("leave_action") or {}, "leave")}

        if transition and self._event_callback:
            try:
                self._event_callback("presence_state", self.get_status())
            except Exception:
                pass

        return {"ok": True, "home": any_home, "transition": transition, **outcome}


presence_manager = PresenceManager()

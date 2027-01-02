"""Scenes, Schedules (fixed + sunrise/sunset via astral), and Timers persisted in SQLite (hub.db)."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from astral import LocationInfo
from astral.sun import sun

from backend.core.config import config_manager
from backend.core.os_adapter import os_adapter

logger = logging.getLogger("sitges_home.scheduler")

TEMPLATE_SCENES: list[dict[str, Any]] = [
    {
        "id": "tpl_modo_cine",
        "name": "Modo Cine",
        "icon": "clapperboard",
        "accent": "#0EA5E9",
        "aliases": ["modo cine", "cine", "pelicula"],
        "steps": [
            {"type": "keep_awake", "params": {"enabled": True}, "delay_seconds": 0},
            {"type": "pc_volume", "params": {"level": 65}, "delay_seconds": 0},
        ],
        "announcement": "Modo cine activado.",
        "enabled": False,
        "is_template": True,
    },
    {
        "id": "tpl_buenas_noches",
        "name": "Buenas Noches",
        "icon": "moon",
        "accent": "#8B5CF6",
        "aliases": ["buenas noches", "modo noche", "a dormir"],
        "steps": [
            {"type": "media_action", "params": {"action": "stop"}, "delay_seconds": 0},
            {"type": "keep_awake", "params": {"enabled": False}, "delay_seconds": 0},
        ],
        "announcement": "Buenas noches. Todo listo para descansar.",
        "enabled": False,
        "is_template": True,
    },
]


def compute_sun_times(
    latitude: float,
    longitude: float,
    timezone_name: str = "America/Argentina/Buenos_Aires",
    target_date: date | None = None,
) -> dict[str, Any]:
    tz = ZoneInfo(timezone_name)
    d = target_date or datetime.now(tz).date()
    loc = LocationInfo(name="Local", region="", timezone=timezone_name, latitude=latitude, longitude=longitude)
    s = sun(loc.observer, date=d, tzinfo=tz)
    return {
        "date": d.isoformat(),
        "timezone": timezone_name,
        "latitude": latitude,
        "longitude": longitude,
        "sunrise_iso": s["sunrise"].isoformat(),
        "sunset_iso": s["sunset"].isoformat(),
        "sunrise_hhmm": s["sunrise"].strftime("%H:%M"),
        "sunset_hhmm": s["sunset"].strftime("%H:%M"),
        "dawn_hhmm": s["dawn"].strftime("%H:%M"),
        "dusk_hhmm": s["dusk"].strftime("%H:%M"),
    }


class AutomationManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._scheduler = BackgroundScheduler()
        self._started = False
        self._event_callback: Callable[[str, dict[str, Any]], None] | None = None
        self._tts_callback: Callable[[str], None] | None = None
        self._init_tables()

    def set_callbacks(
        self,
        event_callback: Callable[[str, dict[str, Any]], None],
        tts_callback: Callable[..., None],
    ) -> None:
        self._event_callback = event_callback
        self._tts_callback = tts_callback

    def _speak_tts(self, text: str, source: str = "scene") -> None:
        if not text or not self._tts_callback:
            return
        try:
            self._tts_callback(text, source)
        except TypeError:
            self._tts_callback(text)

    def _emit(self, event: str, payload: dict[str, Any]) -> None:
        if self._event_callback:
            try:
                self._event_callback(event, payload)
            except Exception:
                pass

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(config_manager.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_tables(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scenes (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    icon TEXT NOT NULL DEFAULT 'sparkles',
                    accent TEXT NOT NULL DEFAULT '#0EA5E9',
                    aliases_json TEXT NOT NULL DEFAULT '[]',
                    steps_json TEXT NOT NULL DEFAULT '[]',
                    announcement TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    is_template INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schedules (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    trigger_type TEXT NOT NULL,
                    time_hhmm TEXT,
                    offset_minutes INTEGER NOT NULL DEFAULT 0,
                    days_json TEXT NOT NULL DEFAULT '["mon","tue","wed","thu","fri","sat","sun"]',
                    action_type TEXT NOT NULL,
                    action_payload_json TEXT NOT NULL DEFAULT '{}',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    retry_on_offline INTEGER NOT NULL DEFAULT 0,
                    retry_window_minutes INTEGER NOT NULL DEFAULT 120,
                    last_run_at TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            # Migración suave para DBs existentes
            for col_sql in (
                "ALTER TABLE schedules ADD COLUMN retry_on_offline INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE schedules ADD COLUMN retry_window_minutes INTEGER NOT NULL DEFAULT 120",
            ):
                try:
                    conn.execute(col_sql)
                except sqlite3.OperationalError:
                    pass
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_schedule_retries (
                    schedule_id TEXT PRIMARY KEY,
                    target_time TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS timers (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL DEFAULT '',
                    duration_seconds INTEGER NOT NULL,
                    ends_at_iso TEXT NOT NULL,
                    action_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS stopwatch_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    running INTEGER NOT NULL DEFAULT 0,
                    label TEXT NOT NULL DEFAULT '',
                    started_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS stopwatch_logs (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    duration_seconds INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO stopwatch_state (id, running, label, started_at) VALUES (1, 0, '', NULL)"
            )
            count = conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0]
            if count == 0:
                for tpl in TEMPLATE_SCENES:
                    conn.execute(
                        """
                        INSERT INTO scenes (id, name, icon, accent, aliases_json, steps_json, announcement, enabled, is_template)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tpl["id"],
                            tpl["name"],
                            tpl["icon"],
                            tpl["accent"],
                            json.dumps(tpl["aliases"], ensure_ascii=False),
                            json.dumps(tpl["steps"], ensure_ascii=False),
                            tpl["announcement"],
                            1 if tpl["enabled"] else 0,
                            1 if tpl["is_template"] else 0,
                        ),
                    )
            conn.commit()

    def start(self) -> None:
        with self._lock:
            if not self._started:
                self._scheduler.start()
                self._started = True
            self.sync_all_jobs()
            self.check_missed_schedules_on_startup()

    def stop(self) -> None:
        with self._lock:
            if self._started:
                try:
                    self._scheduler.shutdown(wait=False)
                except Exception:
                    pass
                self._started = False

    # =========================================================================
    # Action Step Executor (used by Scenes, Schedules, and Timers)
    # =========================================================================
    def execute_step(self, step: dict[str, Any]) -> dict[str, Any]:
        stype = step.get("type", "")
        params = step.get("params") or {}
        try:
            if stype == "tuya_power":
                from backend.fixtures.tuya_lan.fixture import set_tuya_brightness, set_tuya_power

                res = set_tuya_power(str(params["device_id"]), bool(params.get("on", True)))
                if params.get("brightness") is not None and params.get("on", True):
                    set_tuya_brightness(str(params["device_id"]), int(params["brightness"]))
                return res
            if stype == "sonoff_power":
                from backend.fixtures.sonoff_lan.fixture import set_sonoff_power

                return set_sonoff_power(str(params["device_id"]), bool(params.get("on", True)))
            if stype == "ha_action":
                from backend.fixtures.home_assistant.fixture import call_ha_entity_action

                return call_ha_entity_action(
                    str(params["entity_id"]),
                    str(params.get("action", "toggle")),
                    params.get("brightness_pct"),
                )
            if stype == "android_tv_key":
                from backend.fixtures.android_tv.fixture import send_tv_key_async

                return asyncio.run(send_tv_key_async(str(params["tv_id"]), str(params.get("key", "POWER"))))
            if stype == "wol":
                from backend.fixtures.wake_on_lan.fixture import wake_device

                return wake_device(str(params["device_id"]))
            if stype == "launch_app":
                from backend.fixtures.launcher.fixture import launch_app

                return launch_app(str(params["app_id"]))
            if stype == "pc_volume":
                return os_adapter.set_volume(int(params.get("level", 50)))
            if stype == "keep_awake":
                return os_adapter.set_keep_awake(enabled=bool(params.get("enabled", True)))
            if stype == "media_action":
                return os_adapter.send_media_key(str(params.get("action", "play_pause")))
            if stype == "tts":
                text = str(params.get("text", "")).strip()
                if text:
                    self._speak_tts(text, source="scene_step")
                return {"ok": True, "tts": text}
            return {"ok": False, "error": f"Tipo de paso desconocido: {stype}"}
        except Exception as exc:
            logger.warning("Error ejecutando paso '%s': %s", stype, exc)
            return {"ok": False, "type": stype, "error": str(exc)}

    # =========================================================================
    # Scenes CRUD + Execution
    # =========================================================================
    def _row_to_scene(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "icon": row["icon"],
            "accent": row["accent"],
            "aliases": json.loads(row["aliases_json"] or "[]"),
            "steps": json.loads(row["steps_json"] or "[]"),
            "announcement": row["announcement"] or "",
            "enabled": bool(row["enabled"]),
            "is_template": bool(row["is_template"]),
        }

    def list_scenes(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM scenes ORDER BY is_template ASC, name ASC").fetchall()
            return [self._row_to_scene(r) for r in rows]

    def get_scene(self, scene_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM scenes WHERE id = ?", (scene_id,)).fetchone()
            return self._row_to_scene(row) if row else None

    def create_scene(self, payload: dict[str, Any]) -> dict[str, Any]:
        scene_id = uuid.uuid4().hex[:10]
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO scenes (id, name, icon, accent, aliases_json, steps_json, announcement, enabled, is_template)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    scene_id,
                    payload["name"],
                    payload.get("icon", "sparkles"),
                    payload.get("accent", "#0EA5E9"),
                    json.dumps(payload.get("aliases", []), ensure_ascii=False),
                    json.dumps(payload.get("steps", []), ensure_ascii=False),
                    payload.get("announcement", ""),
                    1 if payload.get("enabled", True) else 0,
                ),
            )
            conn.commit()
        return self.get_scene(scene_id) or {}

    def update_scene(self, scene_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_scene(scene_id)
        if existing is None:
            return None
        merged = {**existing, **updates, "is_template": False}
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE scenes
                SET name=?, icon=?, accent=?, aliases_json=?, steps_json=?, announcement=?, enabled=?, is_template=0
                WHERE id=?
                """,
                (
                    merged["name"],
                    merged["icon"],
                    merged["accent"],
                    json.dumps(merged.get("aliases", []), ensure_ascii=False),
                    json.dumps(merged.get("steps", []), ensure_ascii=False),
                    merged.get("announcement", ""),
                    1 if merged.get("enabled", True) else 0,
                    scene_id,
                ),
            )
            conn.commit()
        return self.get_scene(scene_id)

    def delete_scene(self, scene_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM scenes WHERE id = ?", (scene_id,))
            conn.commit()
            return cur.rowcount > 0

    def run_scene(self, scene_id: str, source: str = "manual") -> dict[str, Any]:
        scene = self.get_scene(scene_id)
        if scene is None:
            return {"ok": False, "error": "Escena no encontrada."}
        if not scene.get("enabled", True):
            msg = "La escena está deshabilitada. Habilitala primero para ejecutarla."
            if source == "schedule":
                print(
                    f"[scheduler] escena omitida por estar deshabilitada: {scene['name']} ({scene_id})",
                    flush=True,
                )
                logger.info("[scheduler] escena omitida por estar deshabilitada: %s (%s)", scene["name"], scene_id)
            return {"ok": False, "disabled": True, "scene": scene["name"], "error": msg}
        results: list[dict[str, Any]] = []
        spoken_step_texts: set[str] = set()
        for step in scene.get("steps", []):
            delay = float(step.get("delay_seconds", 0) or 0)
            if delay > 0:
                time.sleep(min(delay, 30.0))
            if step.get("type") == "tts":
                st_txt = str((step.get("params") or {}).get("text", "")).strip()
                if st_txt:
                    spoken_step_texts.add(st_txt.lower())
            results.append(self.execute_step(step))
        announcement = str(scene.get("announcement", "")).strip()
        # Una sola fuente de verdad para TTS: cuando se dispara por voz (router/voice_engine),
        # NO hablar aquí para evitar doble locución; voice_engine lo leerá una única vez con el overlay.
        if (
            source != "voice"
            and announcement
            and announcement.lower() not in spoken_step_texts
        ):
            self._speak_tts(announcement, source=source)
        config_manager.log_event("info", "scenes", f"Escena ejecutada: '{scene['name']}'")
        self._emit("scene_executed", {"scene_id": scene_id, "name": scene["name"]})
        return {
            "ok": True,
            "scene": scene["name"],
            "announcement": announcement,
            "steps_executed": len(results),
            "results": results,
        }

    # =========================================================================
    # Schedules CRUD + APScheduler Sync + Solar
    # =========================================================================
    def _row_to_schedule(self, row: sqlite3.Row) -> dict[str, Any]:
        job = self._scheduler.get_job(f"sched_{row['id']}") if self._started else None
        next_run = job.next_run_time.isoformat() if (job and job.next_run_time) else None
        return {
            "id": row["id"],
            "name": row["name"],
            "trigger_type": row["trigger_type"],
            "time_hhmm": row["time_hhmm"],
            "offset_minutes": int(row["offset_minutes"] or 0),
            "days": json.loads(row["days_json"] or "[]"),
            "action_type": row["action_type"],
            "action_payload": json.loads(row["action_payload_json"] or "{}"),
            "enabled": bool(row["enabled"]),
            "retry_on_offline": bool(row["retry_on_offline"]) if "retry_on_offline" in row.keys() else False,
            "retry_window_minutes": int(row["retry_window_minutes"] or 120) if "retry_window_minutes" in row.keys() else 120,
            "last_run_at": row["last_run_at"],
            "next_run_at": next_run,
        }

    def list_schedules(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM schedules ORDER BY name ASC").fetchall()
            return [self._row_to_schedule(r) for r in rows]

    def get_schedule(self, sched_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM schedules WHERE id = ?", (sched_id,)).fetchone()
            return self._row_to_schedule(row) if row else None

    def create_schedule(self, payload: dict[str, Any]) -> dict[str, Any]:
        sched_id = uuid.uuid4().hex[:10]
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO schedules (id, name, trigger_type, time_hhmm, offset_minutes, days_json, action_type, action_payload_json, enabled, retry_on_offline, retry_window_minutes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sched_id,
                    payload["name"],
                    payload.get("trigger_type", "fixed"),
                    payload.get("time_hhmm", "20:00"),
                    int(payload.get("offset_minutes", 0)),
                    json.dumps(payload.get("days", ["mon", "tue", "wed", "thu", "fri", "sat", "sun"])),
                    payload.get("action_type", "scene"),
                    json.dumps(payload.get("action_payload", {}), ensure_ascii=False),
                    1 if payload.get("enabled", True) else 0,
                    1 if payload.get("retry_on_offline", False) else 0,
                    max(5, min(720, int(payload.get("retry_window_minutes", 120) or 120))),
                ),
            )
            conn.commit()
        self.sync_all_jobs()
        return self.get_schedule(sched_id) or {}

    def update_schedule(self, sched_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_schedule(sched_id)
        if existing is None:
            return None
        merged = {**existing, **updates}
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE schedules
                SET name=?, trigger_type=?, time_hhmm=?, offset_minutes=?, days_json=?, action_type=?, action_payload_json=?, enabled=?, retry_on_offline=?, retry_window_minutes=?
                WHERE id=?
                """,
                (
                    merged["name"],
                    merged["trigger_type"],
                    merged.get("time_hhmm"),
                    int(merged.get("offset_minutes", 0)),
                    json.dumps(merged.get("days", [])),
                    merged["action_type"],
                    json.dumps(merged.get("action_payload", {}), ensure_ascii=False),
                    1 if merged.get("enabled", True) else 0,
                    1 if merged.get("retry_on_offline", False) else 0,
                    max(5, min(720, int(merged.get("retry_window_minutes", 120) or 120))),
                    sched_id,
                ),
            )
            conn.commit()
        self.sync_all_jobs()
        return self.get_schedule(sched_id)

    def delete_schedule(self, sched_id: str) -> bool:
        with self._conn() as conn:
            conn.execute("DELETE FROM pending_schedule_retries WHERE schedule_id = ?", (sched_id,))
            cur = conn.execute("DELETE FROM schedules WHERE id = ?", (sched_id,))
            conn.commit()
        self.sync_all_jobs()
        return cur.rowcount > 0

    def _has_step_failure(self, res: dict[str, Any]) -> bool:
        if not res.get("ok") and not res.get("disabled"):
            return True
        step_results = res.get("results")
        if isinstance(step_results, list):
            return any(isinstance(r, dict) and not r.get("ok") for r in step_results)
        return False

    def _clear_pending_retry(self, sched_id: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM pending_schedule_retries WHERE schedule_id = ?", (sched_id,))
            conn.commit()

    def _upsert_pending_retry(
        self,
        sched_id: str,
        target_dt: datetime,
        window_minutes: int,
    ) -> None:
        expires_dt = target_dt + timedelta(minutes=max(5, int(window_minutes or 120)))
        with self._conn() as conn:
            existing = conn.execute(
                "SELECT attempts FROM pending_schedule_retries WHERE schedule_id = ?",
                (sched_id,),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE pending_schedule_retries SET attempts = attempts + 1 WHERE schedule_id = ?",
                    (sched_id,),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO pending_schedule_retries (schedule_id, target_time, expires_at, attempts)
                    VALUES (?, ?, ?, 1)
                    """,
                    (
                        sched_id,
                        target_dt.isoformat(timespec="seconds"),
                        expires_dt.isoformat(timespec="seconds"),
                    ),
                )
            conn.commit()

    def list_pending_retries(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT schedule_id, target_time, expires_at, attempts FROM pending_schedule_retries"
            ).fetchall()
            return [dict(r) for r in rows]

    def run_schedule_now(
        self,
        sched_id: str,
        now_dt: datetime | None = None,
        from_retry: bool = False,
        target_dt: datetime | None = None,
    ) -> dict[str, Any]:
        sched = self.get_schedule(sched_id)
        if sched is None:
            return {"ok": False, "error": "Horario no encontrado."}
        now = now_dt or datetime.now()
        if sched["action_type"] == "scene":
            scene_id = str(sched["action_payload"].get("scene_id", ""))
            res = self.run_scene(scene_id, source="schedule")
            if res.get("disabled"):
                self._clear_pending_retry(sched_id)
                if sched["trigger_type"] in ("sunrise", "sunset"):
                    self._schedule_solar_job(sched)
                return {"ok": False, "disabled": True, "schedule": sched["name"], "error": res.get("error")}
        else:
            res = self.execute_step(sched["action_payload"])

        if self._has_step_failure(res) and sched.get("retry_on_offline"):
            base_target = target_dt or now
            self._upsert_pending_retry(sched_id, base_target, int(sched.get("retry_window_minutes", 120)))
            print(
                f"[scheduler] paso offline/fallido en '{sched['name']}', encolado para reintento (ventana {sched.get('retry_window_minutes', 120)} min)",
                flush=True,
            )
            if sched["trigger_type"] in ("sunrise", "sunset"):
                self._schedule_solar_job(sched)
            return {"ok": False, "retry_scheduled": True, "schedule": sched["name"], "result": res}

        self._clear_pending_retry(sched_id)
        now_iso = now.isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute("UPDATE schedules SET last_run_at = ? WHERE id = ?", (now_iso, sched_id))
            conn.commit()
        if from_retry:
            print(f"[scheduler] horario recuperado tras corte/offline: {sched['name']} ({sched_id})", flush=True)
            config_manager.log_event("info", "scheduler", f"Horario recuperado tras corte/offline: {sched['name']}")
        if sched["trigger_type"] in ("sunrise", "sunset"):
            self._schedule_solar_job(sched)
        return {"ok": True, "recovered": from_retry, "schedule": sched["name"], "result": res}

    def process_pending_retries(self, now_dt: datetime | None = None) -> dict[str, Any]:
        now = now_dt or datetime.now()
        recovered: list[str] = []
        expired: list[str] = []
        skipped_disabled: list[str] = []
        for row in self.list_pending_retries():
            sid = row["schedule_id"]
            sched = self.get_schedule(sid)
            if not sched or not sched["enabled"]:
                self._clear_pending_retry(sid)
                skipped_disabled.append(sid)
                continue
            if sched["action_type"] == "scene":
                sc = self.get_scene(str(sched["action_payload"].get("scene_id", "")))
                if sc is None or not sc.get("enabled", True):
                    self._clear_pending_retry(sid)
                    skipped_disabled.append(sid)
                    continue
            exp_dt = datetime.fromisoformat(row["expires_at"])
            if now > exp_dt:
                self._clear_pending_retry(sid)
                expired.append(sid)
                print(
                    f"[scheduler] ventana de reintento vencida, descartado: {sched['name']} ({sid})",
                    flush=True,
                )
                continue
            res = self.run_schedule_now(
                sid,
                now_dt=now,
                from_retry=True,
                target_dt=datetime.fromisoformat(row["target_time"]),
            )
            if res.get("ok"):
                recovered.append(sid)
        return {"recovered": recovered, "expired": expired, "skipped_disabled": skipped_disabled}

    def _today_scheduled_datetime(self, sched: dict[str, Any], now: datetime) -> datetime | None:
        day_abbr = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][now.weekday()]
        if sched.get("days") and day_abbr not in sched["days"]:
            return None
        if sched["trigger_type"] == "fixed" and sched.get("time_hhmm"):
            try:
                hh, mm = [int(x) for x in str(sched["time_hhmm"]).split(":", 1)]
                return now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            except Exception:
                return None
        if sched["trigger_type"] in ("sunrise", "sunset"):
            loc = config_manager.get_section("location")
            lat, lon = loc.get("latitude"), loc.get("longitude")
            if lat is None or lon is None:
                return None
            tz_name = loc.get("timezone") or "America/Argentina/Buenos_Aires"
            times = compute_sun_times(float(lat), float(lon), tz_name, target_date=now.date())
            key = "sunrise_iso" if sched["trigger_type"] == "sunrise" else "sunset_iso"
            dt = datetime.fromisoformat(times[key]) + timedelta(minutes=int(sched.get("offset_minutes", 0)))
            return dt.replace(tzinfo=None) if now.tzinfo is None else dt
        return None

    def check_missed_schedules_on_startup(self, now_dt: datetime | None = None) -> list[str]:
        """Al iniciar Sitges Home, recupera horarios del día con retry_on_offline cuya hora pasó hace <= ventana y no corrieron hoy."""
        now = now_dt or datetime.now()
        today_prefix = now.date().isoformat()
        triggered: list[str] = []
        pending_ids = {r["schedule_id"] for r in self.list_pending_retries()}

        for sched in self.list_schedules():
            if not sched["enabled"] or not sched.get("retry_on_offline"):
                continue
            if sched["id"] in pending_ids:
                continue
            if sched.get("last_run_at") and str(sched["last_run_at"]).startswith(today_prefix):
                continue
            target_dt = self._today_scheduled_datetime(sched, now)
            if target_dt is None:
                continue
            elapsed_s = (now - target_dt).total_seconds()
            window_s = int(sched.get("retry_window_minutes", 120)) * 60
            if 0 <= elapsed_s <= window_s:
                res = self.run_schedule_now(sched["id"], now_dt=now, from_retry=True, target_dt=target_dt)
                if res.get("ok") or res.get("retry_scheduled"):
                    triggered.append(sched["id"])
        return triggered

    def get_local_sun_times(self) -> dict[str, Any]:
        loc = config_manager.get_section("location")
        lat = loc.get("latitude")
        lon = loc.get("longitude")
        tz = loc.get("timezone") or "America/Argentina/Buenos_Aires"
        if lat is None or lon is None:
            return {"configured": False, "timezone": tz}
        try:
            times = compute_sun_times(float(lat), float(lon), tz)
            return {"configured": True, **times}
        except Exception as exc:
            return {"configured": False, "error": str(exc)}

    def _schedule_solar_job(self, sched: dict[str, Any]) -> None:
        loc = config_manager.get_section("location")
        lat, lon = loc.get("latitude"), loc.get("longitude")
        if lat is None or lon is None:
            return
        tz_name = loc.get("timezone") or "America/Argentina/Buenos_Aires"
        tz = ZoneInfo(tz_name)
        now = datetime.now(tz)
        key = "sunrise_iso" if sched["trigger_type"] == "sunrise" else "sunset_iso"
        offset = timedelta(minutes=int(sched.get("offset_minutes", 0)))

        for day_delta in range(0, 8):
            d = (now + timedelta(days=day_delta)).date()
            day_abbr = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][d.weekday()]
            if sched.get("days") and day_abbr not in sched["days"]:
                continue
            times = compute_sun_times(float(lat), float(lon), tz_name, target_date=d)
            run_dt = datetime.fromisoformat(times[key]) + offset
            if run_dt > now + timedelta(seconds=5):
                self._scheduler.add_job(
                    self.run_schedule_now,
                    trigger=DateTrigger(run_date=run_dt),
                    args=[sched["id"]],
                    id=f"sched_{sched['id']}",
                    replace_existing=True,
                )
                return

    # =========================================================================
    # Timers CRUD + Execution
    # =========================================================================
    def _row_to_timer(self, row: sqlite3.Row) -> dict[str, Any]:
        ends_at = datetime.fromisoformat(row["ends_at_iso"])
        remaining = max(0, int((ends_at - datetime.now()).total_seconds()))
        return {
            "id": row["id"],
            "label": row["label"] or "",
            "duration_seconds": int(row["duration_seconds"]),
            "ends_at_iso": row["ends_at_iso"],
            "remaining_seconds": remaining if row["status"] == "active" else 0,
            "action": json.loads(row["action_json"] or "{}"),
            "status": row["status"],
        }

    def list_timers(self, only_active: bool = False) -> list[dict[str, Any]]:
        query = "SELECT * FROM timers WHERE status = 'active' ORDER BY ends_at_iso ASC" if only_active else "SELECT * FROM timers ORDER BY created_at DESC LIMIT 20"
        with self._conn() as conn:
            rows = conn.execute(query).fetchall()
            return [self._row_to_timer(r) for r in rows]

    def create_timer(
        self,
        duration_seconds: int,
        label: str = "",
        action: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        timer_id = uuid.uuid4().hex[:10]
        dur = max(1, int(duration_seconds))
        ends_at = datetime.now() + timedelta(seconds=dur)
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO timers (id, label, duration_seconds, ends_at_iso, action_json, status)
                VALUES (?, ?, ?, ?, ?, 'active')
                """,
                (timer_id, label.strip(), dur, ends_at.isoformat(timespec="seconds"), json.dumps(action or {}, ensure_ascii=False)),
            )
            conn.commit()
        if not self._started:
            self.start()
        self._scheduler.add_job(
            self._fire_timer,
            trigger=DateTrigger(run_date=ends_at),
            args=[timer_id],
            id=f"timer_{timer_id}",
            replace_existing=True,
        )
        timer_obj = next((t for t in self.list_timers() if t["id"] == timer_id), {})
        self._emit("timers_updated", {"timers": self.list_timers(only_active=True)})
        return timer_obj

    def cancel_timer(self, timer_id: str | None = None) -> dict[str, Any]:
        with self._conn() as conn:
            if timer_id:
                conn.execute("UPDATE timers SET status = 'cancelled' WHERE id = ? AND status = 'active'", (timer_id,))
                job_ids = [f"timer_{timer_id}"]
            else:
                rows = conn.execute("SELECT id FROM timers WHERE status = 'active'").fetchall()
                conn.execute("UPDATE timers SET status = 'cancelled' WHERE status = 'active'")
                job_ids = [f"timer_{r['id']}" for r in rows]
            conn.commit()
        for jid in job_ids:
            if self._started and self._scheduler.get_job(jid):
                self._scheduler.remove_job(jid)
        self._emit("timers_updated", {"timers": self.list_timers(only_active=True)})
        return {"ok": True, "cancelled": len(job_ids)}

    def _play_timer_alarm_chime(self) -> None:
        """Reproduce una alarma audible de 3 tonos en Windows para garantizar que el temporizador siempre suene."""
        import sys

        if sys.platform == "win32":
            try:
                import winsound

                for freq, dur_ms in ((880, 170), (1046, 170), (1318, 280)):
                    winsound.Beep(freq, dur_ms)
                    time.sleep(0.06)
            except Exception as exc:
                logger.warning("No se pudo reproducir beep de temporizador: %s", exc)

    def _fire_timer(self, timer_id: str) -> None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM timers WHERE id = ? AND status = 'active'", (timer_id,)).fetchone()
            if not row:
                return
            conn.execute("UPDATE timers SET status = 'completed' WHERE id = ?", (timer_id,))
            conn.commit()
        label = row["label"] or "Temporizador"
        action = json.loads(row["action_json"] or "{}")
        msg = f"Finalizó el temporizador: {label}." if row["label"] else "Finalizó tu temporizador."
        print(f"[timer-fire] id={timer_id} label={label!r}", flush=True)
        logger.info("[timer-fire] id=%s label=%s", timer_id, label)

        if action and action.get("type"):
            self.execute_step(action)

        # 1) Alarma audible inmediata en Windows
        self._play_timer_alarm_chime()

        # 2) Overlay en pantalla + actualización de lista de temporizadores
        layer1_color = str(config_manager.get_section("ai").get("overlay_color_layer1") or "#10B981")
        self._emit(
            "voice_state",
            {
                "state": "response",
                "transcript": label,
                "response": msg,
                "source_layer": "layer1",
                "provider_label": "Temporizador",
                "accent_color": layer1_color,
                "terminal": True,
                "auto_hide_seconds": 8,
            },
        )
        self._emit("timers_updated", {"timers": self.list_timers(only_active=True)})

        # 3) Anuncio TTS (sin silenciar errores)
        try:
            self._speak_tts(msg, source="timer")
        except Exception as exc:
            print(f"[timer-fire] error en TTS: {exc}", flush=True)
            logger.warning("Error anunciando temporizador por TTS: %s", exc)

    # =========================================================================
    # Stopwatch (persisted running state + stopwatch_logs history in hub.db)
    # =========================================================================
    def list_stopwatch_logs(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, label, started_at, ended_at, duration_seconds FROM stopwatch_logs ORDER BY started_at DESC LIMIT 200"
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "label": r["label"] or "",
                    "started_at": r["started_at"],
                    "ended_at": r["ended_at"],
                    "duration_seconds": int(r["duration_seconds"]),
                }
                for r in rows
            ]

    def get_stopwatch_status(self) -> dict[str, Any]:
        with self._conn() as conn:
            row = conn.execute("SELECT running, label, started_at FROM stopwatch_state WHERE id = 1").fetchone()
        running = bool(row["running"]) if row else False
        label = (row["label"] or "") if row else ""
        started_at = row["started_at"] if row else None
        elapsed = 0
        if running and started_at:
            try:
                elapsed = max(0, int((datetime.now() - datetime.fromisoformat(started_at)).total_seconds()))
            except Exception:
                elapsed = 0
        return {
            "running": running,
            "label": label,
            "started_at": started_at,
            "elapsed_seconds": elapsed,
            "logs": self.list_stopwatch_logs(),
        }

    def start_stopwatch(self, label: str = "") -> dict[str, Any]:
        with self._lock:
            now_iso = datetime.now().isoformat(timespec="seconds")
            with self._conn() as conn:
                row = conn.execute("SELECT running FROM stopwatch_state WHERE id = 1").fetchone()
                if row and bool(row["running"]):
                    return self.get_stopwatch_status()
                conn.execute(
                    "UPDATE stopwatch_state SET running = 1, label = ?, started_at = ? WHERE id = 1",
                    (label.strip(), now_iso),
                )
                conn.commit()
            status = self.get_stopwatch_status()
            self._emit("stopwatch_updated", status)
            return status

    def stop_stopwatch(self) -> dict[str, Any]:
        with self._lock:
            with self._conn() as conn:
                row = conn.execute("SELECT running, label, started_at FROM stopwatch_state WHERE id = 1").fetchone()
                if not row or not bool(row["running"]) or not row["started_at"]:
                    return {"ok": False, "error": "El cronómetro no está en marcha.", "status": self.get_stopwatch_status()}
                started_at = str(row["started_at"])
                label = str(row["label"] or "").strip()
                ended_dt = datetime.now()
                ended_at = ended_dt.isoformat(timespec="seconds")
                try:
                    duration = max(0, int((ended_dt - datetime.fromisoformat(started_at)).total_seconds()))
                except Exception:
                    duration = 0
                log_id = uuid.uuid4().hex[:10]
                conn.execute(
                    """
                    INSERT INTO stopwatch_logs (id, label, started_at, ended_at, duration_seconds)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (log_id, label, started_at, ended_at, duration),
                )
                conn.execute("UPDATE stopwatch_state SET running = 0, label = '', started_at = NULL WHERE id = 1")
                conn.commit()
            entry = {
                "id": log_id,
                "label": label,
                "started_at": started_at,
                "ended_at": ended_at,
                "duration_seconds": duration,
            }
            status = self.get_stopwatch_status()
            self._emit("stopwatch_updated", status)
            return {"ok": True, "entry": entry, "status": status}

    def delete_stopwatch_log(self, log_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM stopwatch_logs WHERE id = ?", (log_id,))
            conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            self._emit("stopwatch_updated", self.get_stopwatch_status())
        return deleted

    def _schedule_conditional_solar_rule(self, rule: dict[str, Any]) -> None:
        loc = config_manager.get_section("location")
        lat, lon = loc.get("latitude"), loc.get("longitude")
        if lat is None or lon is None:
            return
        cfg = rule.get("trigger_config") or {}
        event = str(cfg.get("event") or "sunset").lower()
        if event not in ("sunrise", "sunset"):
            return
        offset = timedelta(minutes=int(cfg.get("offset_minutes", 0)))
        days = cfg.get("days") or []
        tz_name = loc.get("timezone") or "America/Argentina/Buenos_Aires"
        tz = ZoneInfo(tz_name)
        now = datetime.now(tz)
        key = "sunrise_iso" if event == "sunrise" else "sunset_iso"

        for day_delta in range(0, 8):
            d = (now + timedelta(days=day_delta)).date()
            day_abbr = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][d.weekday()]
            if days and day_abbr not in days:
                continue
            times = compute_sun_times(float(lat), float(lon), tz_name, target_date=d)
            run_dt = datetime.fromisoformat(times[key]) + offset
            if run_dt > now + timedelta(seconds=5):
                self._scheduler.add_job(
                    self._run_conditional_rule_job,
                    trigger=DateTrigger(run_date=run_dt),
                    args=[rule["id"]],
                    id=f"crule_{rule['id']}",
                    replace_existing=True,
                )
                return

    def _run_conditional_rule_job(self, rule_id: str) -> None:
        try:
            from backend.core.conditional_rules import conditional_rules_manager

            conditional_rules_manager.execute_rule(rule_id, force=False)
            # Reprogramar siguiente ocurrencia solar si corresponde
            rule = conditional_rules_manager.get_rule(rule_id)
            if rule and rule.get("enabled") and rule.get("trigger_type") == "solar":
                self._schedule_conditional_solar_rule(rule)
        except Exception as exc:
            logger.warning("[rules] error ejecutando regla solar %s: %s", rule_id, exc)

    def _poll_conditional_rules_job(self) -> None:
        try:
            from backend.core.conditional_rules import conditional_rules_manager

            conditional_rules_manager.evaluate_weather_and_duration_rules()
        except Exception as exc:
            logger.warning("[rules] error en poller de reglas condicionales: %s", exc)

    def _poll_presence_job(self) -> None:
        try:
            from backend.core.presence import presence_manager

            res = presence_manager.poll_once()
            if res.get("transition"):
                self._emit("presence_state", presence_manager.get_status())
        except Exception as exc:
            logger.warning("[presence] error en poller de presencia: %s", exc)

    def _refresh_daily_solar_jobs(self) -> None:
        """Job diario a las 00:01 que recalcula el sol local del nuevo día y reprograma horarios y reglas astronómicas."""
        with self._lock:
            solar = self.get_local_sun_times()
            reprogrammed = 0
            for sched in self.list_schedules():
                if sched["enabled"] and sched["trigger_type"] in ("sunrise", "sunset"):
                    self._schedule_solar_job(sched)
                    reprogrammed += 1
            try:
                from backend.core.conditional_rules import conditional_rules_manager

                for rule in conditional_rules_manager.list_rules():
                    if rule.get("enabled") and rule.get("trigger_type") == "solar":
                        self._schedule_conditional_solar_rule(rule)
                        reprogrammed += 1
            except Exception as exc:
                logger.warning("[rules] error refrescando reglas solares diarias: %s", exc)
            logger.info("Refresco solar diario ejecutado: %s horario(s)/regla(s) astronómico(s) reprogramado(s).", reprogrammed)
            self._emit("solar_updated", {"solar": solar, "reprogrammed": reprogrammed})

    def sync_all_jobs(self) -> None:
        if not self._started:
            return
        with self._lock:
            self._scheduler.remove_all_jobs()

            # Job diario a las 00:01 (zona horaria local configurada) para refrescar amanecer/atardecer al cambiar de día
            loc = config_manager.get_section("location")
            tz_name = loc.get("timezone") or "America/Argentina/Buenos_Aires"
            try:
                tz = ZoneInfo(tz_name)
            except Exception:
                tz = None
            self._scheduler.add_job(
                self._refresh_daily_solar_jobs,
                trigger=CronTrigger(hour=0, minute=1, timezone=tz),
                id="solar_daily_refresh",
                replace_existing=True,
            )
            self._scheduler.add_job(
                self.process_pending_retries,
                trigger=IntervalTrigger(seconds=75),
                id="schedule_retry_poller",
                replace_existing=True,
            )
            self._scheduler.add_job(
                self._poll_conditional_rules_job,
                trigger=IntervalTrigger(seconds=60),
                id="conditional_rules_poller",
                replace_existing=True,
            )
            self._scheduler.add_job(
                self._poll_presence_job,
                trigger=IntervalTrigger(seconds=45),
                id="presence_poller",
                replace_existing=True,
            )

            try:
                from backend.core.conditional_rules import conditional_rules_manager

                for rule in conditional_rules_manager.list_rules():
                    if rule.get("enabled") and rule.get("trigger_type") == "solar":
                        self._schedule_conditional_solar_rule(rule)
            except Exception as exc:
                logger.warning("[rules] error sincronizando reglas solares: %s", exc)

            for sched in self.list_schedules():
                if not sched["enabled"]:
                    continue
                if sched["trigger_type"] == "fixed" and sched.get("time_hhmm"):
                    try:
                        hh, mm = [int(x) for x in str(sched["time_hhmm"]).split(":", 1)]
                        days_str = ",".join(sched["days"]) if sched.get("days") else "*"
                        self._scheduler.add_job(
                            self.run_schedule_now,
                            trigger=CronTrigger(day_of_week=days_str, hour=hh, minute=mm),
                            args=[sched["id"]],
                            id=f"sched_{sched['id']}",
                            replace_existing=True,
                        )
                    except Exception as exc:
                        logger.warning("Horario inválido '%s': %s", sched["name"], exc)
                elif sched["trigger_type"] in ("sunrise", "sunset"):
                    self._schedule_solar_job(sched)

            now = datetime.now()
            for timer in self.list_timers(only_active=True):
                ends = datetime.fromisoformat(timer["ends_at_iso"])
                if ends <= now:
                    self._fire_timer(timer["id"])
                else:
                    self._scheduler.add_job(
                        self._fire_timer,
                        trigger=DateTrigger(run_date=ends),
                        args=[timer["id"]],
                        id=f"timer_{timer['id']}",
                        replace_existing=True,
                    )


automation_manager = AutomationManager()

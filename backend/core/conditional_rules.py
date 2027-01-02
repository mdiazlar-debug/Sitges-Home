"""Conditional local automations (solar offset + weather thresholds + auto-off by duration)."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Callable

from backend.core.config import config_manager
from backend.core.presence import is_in_hhmm_window, presence_manager

logger = logging.getLogger("sitges_home.rules")

VALID_TRIGGERS = ("solar", "weather", "duration")
VALID_WEATHER_METRICS = ("temperature_2m", "precipitation_probability_max", "wind_speed_10m")


class ConditionalRulesManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._device_on_since: dict[str, float] = {}
        self._weather_latched: dict[str, bool] = {}
        self._tts_callback: Callable[[str], None] | None = None
        self._ensure_schema()

    def set_tts_callback(self, cb: Callable[[str], None] | None) -> None:
        self._tts_callback = cb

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
                    CREATE TABLE IF NOT EXISTS conditional_rules (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        enabled INTEGER NOT NULL DEFAULT 1,
                        trigger_type TEXT NOT NULL,
                        trigger_config_json TEXT NOT NULL DEFAULT '{}',
                        conditions_json TEXT NOT NULL DEFAULT '{}',
                        action_json TEXT NOT NULL DEFAULT '{}',
                        cooldown_minutes INTEGER NOT NULL DEFAULT 60,
                        last_triggered_at REAL,
                        last_result TEXT,
                        last_error TEXT,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    def _row_to_dict(self, r: sqlite3.Row) -> dict[str, Any]:
        ts = r["last_triggered_at"]
        return {
            "id": str(r["id"]),
            "name": str(r["name"]),
            "enabled": bool(r["enabled"]),
            "trigger_type": str(r["trigger_type"]),
            "trigger_config": json.loads(r["trigger_config_json"] or "{}"),
            "conditions": json.loads(r["conditions_json"] or "{}"),
            "action": json.loads(r["action_json"] or "{}"),
            "cooldown_minutes": int(r["cooldown_minutes"] or 60),
            "last_triggered_at": (
                datetime.fromtimestamp(float(ts)).isoformat(timespec="seconds") if ts else None
            ),
            "last_triggered_ts": float(ts) if ts else None,
            "last_result": r["last_result"],
            "last_error": r["last_error"],
            "created_at": str(r["created_at"]),
        }

    def list_rules(self) -> list[dict[str, Any]]:
        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute("SELECT * FROM conditional_rules ORDER BY created_at DESC").fetchall()
            finally:
                conn.close()
        return [self._row_to_dict(r) for r in rows]

    def get_rule(self, rule_id: str) -> dict[str, Any] | None:
        return next((r for r in self.list_rules() if r["id"] == rule_id), None)

    def create_rule(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name") or "").strip()[:80]
        trigger_type = str(payload.get("trigger_type") or "").strip()
        if not name:
            raise ValueError("El nombre de la regla es obligatorio.")
        if trigger_type not in VALID_TRIGGERS:
            raise ValueError(f"Tipo de disparador inválido: {trigger_type}")

        rule_id = uuid.uuid4().hex[:10]
        now_iso = datetime.now().isoformat(timespec="seconds")
        cooldown = max(0, min(1440, int(payload.get("cooldown_minutes", 60))))

        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    """
                    INSERT INTO conditional_rules
                        (id, name, enabled, trigger_type, trigger_config_json, conditions_json, action_json, cooldown_minutes, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rule_id,
                        name,
                        1 if payload.get("enabled", True) else 0,
                        trigger_type,
                        json.dumps(payload.get("trigger_config") or {}, ensure_ascii=False),
                        json.dumps(payload.get("conditions") or {}, ensure_ascii=False),
                        json.dumps(payload.get("action") or {}, ensure_ascii=False),
                        cooldown,
                        now_iso,
                    ),
                )
                conn.commit()
            finally:
                conn.close()
        return self.get_rule(rule_id)  # type: ignore[return-value]

    def update_rule(self, rule_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        cur = self.get_rule(rule_id)
        if cur is None:
            return None
        name = str(payload.get("name", cur["name"])).strip()[:80] or cur["name"]
        enabled = bool(payload.get("enabled", cur["enabled"]))
        trigger_type = str(payload.get("trigger_type", cur["trigger_type"]))
        if trigger_type not in VALID_TRIGGERS:
            raise ValueError(f"Tipo de disparador inválido: {trigger_type}")
        trigger_cfg = payload.get("trigger_config", cur["trigger_config"])
        conditions = payload.get("conditions", cur["conditions"])
        action = payload.get("action", cur["action"])
        cooldown = max(0, min(1440, int(payload.get("cooldown_minutes", cur["cooldown_minutes"]))))

        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    """
                    UPDATE conditional_rules
                    SET name=?, enabled=?, trigger_type=?, trigger_config_json=?, conditions_json=?, action_json=?, cooldown_minutes=?
                    WHERE id=?
                    """,
                    (
                        name,
                        1 if enabled else 0,
                        trigger_type,
                        json.dumps(trigger_cfg or {}, ensure_ascii=False),
                        json.dumps(conditions or {}, ensure_ascii=False),
                        json.dumps(action or {}, ensure_ascii=False),
                        cooldown,
                        rule_id,
                    ),
                )
                conn.commit()
            finally:
                conn.close()
        return self.get_rule(rule_id)

    def delete_rule(self, rule_id: str) -> bool:
        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                cur = conn.execute("DELETE FROM conditional_rules WHERE id = ?", (rule_id,))
                conn.commit()
                self._weather_latched.pop(rule_id, None)
                return cur.rowcount > 0
            finally:
                conn.close()

    def _record_run(self, rule_id: str, ok: bool, result_msg: str | None, error_msg: str | None, now_ts: float) -> None:
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    "UPDATE conditional_rules SET last_triggered_at=?, last_result=?, last_error=? WHERE id=?",
                    (now_ts, result_msg, error_msg, rule_id),
                )
                conn.commit()
            finally:
                conn.close()

    def _conditions_pass(self, cond: dict[str, Any], now_hhmm: str | None = None) -> tuple[bool, str | None]:
        if not isinstance(cond, dict):
            return (True, None)
        hhmm = now_hhmm or datetime.now().strftime("%H:%M")

        if cond.get("time_window_enabled"):
            start = str(cond.get("window_start_hhmm") or "00:00")
            end = str(cond.get("window_end_hhmm") or "23:59")
            if not is_in_hhmm_window(hhmm, start, end):
                return (False, "outside_time_window")

        if cond.get("only_at_night"):
            if not presence_manager._is_night_now():
                return (False, "not_night")

        if cond.get("only_when_home"):
            if not presence_manager.is_home():
                return (False, "not_home")

        return (True, None)

    def execute_rule(self, rule_id: str, force: bool = False, now_ts: float | None = None) -> dict[str, Any]:
        rule = self.get_rule(rule_id)
        if rule is None:
            return {"ok": False, "error": "Regla condicional no encontrada."}
        if not force and not rule["enabled"]:
            return {"ok": False, "skipped": True, "reason": "disabled"}

        now = float(now_ts if now_ts is not None else time.time())
        if not force:
            ok_cond, reason = self._conditions_pass(rule.get("conditions") or {})
            if not ok_cond:
                logger.info("[rules] '%s' omitida por condición (%s).", rule["name"], reason)
                return {"ok": True, "skipped": True, "reason": reason}

        action = rule.get("action") or {}
        atype = str(action.get("type") or "")
        try:
            if atype == "scene":
                scene_id = str(action.get("scene_id") or "")
                from backend.core.scheduler import automation_manager

                res = automation_manager.run_scene(scene_id, source=f"rule:{rule['name']}")
                if not res.get("ok"):
                    err = str(res.get("error") or "La escena está deshabilitada o no existe.")
                    logger.warning("[rules] '%s' omitida: %s", rule["name"], err)
                    self._record_run(rule_id, False, None, err, now)
                    return {"ok": False, "error": err, "disabled": bool(res.get("disabled"))}
                msg = f"Escena ejecutada ({res.get('scene') or scene_id})"
                logger.info("[rules] '%s' ejecutada -> %s", rule["name"], msg)
                self._record_run(rule_id, True, msg, None, now)
                return {"ok": True, "message": msg, "result": res}

            if atype == "device":
                prov = str(action.get("provider") or "tuya_lan")
                dev_id = str(action.get("device_id") or "")
                on = bool(action.get("on", False))
                if prov == "tuya_lan":
                    from backend.fixtures.tuya_lan.fixture import _load_devices, set_tuya_power

                    if not any(d.get("id") == dev_id for d in _load_devices()):
                        err = f"Dispositivo '{dev_id}' inexistente o eliminado."
                        logger.warning("[rules] '%s': %s", rule["name"], err)
                        self._record_run(rule_id, False, None, err, now)
                        return {"ok": False, "error": err}
                    res = set_tuya_power(dev_id, on)
                elif prov == "sonoff_lan":
                    from backend.fixtures.sonoff_lan.fixture import _load_devices as load_sonoff, set_sonoff_power

                    if not any(d.get("id") == dev_id for d in load_sonoff()):
                        err = f"Dispositivo Sonoff '{dev_id}' inexistente o eliminado."
                        logger.warning("[rules] '%s': %s", rule["name"], err)
                        self._record_run(rule_id, False, None, err, now)
                        return {"ok": False, "error": err}
                    res = set_sonoff_power(dev_id, on)
                else:
                    err = f"Proveedor no soportado: {prov}"
                    self._record_run(rule_id, False, None, err, now)
                    return {"ok": False, "error": err}

                ok = bool(res.get("ok"))
                msg = f"{'Encendido' if on else 'Apagado'}: {res.get('name', dev_id)}"
                if ok:
                    tts_extra = str(action.get("tts_text") or "").strip()
                    if tts_extra and self._tts_callback:
                        self._tts_callback(tts_extra)
                    logger.info("[rules] '%s' ejecutada -> %s", rule["name"], msg)
                    self._record_run(rule_id, True, msg, None, now)
                else:
                    err = str(res.get("error") or "Error controlando dispositivo.")
                    logger.warning("[rules] '%s' falló: %s", rule["name"], err)
                    self._record_run(rule_id, False, None, err, now)
                return {"ok": ok, "message": msg if ok else None, "error": None if ok else res.get("error")}

            if atype == "tts":
                text = str(action.get("text") or "").strip()
                if not text:
                    err = "Texto TTS vacío."
                    self._record_run(rule_id, False, None, err, now)
                    return {"ok": False, "error": err}
                if self._tts_callback:
                    self._tts_callback(text)
                logger.info("[rules] '%s' aviso TTS enviado.", rule["name"])
                self._record_run(rule_id, True, f"Aviso: {text[:80]}", None, now)
                return {"ok": True, "message": text}

            err = f"Tipo de acción no soportado: {atype}"
            self._record_run(rule_id, False, None, err, now)
            return {"ok": False, "error": err}
        except Exception as exc:
            err = f"Error ejecutando regla: {exc}"
            logger.warning("[rules] '%s' error: %s", rule["name"], exc)
            self._record_run(rule_id, False, None, err, now)
            return {"ok": False, "error": err}

    def evaluate_weather_and_duration_rules(
        self,
        weather_data: dict[str, Any] | None = None,
        device_states: dict[str, bool] | None = None,
        now_ts: float | None = None,
    ) -> list[dict[str, Any]]:
        """Evalúa reglas de clima (con histéresis + cooldown) y auto-apagado por duración."""
        now = float(now_ts if now_ts is not None else time.time())
        rules = [r for r in self.list_rules() if r["enabled"]]
        if not rules:
            return []

        # Cargar clima (caché Open-Meteo) solo si hay reglas de clima
        w_data = weather_data
        if w_data is None and any(r["trigger_type"] == "weather" for r in rules):
            try:
                from backend.core.weather import weather_service

                w_data = weather_service.get_weather(force_refresh=False)
            except Exception:
                w_data = {"available": False}

        # Cargar estados ON/OFF de dispositivos solo si hay reglas de duración
        states = device_states
        if states is None and any(r["trigger_type"] == "duration" for r in rules):
            states = {}
            try:
                from backend.fixtures.tuya_lan.fixture import _load_devices

                for d in _load_devices():
                    if isinstance(d.get("is_on"), bool):
                        states[f"tuya_lan:{d['id']}"] = bool(d["is_on"])
            except Exception:
                pass
            try:
                from backend.fixtures.sonoff_lan.fixture import _load_devices as load_sonoff

                for d in load_sonoff():
                    if isinstance(d.get("is_on"), bool):
                        states[f"sonoff_lan:{d['id']}"] = bool(d["is_on"])
            except Exception:
                pass

        triggered: list[dict[str, Any]] = []
        for rule in rules:
            rid = rule["id"]
            tcfg = rule.get("trigger_config") or {}
            cooldown_s = int(rule.get("cooldown_minutes", 60)) * 60
            last_ts = rule.get("last_triggered_ts") or 0.0

            if rule["trigger_type"] == "weather" and w_data and w_data.get("available"):
                metric = str(tcfg.get("metric") or "temperature_2m")
                op = str(tcfg.get("operator") or ">")
                threshold = float(tcfg.get("threshold", 0))
                cur = w_data.get("current") or {}
                today = w_data.get("today") or {}
                val: float | None = None
                if metric == "temperature_2m":
                    val = cur.get("temperature")
                elif metric == "wind_speed_10m":
                    val = cur.get("wind_speed")
                elif metric == "precipitation_probability_max":
                    val = today.get("precipitation_probability_max")
                if val is None:
                    continue

                crossed = (val > threshold) if op == ">" else (val < threshold)
                was_latched = self._weather_latched.get(rid, False)
                if not crossed:
                    # Histéresis: al volver al rango normal, se rearma el disparador
                    self._weather_latched[rid] = False
                    continue
                if was_latched or (last_ts > 0 and (now - last_ts) < cooldown_s):
                    continue

                res = self.execute_rule(rid, force=False, now_ts=now)
                if not res.get("skipped"):
                    self._weather_latched[rid] = True
                    triggered.append({"rule_id": rid, "result": res})

            elif rule["trigger_type"] == "duration" and states is not None:
                prov = str(tcfg.get("provider") or "tuya_lan")
                dev_id = str(tcfg.get("device_id") or "")
                dur_min = max(1, int(tcfg.get("duration_minutes", 30)))
                key = f"{prov}:{dev_id}"
                is_on = states.get(key)
                if is_on is True:
                    if key not in self._device_on_since:
                        self._device_on_since[key] = now
                    elapsed_s = now - self._device_on_since[key]
                    if elapsed_s >= dur_min * 60 and (last_ts == 0 or (now - last_ts) >= max(60, cooldown_s)):
                        res = self.execute_rule(rid, force=False, now_ts=now)
                        if res.get("ok") and not res.get("skipped"):
                            self._device_on_since.pop(key, None)
                            triggered.append({"rule_id": rid, "result": res})
                else:
                    self._device_on_since.pop(key, None)

        return triggered


conditional_rules_manager = ConditionalRulesManager()

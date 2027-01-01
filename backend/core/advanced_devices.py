"""Generic advanced domotics devices (beyond simple ON/OFF) with SQLite config & presets."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from backend.core.config import config_manager
from backend.fixtures.tuya_lan import fixture as tuya_fx

logger = logging.getLogger("sitges_home.advanced_devices")

# DPs de configuración interna / repetitivos de relés Tuya que NO convierten a un enchufe común en "avanzado"
BOILERPLATE_RELAY_DPS = {
    "switch_1",
    "switch_2",
    "switch_3",
    "switch",
    "switch_led",
    "countdown_1",
    "countdown_2",
    "cycle_time",
    "random_time",
    "relay_status",
    "light_mode",
    "switch_inching",
    "switch_interlock",
    "switch_type",
    "remote_add",
    "remote_list",
    "overcharge_switch",
    "child_lock",
    "electric_coe",
    "electricity_coe",
    "power_coe",
    "voltage_coe",
    "fault",
}

# DPs propietarios de mapa en tiempo real prohibidos explícitamente
BLOCKED_MAP_DPS = {
    "path_data",
    "map_data",
    "map_stream",
    "realtime_map",
    "request",
    "map_config",
}

PLAIN_SWITCH_CATEGORIES = {"tdq", "kg", "cz", "pc"}

CATEGORY_LABELS_ES: dict[str, str] = {
    "sd": "Aspiradora Robot",
    "kt": "Aire Acondicionado",
    "fs": "Ventilador",
    "kj": "Purificador de aire",
    "wnykq": "Control IR / Sensor",
    "infrared_tv": "Control IR TV",
    "infrared_ac": "Control IR Aire",
    "cz": "Enchufe con medición",
    "dj": "Luz inteligente",
    "dd": "Tira LED",
    "cl": "Cortina / Persiana",
}

GENERIC_DP_LABELS_ES: dict[str, tuple[str, str]] = {
    "power": ("Encendido", ""),
    "power_go": ("Limpiar", ""),
    "pause": ("Pausar", ""),
    "switch_charge": ("Volver a base", ""),
    "seek": ("Buscar", ""),
    "mode": ("Modo", ""),
    "suction": ("Succión", ""),
    "cistern": ("Nivel de agua", ""),
    "direction_control": ("Dirección", ""),
    "status": ("Estado", ""),
    "electricity_left": ("Batería", "%"),
    "clean_time": ("Tiempo", "min"),
    "clean_area": ("Área", "m²"),
    "edge_brush": ("Cepillo lateral", "%"),
    "filter": ("Filtro", "%"),
    "va_temperature": ("Temperatura", "°C"),
    "va_humidity": ("Humedad", "%"),
    "cur_power": ("Potencia", "W"),
    "cur_voltage": ("Voltaje", "V"),
    "cur_current": ("Corriente", "mA"),
    "add_ele": ("Energía acumulada", "kWh"),
    "temp_set": ("Temperatura objetivo", "°C"),
    "temp_current": ("Temperatura actual", "°C"),
    "fan_speed_enum": ("Velocidad", ""),
    "Power": ("Encender / Apagar", ""),
    "Volume+": ("Volumen +", ""),
    "Volume-": ("Volumen −", ""),
    "Channel+": ("Canal +", ""),
    "Channel-": ("Canal −", ""),
    "Back": ("Atrás", ""),
    "Home": ("Inicio", ""),
    "Menu": ("Menú", ""),
    "OK": ("OK", ""),
}

SD_MODE_LABELS_ES: dict[str, str] = {
    "standby": "En espera",
    "random": "Aleatorio",
    "smart": "Automático",
    "wall_follow": "Bordes",
    "spiral": "Espiral",
    "chargego": "Volver a base",
    "mop": "Trapeo",
    "spot": "Puntual",
}


class AdvancedDeviceManager:
    """Gestiona detección, configuración en SQLite y ejecución de dispositivos avanzados."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._ensure_schema()

    def _db_path(self) -> Path:
        return config_manager.data_dir / "hub.db"

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path(), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS custom_device_configs (
                    device_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT '',
                    actions_json TEXT NOT NULL DEFAULT '[]',
                    show_on_dashboard INTEGER NOT NULL DEFAULT 0,
                    show_on_remote INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _get_saved_configs(self) -> dict[str, dict[str, Any]]:
        self._ensure_schema()
        with self._lock, self._conn() as conn:
            rows = conn.execute("SELECT * FROM custom_device_configs").fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            try:
                actions = json.loads(r["actions_json"])
                if not isinstance(actions, list):
                    actions = []
            except Exception:
                actions = []
            out[str(r["device_id"])] = {
                "device_id": str(r["device_id"]),
                "display_name": str(r["display_name"]),
                "category": str(r["category"]),
                "actions": actions,
                "show_on_dashboard": bool(r["show_on_dashboard"]),
                "show_on_remote": bool(r["show_on_remote"]),
                "updated_at": str(r["updated_at"]),
            }
        return out

    def _device_dp_maps(self, item: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, Any]]:
        cat = str(item.get("category") or "").lower()
        funcs = item.get("dp_functions")
        if not isinstance(funcs, dict) or not funcs:
            if cat == "sd" or item.get("device_type") == "vacuum":
                vc = item.get("vacuum_capabilities")
                if isinstance(vc, dict) and isinstance(vc.get("commands"), dict):
                    funcs = dict(vc["commands"])
                else:
                    funcs = dict(tuya_fx.DEFAULT_SD_COMMANDS)
            else:
                funcs = {}

        # Filtrar DPs propietarios de mapa en tiempo real
        funcs = {k: v for k, v in funcs.items() if str(k).lower() not in BLOCKED_MAP_DPS}

        sr = item.get("dp_status_range")
        sr = dict(sr) if isinstance(sr, dict) else {}
        sr = {k: v for k, v in sr.items() if str(k).lower() not in BLOCKED_MAP_DPS}

        st = item.get("dp_status")
        if not isinstance(st, dict) or not st:
            st = item.get("vacuum_status") if isinstance(item.get("vacuum_status"), dict) else {}
        st = {k: v for k, v in st.items() if str(k).lower() not in BLOCKED_MAP_DPS}
        return (funcs, sr, st)

    def _is_advanced_device(self, item: dict[str, Any]) -> bool:
        cat = str(item.get("category") or "").lower()
        dtype = str(item.get("device_type") or "").lower()
        if cat == "sd" or dtype == "vacuum":
            return True

        funcs, sr, _st = self._device_dp_maps(item)
        meaningful_funcs = [k for k in funcs.keys() if k not in BOILERPLATE_RELAY_DPS]
        meaningful_metrics = [k for k in sr.keys() if k not in BOILERPLATE_RELAY_DPS and k not in funcs]

        if cat not in PLAIN_SWITCH_CATEGORIES and (meaningful_funcs or meaningful_metrics):
            return True
        if meaningful_funcs or meaningful_metrics:
            return True
        return False

    def build_suggested_actions(
        self,
        category: str,
        funcs: dict[str, dict[str, Any]],
        sr: dict[str, dict[str, Any]],
        st: dict[str, Any],
    ) -> list[dict[str, Any]]:
        cat = category.lower()
        actions: list[dict[str, Any]] = []

        if cat == "sd":
            mode_range = list((funcs.get("mode") or {}).get("range") or [])
            if "power_go" in funcs:
                actions.append(
                    {
                        "id": "sd_start",
                        "code": "power_go",
                        "label": "Limpiar",
                        "kind": "button",
                        "value": True,
                        "enabled": True,
                    }
                )
            if "pause" in funcs:
                actions.append(
                    {
                        "id": "sd_pause",
                        "code": "pause",
                        "label": "Pausar",
                        "kind": "button",
                        "value": True,
                        "enabled": True,
                    }
                )
            elif "power_go" in funcs:
                actions.append(
                    {
                        "id": "sd_pause",
                        "code": "power_go",
                        "label": "Pausar",
                        "kind": "button",
                        "value": False,
                        "enabled": True,
                    }
                )
            if "switch_charge" in funcs:
                actions.append(
                    {
                        "id": "sd_charge",
                        "code": "switch_charge",
                        "label": "Volver a base",
                        "kind": "button",
                        "value": True,
                        "enabled": True,
                    }
                )
            elif "chargego" in mode_range:
                actions.append(
                    {
                        "id": "sd_charge",
                        "code": "mode",
                        "label": "Volver a base",
                        "kind": "button",
                        "value": "chargego",
                        "enabled": True,
                    }
                )
            if "seek" in funcs:
                actions.append(
                    {
                        "id": "sd_seek",
                        "code": "seek",
                        "label": "Buscar",
                        "kind": "button",
                        "value": True,
                        "enabled": True,
                    }
                )
            if mode_range:
                actions.append(
                    {
                        "id": "sd_mode",
                        "code": "mode",
                        "label": "Modo",
                        "kind": "select",
                        "options": mode_range,
                        "enabled": True,
                    }
                )
            if "suction" in funcs and funcs["suction"].get("range"):
                actions.append(
                    {
                        "id": "sd_suction",
                        "code": "suction",
                        "label": "Succión",
                        "kind": "select",
                        "options": list(funcs["suction"]["range"]),
                        "enabled": True,
                    }
                )
            if "cistern" in funcs and funcs["cistern"].get("range"):
                actions.append(
                    {
                        "id": "sd_cistern",
                        "code": "cistern",
                        "label": "Agua",
                        "kind": "select",
                        "options": list(funcs["cistern"]["range"]),
                        "enabled": True,
                    }
                )
            if "direction_control" in funcs and funcs["direction_control"].get("range"):
                actions.append(
                    {
                        "id": "sd_direction",
                        "code": "direction_control",
                        "label": "Dirección",
                        "kind": "dpad",
                        "options": list(funcs["direction_control"]["range"]),
                        "enabled": True,
                    }
                )
            for mcode, mlabel, munit in (
                ("status", "Estado", ""),
                ("electricity_left", "Batería", "%"),
                ("clean_time", "Tiempo", "min"),
                ("clean_area", "Área", "m²"),
                ("edge_brush", "Cepillo lateral", "%"),
                ("filter", "Filtro", "%"),
            ):
                if mcode in sr or mcode in st:
                    actions.append(
                        {
                            "id": f"metric_{mcode}",
                            "code": mcode,
                            "label": mlabel,
                            "kind": "metric",
                            "unit": munit,
                            "enabled": mcode in ("status", "electricity_left", "clean_time", "clean_area"),
                        }
                    )
            return actions

        # Fallback genérico para otras categorías (IR, sensores, enchufes con medición, aires, ventiladores, etc.)
        for code, spec in funcs.items():
            if code in BOILERPLATE_RELAY_DPS:
                continue
            label, unit = GENERIC_DP_LABELS_ES.get(code, (code.replace("_", " ").capitalize(), ""))
            dtype = str(spec.get("type") or "").lower()
            rng = list(spec.get("range") or [])
            if dtype == "enum" and rng:
                actions.append(
                    {
                        "id": f"fn_{code}",
                        "code": code,
                        "label": label,
                        "kind": "select",
                        "options": rng,
                        "enabled": True,
                    }
                )
            elif dtype == "boolean":
                actions.append(
                    {
                        "id": f"fn_{code}_on",
                        "code": code,
                        "label": label,
                        "kind": "button",
                        "value": True,
                        "enabled": True,
                    }
                )
            else:
                # Ej. comandos IR sin tipo o string trigger
                is_common_ir = code in ("Power", "Volume+", "Volume-", "Channel+", "Channel-", "OK", "Back", "Home", "Menu")
                actions.append(
                    {
                        "id": f"fn_{code}",
                        "code": code,
                        "label": label,
                        "kind": "button",
                        "value": True,
                        "enabled": is_common_ir or len(funcs) <= 8,
                    }
                )

        # Métricas de solo lectura (ej. temperatura, humedad, potencia, voltaje, corriente)
        seen_codes = {a["code"] for a in actions}
        for code, spec in sr.items():
            if code in BOILERPLATE_RELAY_DPS or code in seen_codes:
                continue
            label, default_unit = GENERIC_DP_LABELS_ES.get(code, (code.replace("_", " ").capitalize(), ""))
            unit = str(spec.get("unit") or default_unit)
            actions.append(
                {
                    "id": f"metric_{code}",
                    "code": code,
                    "label": label,
                    "kind": "metric",
                    "unit": unit,
                    "enabled": True,
                }
            )
        return actions

    def _format_device(self, item: dict[str, Any], saved: dict[str, Any] | None) -> dict[str, Any]:
        cat = str(item.get("category") or "").lower()
        funcs, sr, st = self._device_dp_maps(item)
        suggested = self.build_suggested_actions(cat, funcs, sr, st)
        actions = saved["actions"] if (saved and saved.get("actions")) else suggested

        online = item.get("online")
        raw_status = str(st.get("status") or "").lower()
        if online is False:
            status_label = "Desconectado"
        elif cat == "sd" and raw_status:
            status_label = tuya_fx.VACUUM_STATUS_LABELS_ES.get(raw_status, raw_status)
        elif online is True:
            status_label = "En línea"
        else:
            status_label = "Disponible"

        # Traducir valores legibles de estado
        display_status: dict[str, Any] = dict(st)
        if cat == "sd" and raw_status:
            display_status["status_es"] = tuya_fx.VACUUM_STATUS_LABELS_ES.get(raw_status, raw_status)
        if "mode" in st and str(st["mode"]) in SD_MODE_LABELS_ES:
            display_status["mode_es"] = SD_MODE_LABELS_ES[str(st["mode"])]

        return {
            "id": item["id"],
            "name": item["name"],
            "display_name": (saved["display_name"] if saved else item["name"]),
            "category": cat,
            "category_label": CATEGORY_LABELS_ES.get(cat, cat.upper() if cat else "Dispositivo"),
            "control_mode": item.get("control_mode") or "smartlife_cloud",
            "online": online,
            "status_label": status_label,
            "status": display_status,
            "functions": funcs,
            "status_range": sr,
            "suggested_actions": suggested,
            "actions": actions,
            "show_on_dashboard": bool(saved["show_on_dashboard"]) if saved else False,
            "show_on_remote": bool(saved["show_on_remote"]) if saved else False,
            "configured": saved is not None,
        }

    def list_devices(
        self,
        refresh: bool = False,
        only_dashboard: bool = False,
        only_remote: bool = False,
    ) -> list[dict[str, Any]]:
        if refresh and tuya_fx._get_smartlife_session() is not None:
            try:
                tuya_fx._sync_smartlife_devices()
            except Exception as exc:
                logger.warning("No se pudo refrescar dispositivos avanzados desde Smart Life: %s", exc)

        items = tuya_fx._load_devices()
        saved_map = self._get_saved_configs()
        result: list[dict[str, Any]] = []
        for item in items:
            if not self._is_advanced_device(item):
                continue
            formatted = self._format_device(item, saved_map.get(item["id"]))
            if only_dashboard and not formatted["show_on_dashboard"]:
                continue
            if only_remote and not formatted["show_on_remote"]:
                continue
            result.append(formatted)
        return result

    def save_config(self, device_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        items = tuya_fx._load_devices()
        item = next((d for d in items if d["id"] == device_id and self._is_advanced_device(d)), None)
        if item is None:
            raise HTTPException(status_code=404, detail="Dispositivo avanzado no encontrado.")

        saved_map = self._get_saved_configs()
        prev = saved_map.get(device_id)
        funcs, sr, st = self._device_dp_maps(item)
        cat = str(item.get("category") or "").lower()

        display_name = str(payload.get("display_name") or (prev["display_name"] if prev else item["name"])).strip()
        if not display_name:
            display_name = item["name"]

        if "actions" in payload and isinstance(payload["actions"], list):
            sanitized_actions: list[dict[str, Any]] = []
            allowed_codes = set(funcs.keys()) | set(sr.keys()) | set(st.keys())
            for raw_a in payload["actions"]:
                if not isinstance(raw_a, dict):
                    continue
                code = str(raw_a.get("code") or "").strip()
                if not code or code.lower() in BLOCKED_MAP_DPS or code not in allowed_codes:
                    continue
                kind = str(raw_a.get("kind") or "button")
                if kind not in ("button", "select", "dpad", "metric"):
                    kind = "button"
                sanitized_actions.append(
                    {
                        "id": str(raw_a.get("id") or f"{kind}_{code}"),
                        "code": code,
                        "label": str(raw_a.get("label") or code).strip()[:48],
                        "kind": kind,
                        "enabled": bool(raw_a.get("enabled", True)),
                        **({"value": raw_a["value"]} if "value" in raw_a else {}),
                        **({"options": list(raw_a["options"])} if isinstance(raw_a.get("options"), list) else {}),
                        **({"unit": str(raw_a["unit"])} if raw_a.get("unit") else {}),
                    }
                )
            actions = sanitized_actions
        else:
            actions = prev["actions"] if (prev and prev.get("actions")) else self.build_suggested_actions(cat, funcs, sr, st)

        show_on_dashboard = (
            bool(payload["show_on_dashboard"])
            if "show_on_dashboard" in payload
            else (bool(prev["show_on_dashboard"]) if prev else False)
        )
        show_on_remote = (
            bool(payload["show_on_remote"])
            if "show_on_remote" in payload
            else (bool(prev["show_on_remote"]) if prev else False)
        )

        now_iso = datetime.now().isoformat(timespec="seconds")
        self._ensure_schema()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO custom_device_configs
                    (device_id, display_name, category, actions_json, show_on_dashboard, show_on_remote, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    category = excluded.category,
                    actions_json = excluded.actions_json,
                    show_on_dashboard = excluded.show_on_dashboard,
                    show_on_remote = excluded.show_on_remote,
                    updated_at = excluded.updated_at
                """,
                (
                    device_id,
                    display_name,
                    cat,
                    json.dumps(actions, ensure_ascii=False),
                    1 if show_on_dashboard else 0,
                    1 if show_on_remote else 0,
                    now_iso,
                ),
            )
            conn.commit()

        saved_after = self._get_saved_configs().get(device_id)
        return self._format_device(item, saved_after)

    def execute_action(self, device_id: str, code: str, value: Any) -> dict[str, Any]:
        if code.lower() in BLOCKED_MAP_DPS:
            raise HTTPException(status_code=400, detail=f"El comando '{code}' no está permitido.")

        items = tuya_fx._load_devices()
        idx = next((i for i, d in enumerate(items) if d["id"] == device_id and self._is_advanced_device(d)), None)
        if idx is None:
            raise HTTPException(status_code=404, detail="Dispositivo avanzado no encontrado.")
        entry = items[idx]
        cat = str(entry.get("category") or "").lower()
        funcs, _sr, _st = self._device_dp_maps(entry)

        # Validar estrictamente contra las capacidades reales del dispositivo
        if code not in funcs:
            supported = ", ".join(sorted(funcs.keys())) if funcs else "ninguno"
            raise HTTPException(
                status_code=400,
                detail=f"Acción '{code}' no soportada por '{entry['name']}'. Soportadas: {supported}.",
            )

        spec = funcs[code]
        dtype = str(spec.get("type") or "").lower()
        if dtype == "boolean" and not isinstance(value, bool):
            raise HTTPException(status_code=400, detail=f"'{code}' requiere un valor booleano (true/false).")
        if dtype == "enum":
            allowed = spec.get("range") or []
            if allowed and str(value) not in allowed:
                raise HTTPException(
                    status_code=400,
                    detail=f"Valor '{value}' no permitido para '{code}'. Opciones: {', '.join(allowed)}.",
                )
        if dtype == "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                raise HTTPException(status_code=400, detail=f"'{code}' requiere un número entero.")
            if "min" in spec and value < int(spec["min"]):
                raise HTTPException(status_code=400, detail=f"Valor debajo del mínimo ({spec['min']}) para '{code}'.")
            if "max" in spec and value > int(spec["max"]):
                raise HTTPException(status_code=400, detail=f"Valor encima del máximo ({spec['max']}) para '{code}'.")

        cmd = [{"code": code, "value": value}]
        mode = entry.get("control_mode") or "smartlife_cloud"

        if mode == "smartlife_cloud":
            try:
                mgr = tuya_fx._build_smartlife_manager()
                raw = mgr.send_commands(entry["device_id"], cmd)
                ok = True
                err = None
                if isinstance(raw, dict) and raw.get("success") is False:
                    ok = False
                    err = str(raw.get("msg") or f"Smart Life rechazó la orden (code={raw.get('code')})")
                print(
                    f"[advanced-cmd] name={entry['name']!r} | cat={cat} | code={code} | value={value!r} | ok={ok}",
                    flush=True,
                )
                if ok:
                    st = dict(entry.get("dp_status") or entry.get("vacuum_status") or {})
                    st[code] = value
                    if cat == "sd":
                        if code == "power_go":
                            st["status"] = "smart_clean" if value else "paused"
                        elif code == "pause" and value:
                            st["status"] = "paused"
                        elif (code == "switch_charge" and value) or (code == "mode" and value == "chargego"):
                            st["status"] = "goto_charge"
                        items[idx]["vacuum_status"] = st
                    items[idx]["dp_status"] = st
                    tuya_fx._save_devices(items)
                saved = self._get_saved_configs().get(device_id)
                return {
                    "ok": ok,
                    "id": device_id,
                    "name": entry["name"],
                    "code": code,
                    "value": value,
                    "device": self._format_device(items[idx], saved),
                    "error": err,
                }
            except HTTPException:
                raise
            except Exception as exc:
                logger.warning("Error ejecutando acción '%s' en '%s': %s", code, entry["name"], exc)
                return {"ok": False, "id": device_id, "name": entry["name"], "code": code, "error": str(exc)}

        # Fallback LAN (tinytuya)
        try:
            dev = tuya_fx._build_tuya_client(entry)
            dp_id = int(entry.get("dp_switch", 1)) if code in ("power_go", "switch_1", "switch") else None
            if dp_id is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"El comando '{code}' requiere vinculación Smart Life Cloud en este dispositivo.",
                )
            res = dev.set_value(dp_id, value, nowait=False)
            ok = not (isinstance(res, dict) and res.get("Error"))
            saved = self._get_saved_configs().get(device_id)
            return {
                "ok": ok,
                "id": device_id,
                "name": entry["name"],
                "code": code,
                "value": value,
                "device": self._format_device(items[idx], saved),
                "error": res.get("Error") if isinstance(res, dict) else None,
            }
        except HTTPException:
            raise
        except Exception as exc:
            return {"ok": False, "id": device_id, "name": entry["name"], "code": code, "error": str(exc)}


advanced_device_manager = AdvancedDeviceManager()

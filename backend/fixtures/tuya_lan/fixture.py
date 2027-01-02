"""Tuya / Smart Life LAN fixture using tinytuya. local_key stored exclusively in keyring."""

from __future__ import annotations

import io
import json
import logging
import threading
import traceback
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import config_manager

logger = logging.getLogger("sitges_home.tuya_lan")
router = APIRouter()
_lock = threading.RLock()

SMARTLIFE_CLIENT_ID_DEFAULT = "HA_3y9q4ak7g4ephrvke"
SMARTLIFE_SCHEMA = "haauthorize"
SMARTLIFE_SESSION_SECRET = "smartlife_cloud_session"


class SmartLifeQrStartRequest(BaseModel):
    user_code: str = Field(..., min_length=4, max_length=64)
    client_id: str | None = Field(default=None, max_length=64)


class SmartLifeQrPollRequest(BaseModel):
    token: str = Field(..., min_length=4, max_length=256)
    user_code: str = Field(..., min_length=4, max_length=64)
    client_id: str | None = Field(default=None, max_length=64)


class TuyaDeviceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    device_id: str = Field(..., min_length=4, max_length=80)
    ip: str = Field(..., min_length=3, max_length=64)
    local_key: str = Field(default="", max_length=128)
    version: Literal["3.1", "3.3", "3.4", "3.5"] = "3.3"
    device_type: Literal["light", "plug", "switch", "vacuum", "other"] = "light"
    dp_switch: int = Field(default=1, ge=1, le=255)
    dp_brightness: int | None = Field(default=22, ge=1, le=255)
    aliases: list[str] = Field(default_factory=list)
    favorite: bool = False


class TuyaDeviceUpdate(BaseModel):
    name: str | None = None
    device_id: str | None = None
    ip: str | None = None
    local_key: str | None = None
    version: Literal["3.1", "3.3", "3.4", "3.5"] | None = None
    device_type: Literal["light", "plug", "switch", "vacuum", "other"] | None = None
    dp_switch: int | None = None
    dp_brightness: int | None = None
    power_code: str | None = None
    aliases: list[str] | None = None
    favorite: bool | None = None


class TuyaPowerRequest(BaseModel):
    on: bool


class TuyaBrightnessRequest(BaseModel):
    level: int = Field(..., ge=0, le=100)


class TuyaImportRequest(BaseModel):
    devices: list[dict[str, Any]]


def _devices_path() -> Path:
    return config_manager.data_dir / "tuya_devices.json"


def _key_secret_name(item_id: str) -> str:
    return f"tuya_local_key_{item_id}"


def _load_devices() -> list[dict[str, Any]]:
    with _lock:
        path = _devices_path()
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def _save_devices(items: list[dict[str, Any]]) -> None:
    with _lock:
        # Nunca persistir local_key en texto plano
        sanitized = [{k: v for k, v in d.items() if k != "local_key"} for d in items]
        path = _devices_path()
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(sanitized, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def _public_device(item: dict[str, Any]) -> dict[str, Any]:
    clean = {k: v for k, v in item.items() if k != "local_key"}
    is_cloud = clean.get("control_mode") == "smartlife_cloud"
    clean["has_local_key"] = False if is_cloud else bool(config_manager.get_secret(_key_secret_name(item["id"])))
    clean["provider"] = "tuya_lan"
    clean["is_vacuum"] = (
        str(clean.get("category") or "").lower() == "sd"
        or str(clean.get("device_type") or "").lower() == "vacuum"
    )
    if "supports_power" not in clean:
        clean["supports_power"] = True
    if "power_code" not in clean:
        clean["power_code"] = clean.get("cloud_switch_code") or "switch_1"
    return clean


def _build_tuya_client(item: dict[str, Any]):
    import tinytuya

    local_key = config_manager.get_secret(_key_secret_name(item["id"])) or ""
    if not local_key:
        raise RuntimeError(f"El dispositivo '{item['name']}' no tiene local_key guardada.")
    if item.get("device_type") == "light":
        dev = tinytuya.BulbDevice(item["device_id"], item["ip"], local_key)
    else:
        dev = tinytuya.OutletDevice(item["device_id"], item["ip"], local_key)
    dev.set_version(float(item.get("version", "3.3")))
    dev.set_socketTimeout(3.0)
    dev.set_socketRetryLimit(1)
    return dev


def _get_smartlife_session() -> dict[str, Any] | None:
    raw = config_manager.get_secret(SMARTLIFE_SESSION_SECRET)
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _build_smartlife_manager():
    from tuya_sharing import Manager, SharingTokenListener

    sess = _get_smartlife_session()
    if not sess:
        raise RuntimeError("No hay una cuenta de Smart Life vinculada.")

    class _KeyringTokenListener(SharingTokenListener):
        def update_token(self, token_info: dict[str, Any]) -> None:
            sess["token_info"] = token_info
            config_manager.set_secret(SMARTLIFE_SESSION_SECRET, json.dumps(sess))

    return Manager(
        client_id=sess.get("client_id") or SMARTLIFE_CLIENT_ID_DEFAULT,
        user_code=sess.get("user_code", ""),
        terminal_id=sess.get("terminal_id", ""),
        end_point=sess.get("endpoint", ""),
        token_response=sess["token_info"],
        listener=_KeyringTokenListener(),
    )


def set_tuya_power(item_id: str, on: bool) -> dict[str, Any]:
    items = _load_devices()
    idx = next((i for i, d in enumerate(items) if d["id"] == item_id), None)
    if idx is None:
        raise HTTPException(status_code=404, detail="Dispositivo Tuya no encontrado.")
    entry = items[idx]

    # Ruta exclusiva de nube para dispositivos vinculados por Smart Life QR (nunca usar tinytuya contra IP pública)
    if entry.get("control_mode") == "smartlife_cloud":
        if entry.get("supports_power") is False:
            return {
                "ok": False,
                "id": item_id,
                "name": entry["name"],
                "error": f"'{entry['name']}' es un dispositivo IR/sensor sin interruptor ON/OFF.",
            }
        power_code = str(entry.get("power_code") or entry.get("cloud_switch_code") or "switch_1")
        cmd = [{"code": power_code, "value": bool(on)}]
        try:
            mgr = _build_smartlife_manager()
            raw = mgr.send_commands(entry["device_id"], cmd)
            ok = True
            err_msg = None
            if isinstance(raw, dict) and raw.get("success") is False:
                ok = False
                err_msg = str(raw.get("msg") or f"Tuya rechazó la orden (code={raw.get('code')})")
            print(
                f"[smartlife-cmd] name={entry['name']!r} | id={entry['device_id']} | "
                f"category={entry.get('category')} | mode=smartlife_cloud | command={cmd} | "
                f"raw_response={raw} | ok={ok}",
                flush=True,
            )
            if ok:
                items[idx]["is_on"] = bool(on)
                _save_devices(items)
            return {
                "ok": ok,
                "id": item_id,
                "name": entry["name"],
                "on": bool(on) if ok else entry.get("is_on"),
                "is_on": bool(on) if ok else entry.get("is_on"),
                "mode": "smartlife_cloud",
                "command": cmd,
                "raw": raw,
                "error": err_msg,
            }
        except Exception as exc:
            logger.warning("Error controlando Smart Life Cloud '%s': %s", entry["name"], exc)
            print(
                f"[smartlife-cmd] name={entry['name']!r} | id={entry['device_id']} | "
                f"mode=smartlife_cloud | command={cmd} | ok=False | error={exc}",
                flush=True,
            )
            return {"ok": False, "id": item_id, "name": entry["name"], "error": str(exc)}

    try:
        dev = _build_tuya_client(entry)
        dp = int(entry.get("dp_switch", 1))
        res = dev.set_value(dp, bool(on), nowait=False)
        ok = not (isinstance(res, dict) and res.get("Error"))
        if ok:
            items[idx]["is_on"] = bool(on)
            _save_devices(items)
        return {
            "ok": ok,
            "id": item_id,
            "name": entry["name"],
            "on": bool(on),
            "is_on": bool(on) if ok else entry.get("is_on"),
            "mode": "tuya_lan",
            "raw": res,
            "error": res.get("Error") if isinstance(res, dict) else None,
        }
    except Exception as exc:
        logger.warning("Error controlando Tuya '%s': %s", entry["name"], exc)
        return {"ok": False, "id": item_id, "name": entry["name"], "error": str(exc)}


def set_tuya_brightness(item_id: str, level: int) -> dict[str, Any]:
    items = _load_devices()
    entry = next((d for d in items if d["id"] == item_id), None)
    if entry is None:
        raise HTTPException(status_code=404, detail="Dispositivo Tuya no encontrado.")
    try:
        dev = _build_tuya_client(entry)
        clamped = max(0, min(100, int(level)))
        if hasattr(dev, "set_brightness_percentage"):
            res = dev.set_brightness_percentage(clamped)
        else:
            dp = int(entry.get("dp_brightness") or 22)
            tuya_val = max(10, int(clamped * 10))
            res = dev.set_value(dp, tuya_val)
        return {"ok": True, "id": item_id, "name": entry["name"], "brightness": clamped, "raw": res}
    except Exception as exc:
        logger.warning("Error ajustando brillo Tuya '%s': %s", entry["name"], exc)
        return {"ok": False, "id": item_id, "name": entry["name"], "error": str(exc)}


@router.get("/smartlife/status")
def smartlife_status() -> dict[str, Any]:
    sess = _get_smartlife_session()
    return {
        "linked": sess is not None,
        "user_code": sess.get("user_code") if sess else None,
        "mode_note": "Vinculación vía tuya-device-sharing-sdk (control por nube Smart Life; no extrae local_key LAN).",
    }


@router.post("/smartlife/qr/start")
def smartlife_qr_start(payload: SmartLifeQrStartRequest) -> dict[str, Any]:
    try:
        import qrcode
        import qrcode.image.svg
        from tuya_sharing import LoginControl

        client_id = (payload.client_id or "").strip() or SMARTLIFE_CLIENT_ID_DEFAULT
        lc = LoginControl()
        resp = lc.qr_code(client_id, SMARTLIFE_SCHEMA, payload.user_code.strip())
        if not resp.get("success"):
            return {
                "ok": False,
                "error": resp.get("msg") or "Tuya rechazó el código de usuario o client_id.",
                "raw": resp,
            }
        token = str(resp["result"]["qrcode"])
        qr_url = f"tuyaSmart--qrLogin?token={token}"
        img = qrcode.make(qr_url, image_factory=qrcode.image.svg.SvgPathImage)
        buf = io.BytesIO()
        img.save(buf)
        svg_text = buf.getvalue().decode("utf-8")
        return {
            "ok": True,
            "token": token,
            "qr_url": qr_url,
            "qr_svg": svg_text,
            "message": "Escaneá el QR desde Smart Life (ícono + → Escanear) y confirmá.",
        }
    except Exception as exc:
        logger.warning("Error generando QR Smart Life: %s", exc)
        return {"ok": False, "error": str(exc)}


def _detect_power_code(dev: Any) -> tuple[str | None, bool, bool | None]:
    """Detecta (power_code, supports_power, is_on) real desde CustomerDevice.status y function."""
    cat = str(getattr(dev, "category", "") or "").lower()
    if cat in ("wnykq", "infrared_tv", "infrared_ac", "qt"):
        return (None, False, None)

    status = getattr(dev, "status", None)
    status_dict = status if isinstance(status, dict) else {}
    funcs = getattr(dev, "function", None)
    func_keys = set(funcs.keys()) if isinstance(funcs, dict) else set()
    all_keys = set(status_dict.keys()) | func_keys

    priority = ("switch_led", "switch_1", "switch", "switch_2", "power_go", "power")
    for code in priority:
        if code in all_keys:
            val = status_dict.get(code)
            is_on = bool(val) if isinstance(val, bool) else None
            return (code, True, is_on)

    for key in sorted(all_keys):
        if str(key).startswith("switch"):
            val = status_dict.get(key)
            is_on = bool(val) if isinstance(val, bool) else None
            return (str(key), True, is_on)

    return (None, False, None)


VACUUM_STATUS_LABELS_ES: dict[str, str] = {
    "standby": "En espera",
    "sleep": "En reposo",
    "smart_clean": "Limpiando",
    "smart": "Limpiando",
    "cleaning": "Limpiando",
    "wall_clean": "Limpiando bordes",
    "wall_follow": "Limpiando bordes",
    "spot_clean": "Limpieza puntual",
    "spiral": "Limpieza en espiral",
    "mop_clean": "Trapeando",
    "random": "Limpieza aleatoria",
    "goto_charge": "Volviendo a la base",
    "chargego": "Volviendo a la base",
    "charging": "En base (cargando)",
    "charge_done": "Carga completa",
    "paused": "Pausada",
    "pause": "Pausada",
}

VACUUM_SAFE_STATUS_KEYS = {
    "power",
    "power_go",
    "pause",
    "switch_charge",
    "mode",
    "suction",
    "cistern",
    "seek",
    "direction_control",
    "status",
    "electricity_left",
    "clean_time",
    "clean_area",
    "edge_brush",
    "filter",
    "fault",
}

DEFAULT_SD_COMMANDS: dict[str, dict[str, Any]] = {
    "power_go": {"type": "Boolean"},
    "mode": {"type": "Enum", "range": ["standby", "random", "wall_follow", "spiral", "chargego"]},
    "seek": {"type": "Boolean"},
}


def _parse_dp_values(raw_vals: Any) -> dict[str, Any]:
    if isinstance(raw_vals, dict):
        return raw_vals
    if isinstance(raw_vals, str) and raw_vals.strip():
        try:
            parsed = json.loads(raw_vals)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _extract_vacuum_capabilities(dev: Any) -> dict[str, Any]:
    """Extrae comandos escribibles y rangos reales desde CustomerDevice.function."""
    funcs = getattr(dev, "function", None)
    commands: dict[str, dict[str, Any]] = {}
    if isinstance(funcs, dict):
        for code, spec in funcs.items():
            dtype = str(getattr(spec, "type", None) or (spec.get("type") if isinstance(spec, dict) else "String"))
            raw_vals = getattr(spec, "values", None) if not isinstance(spec, dict) else spec.get("values")
            vals = _parse_dp_values(raw_vals)
            entry: dict[str, Any] = {"type": dtype}
            if isinstance(vals.get("range"), list):
                entry["range"] = [str(v) for v in vals["range"]]
            if "min" in vals:
                entry["min"] = vals["min"]
            if "max" in vals:
                entry["max"] = vals["max"]
            if "unit" in vals:
                entry["unit"] = vals["unit"]
            commands[str(code)] = entry
    return _normalize_vacuum_capabilities(commands)


def _normalize_vacuum_capabilities(commands: dict[str, dict[str, Any]] | None) -> dict[str, Any]:
    cmds = dict(commands) if isinstance(commands, dict) and commands else dict(DEFAULT_SD_COMMANDS)
    mode_range = list(cmds.get("mode", {}).get("range") or [])
    suction_range = list(cmds.get("suction", {}).get("range") or [])
    water_range = list(cmds.get("cistern", {}).get("range") or [])
    dir_range = list(cmds.get("direction_control", {}).get("range") or [])

    can_start = "power_go" in cmds
    has_pause_dp = "pause" in cmds
    can_pause = has_pause_dp or "power_go" in cmds
    has_switch_charge = "switch_charge" in cmds
    has_mode_chargego = "chargego" in mode_range
    can_charge = has_switch_charge or has_mode_chargego
    can_seek = "seek" in cmds

    return {
        "commands": cmds,
        "can_start": can_start,
        "can_pause": can_pause,
        "pause_command": {"code": "pause", "value": True} if has_pause_dp else ({"code": "power_go", "value": False} if can_start else None),
        "can_charge": can_charge,
        "charge_command": (
            {"code": "switch_charge", "value": True}
            if has_switch_charge
            else ({"code": "mode", "value": "chargego"} if has_mode_chargego else None)
        ),
        "can_seek": can_seek,
        "modes": mode_range,
        "suction_levels": suction_range,
        "water_levels": water_range,
        "directions": dir_range,
    }


def _extract_vacuum_status(dev: Any) -> dict[str, Any]:
    raw_status = getattr(dev, "status", None)
    if not isinstance(raw_status, dict):
        return {}
    return {k: v for k, v in raw_status.items() if k in VACUUM_SAFE_STATUS_KEYS}


def _is_vacuum_item(item: dict[str, Any]) -> bool:
    return (
        str(item.get("category") or "").lower() == "sd"
        or str(item.get("device_type") or "").lower() == "vacuum"
    )


def _format_vacuum_public(item: dict[str, Any]) -> dict[str, Any]:
    caps = item.get("vacuum_capabilities")
    if not isinstance(caps, dict) or not isinstance(caps.get("commands"), dict):
        caps = _normalize_vacuum_capabilities(None)
    else:
        caps = _normalize_vacuum_capabilities(caps["commands"])

    status = item.get("vacuum_status") if isinstance(item.get("vacuum_status"), dict) else {}
    online = item.get("online")
    raw_state = str(status.get("status") or "").lower()
    if online is False:
        status_label = "Desconectada"
    elif raw_state:
        status_label = VACUUM_STATUS_LABELS_ES.get(raw_state, raw_state)
    elif status.get("power_go") is True:
        status_label = "Limpiando"
    else:
        status_label = "En espera"

    return {
        "id": item["id"],
        "name": item["name"],
        "category": item.get("category") or "sd",
        "control_mode": item.get("control_mode") or "smartlife_cloud",
        "online": online,
        "status": status,
        "status_code": raw_state or None,
        "status_label": status_label,
        "battery": status.get("electricity_left"),
        "clean_time": status.get("clean_time"),
        "clean_area": status.get("clean_area"),
        "edge_brush": status.get("edge_brush"),
        "filter_life": status.get("filter"),
        "aliases": list(item.get("aliases") or []),
        "capabilities": caps,
    }


def list_vacuums(refresh: bool = False) -> list[dict[str, Any]]:
    """Lista todas las aspiradoras robot (categoría Tuya `sd`) con capacidades y estado."""
    if refresh and _get_smartlife_session() is not None:
        try:
            _sync_smartlife_devices()
        except Exception as exc:
            logger.warning("No se pudo refrescar aspiradoras desde Smart Life: %s", exc)
    items = _load_devices()
    return [_format_vacuum_public(d) for d in items if _is_vacuum_item(d)]


def _validate_vacuum_command(caps: dict[str, Any], code: str, value: Any) -> tuple[bool, str | None]:
    commands = caps.get("commands") if isinstance(caps, dict) else None
    if not isinstance(commands, dict) or code not in commands:
        supported = ", ".join(sorted(commands.keys())) if isinstance(commands, dict) else "ninguno"
        return (False, f"Comando '{code}' no soportado por esta aspiradora. Soportados: {supported}.")

    spec = commands[code]
    dtype = str(spec.get("type") or "").lower()
    if dtype == "boolean":
        if not isinstance(value, bool):
            return (False, f"El comando '{code}' requiere un valor booleano (true/false).")
        return (True, None)
    if dtype == "enum":
        allowed_vals = spec.get("range") or []
        if str(value) not in allowed_vals:
            return (False, f"Valor '{value}' no permitido para '{code}'. Opciones: {', '.join(allowed_vals)}.")
        return (True, None)
    if dtype == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return (False, f"El comando '{code}' requiere un número entero.")
        if "min" in spec and value < int(spec["min"]):
            return (False, f"Valor fuera de rango mínimo ({spec['min']}) para '{code}'.")
        if "max" in spec and value > int(spec["max"]):
            return (False, f"Valor fuera de rango máximo ({spec['max']}) para '{code}'.")
        return (True, None)
    return (True, None)


def send_vacuum_command(item_id: str, code: str, value: Any) -> dict[str, Any]:
    """Valida y envía un comando DP a una aspiradora robot (Smart Life Cloud o LAN)."""
    items = _load_devices()
    idx = next((i for i, d in enumerate(items) if d["id"] == item_id and _is_vacuum_item(d)), None)
    if idx is None:
        raise HTTPException(status_code=404, detail="Aspiradora robot no encontrada.")
    entry = items[idx]
    public_before = _format_vacuum_public(entry)
    caps = public_before["capabilities"]

    valid, err_msg = _validate_vacuum_command(caps, code, value)
    if not valid:
        raise HTTPException(status_code=400, detail=err_msg)

    cmd = [{"code": code, "value": value}]
    mode = entry.get("control_mode") or "smartlife_cloud"

    if mode == "smartlife_cloud":
        try:
            mgr = _build_smartlife_manager()
            raw = mgr.send_commands(entry["device_id"], cmd)
            ok = True
            err = None
            if isinstance(raw, dict) and raw.get("success") is False:
                ok = False
                err = str(raw.get("msg") or f"Tuya rechazó la orden (code={raw.get('code')})")
            print(
                f"[vacuum-cmd] name={entry['name']!r} | code={code} | value={value!r} | mode=smartlife_cloud | ok={ok}",
                flush=True,
            )
            if ok:
                st = dict(entry.get("vacuum_status") or {})
                st[code] = value
                if code == "power_go":
                    st["status"] = "smart_clean" if value else "paused"
                elif code == "pause" and value:
                    st["status"] = "paused"
                elif (code == "switch_charge" and value) or (code == "mode" and value == "chargego"):
                    st["status"] = "goto_charge"
                items[idx]["vacuum_status"] = st
                _save_devices(items)
            return {
                "ok": ok,
                "id": item_id,
                "name": entry["name"],
                "code": code,
                "value": value,
                "mode": "smartlife_cloud",
                "vacuum": _format_vacuum_public(items[idx]),
                "error": err,
            }
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Error enviando comando '%s' a aspiradora '%s': %s", code, entry["name"], exc)
            return {"ok": False, "id": item_id, "name": entry["name"], "code": code, "error": str(exc)}

    # Fallback LAN (tinytuya) para aspiradoras configuradas manualmente en red local
    try:
        dev = _build_tuya_client(entry)
        dp_map = {"power_go": int(entry.get("dp_switch", 1))}
        dp_id = dp_map.get(code)
        if dp_id is None:
            raise HTTPException(
                status_code=400,
                detail=f"El comando '{code}' requiere vinculación Smart Life Cloud en este dispositivo.",
            )
        res = dev.set_value(dp_id, value, nowait=False)
        ok = not (isinstance(res, dict) and res.get("Error"))
        if ok:
            st = dict(entry.get("vacuum_status") or {})
            st[code] = value
            items[idx]["vacuum_status"] = st
            _save_devices(items)
        return {
            "ok": ok,
            "id": item_id,
            "name": entry["name"],
            "code": code,
            "value": value,
            "mode": "tuya_lan",
            "vacuum": _format_vacuum_public(items[idx]),
            "error": res.get("Error") if isinstance(res, dict) else None,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Error enviando comando LAN '%s' a aspiradora '%s': %s", code, entry["name"], exc)
        return {"ok": False, "id": item_id, "name": entry["name"], "code": code, "error": str(exc)}


def execute_vacuum_action(action: str, item_id: str | None = None) -> dict[str, Any]:
    """Ejecuta acciones de alto nivel ('start', 'pause', 'charge', 'seek') adaptadas a los DPs reales."""
    vacuums = list_vacuums(refresh=False)
    if not vacuums:
        return {"ok": False, "error": "No hay ninguna aspiradora robot configurada."}
    target = next((v for v in vacuums if v["id"] == item_id), None) if item_id else vacuums[0]
    if target is None:
        return {"ok": False, "error": "Aspiradora robot no encontrada."}

    caps = target["capabilities"]
    act = action.strip().lower()
    if act == "start":
        if not caps.get("can_start"):
            return {"ok": False, "error": f"'{target['name']}' no soporta inicio de limpieza remoto."}
        return send_vacuum_command(target["id"], "power_go", True)
    if act == "pause":
        pc = caps.get("pause_command")
        if not pc:
            return {"ok": False, "error": f"'{target['name']}' no soporta pausa remota."}
        return send_vacuum_command(target["id"], pc["code"], pc["value"])
    if act == "charge":
        cc = caps.get("charge_command")
        if not cc:
            return {"ok": False, "error": f"'{target['name']}' no soporta volver a la base por comando."}
        return send_vacuum_command(target["id"], cc["code"], cc["value"])
    if act == "seek":
        if not caps.get("can_seek"):
            return {"ok": False, "error": f"'{target['name']}' no soporta la función buscar."}
        return send_vacuum_command(target["id"], "seek", True)
    return {"ok": False, "error": f"Acción de aspiradora desconocida: {action}"}


def _extract_dp_schema_map(raw_map: Any) -> dict[str, dict[str, Any]]:
    """Convierte CustomerDevice.function o .status_range en dict JSON seguro."""
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(raw_map, dict):
        return out
    for code, spec in raw_map.items():
        dtype = str(getattr(spec, "type", None) or (spec.get("type") if isinstance(spec, dict) else "String"))
        raw_vals = getattr(spec, "values", None) if not isinstance(spec, dict) else spec.get("values")
        vals = _parse_dp_values(raw_vals)
        entry: dict[str, Any] = {"type": dtype}
        if isinstance(vals.get("range"), list):
            entry["range"] = [str(v) for v in vals["range"]]
        if "min" in vals:
            entry["min"] = vals["min"]
        if "max" in vals:
            entry["max"] = vals["max"]
        if "unit" in vals:
            entry["unit"] = vals["unit"]
        out[str(code)] = entry
    return out


def _extract_safe_status(dev: Any) -> dict[str, Any]:
    raw_status = getattr(dev, "status", None)
    if not isinstance(raw_status, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in raw_status.items():
        if isinstance(v, (bool, int, float)) or (isinstance(v, str) and len(v) <= 128):
            out[str(k)] = v
    return out


def _sync_smartlife_devices() -> tuple[int, list[dict[str, Any]]]:
    """Sincroniza dispositivos y estados reales desde la sesión Smart Life guardada en keyring."""
    mgr = _build_smartlife_manager()
    mgr.update_device_cache()
    items = _load_devices()
    by_dev_id = {d["device_id"]: idx for idx, d in enumerate(items)}
    imported = 0

    device_map = getattr(mgr, "device_map", None) or {}
    if not isinstance(device_map, dict):
        raise RuntimeError(f"Respuesta inesperada de device_map ({type(device_map).__name__})")

    for dev in device_map.values():
        dev_id = str(getattr(dev, "id", "") or "").strip()
        if not dev_id:
            continue
        name = str(getattr(dev, "name", None) or dev_id).strip()
        cat = str(getattr(dev, "category", "") or "").lower()
        dtype = (
            "vacuum"
            if cat == "sd"
            else "light"
            if cat in ("dj", "dd", "fwl", "xdd", "fwd")
            else "plug"
            if cat in ("cz", "pc")
            else "switch"
            if cat in ("kg", "tdq")
            else "other"
        )
        power_code, supports_power, is_on = _detect_power_code(dev)
        online = getattr(dev, "online", None)
        if online is False:
            is_on = None
        dp_functions = _extract_dp_schema_map(getattr(dev, "function", None))
        dp_status_range = _extract_dp_schema_map(getattr(dev, "status_range", None))
        dp_status = _extract_safe_status(dev)
        vac_caps = _extract_vacuum_capabilities(dev) if cat == "sd" else None
        vac_status = _extract_vacuum_status(dev) if cat == "sd" else None

        if dev_id in by_dev_id:
            existing = items[by_dev_id[dev_id]]
            existing["name"] = name
            existing["category"] = cat
            existing["device_type"] = dtype
            existing["supports_power"] = supports_power
            if existing.get("control_mode") == "smartlife_cloud":
                existing["ip"] = ""
                if not existing.get("power_code_custom"):
                    existing["power_code"] = power_code
                existing["cloud_switch_code"] = power_code
            existing["online"] = bool(online) if online is not None else None
            existing["is_on"] = is_on
            existing["dp_functions"] = dp_functions
            existing["dp_status_range"] = dp_status_range
            existing["dp_status"] = dp_status
            if cat == "sd":
                existing["vacuum_capabilities"] = vac_caps
                existing["vacuum_status"] = vac_status
            continue

        item_id = uuid.uuid4().hex[:10]
        new_entry: dict[str, Any] = {
            "id": item_id,
            "name": name,
            "device_id": dev_id,
            "ip": "",
            "version": "3.3",
            "category": cat,
            "device_type": dtype,
            "dp_switch": 1,
            "dp_brightness": 22,
            "power_code": power_code,
            "cloud_switch_code": power_code,
            "supports_power": supports_power,
            "online": bool(online) if online is not None else None,
            "is_on": is_on,
            "dp_functions": dp_functions,
            "dp_status_range": dp_status_range,
            "dp_status": dp_status,
            "aliases": [],
            "favorite": False,
            "control_mode": "smartlife_cloud",
        }
        if cat == "sd":
            new_entry["vacuum_capabilities"] = vac_caps
            new_entry["vacuum_status"] = vac_status
        items.append(new_entry)
        by_dev_id[dev_id] = len(items) - 1
        imported += 1

    _save_devices(items)
    return (imported, [_public_device(d) for d in items])


@router.post("/smartlife/qr/poll")
def smartlife_qr_poll(payload: SmartLifeQrPollRequest) -> dict[str, Any]:
    try:
        from tuya_sharing import LoginControl

        client_id = (payload.client_id or "").strip() or SMARTLIFE_CLIENT_ID_DEFAULT
        lc = LoginControl()
        ok, info = lc.login_result(payload.token.strip(), client_id, payload.user_code.strip())
        if not ok:
            msg = info.get("msg") if isinstance(info, dict) else str(info)
            return {"ok": True, "linked": False, "message": msg or "Esperando escaneo en Smart Life..."}

        if not isinstance(info, dict):
            return {"ok": False, "linked": False, "error": f"Respuesta inesperada de Smart Life: {type(info).__name__}"}

        sess = {
            "client_id": client_id,
            "user_code": payload.user_code.strip(),
            "terminal_id": info.get("terminal_id", ""),
            "endpoint": info.get("endpoint", ""),
            "token_info": {
                "t": info.get("t"),
                "uid": info.get("uid"),
                "expire_time": info.get("expire_time"),
                "access_token": info.get("access_token"),
                "refresh_token": info.get("refresh_token"),
            },
        }
        config_manager.set_secret(SMARTLIFE_SESSION_SECRET, json.dumps(sess))

        imported, devices = _sync_smartlife_devices()
        return {
            "ok": True,
            "linked": True,
            "imported": imported,
            "devices": devices,
        }
    except Exception as exc:
        logger.warning("Error verificando QR Smart Life: %s\n%s", exc, traceback.format_exc())
        return {"ok": False, "linked": False, "error": str(exc)}


@router.post("/smartlife/sync")
def smartlife_sync() -> dict[str, Any]:
    try:
        imported, devices = _sync_smartlife_devices()
        return {"ok": True, "imported": imported, "devices": devices}
    except Exception as exc:
        logger.warning("Error sincronizando dispositivos Smart Life: %s\n%s", exc, traceback.format_exc())
        return {"ok": False, "error": str(exc)}


@router.post("/smartlife/refresh")
def smartlife_refresh() -> dict[str, Any]:
    """Actualiza el estado real (online / is_on) de todos los dispositivos Smart Life."""
    return smartlife_sync()


@router.delete("/smartlife/unlink")
def smartlife_unlink() -> dict[str, Any]:
    config_manager.delete_secret(SMARTLIFE_SESSION_SECRET)
    return {"ok": True, "linked": False}


@router.get("/devices")
def list_devices() -> dict[str, Any]:
    return {"devices": [_public_device(d) for d in _load_devices()]}


@router.post("/devices", status_code=201)
def create_device(payload: TuyaDeviceCreate) -> dict[str, Any]:
    items = _load_devices()
    item_id = uuid.uuid4().hex[:10]
    data = payload.model_dump()
    local_key = data.pop("local_key", "").strip()
    entry = {"id": item_id, **data}
    if local_key:
        config_manager.set_secret(_key_secret_name(item_id), local_key)
    items.append(entry)
    _save_devices(items)
    return {"device": _public_device(entry)}


@router.put("/devices/{item_id}")
def update_device(item_id: str, payload: TuyaDeviceUpdate) -> dict[str, Any]:
    items = _load_devices()
    for idx, d in enumerate(items):
        if d["id"] == item_id:
            updates = payload.model_dump(exclude_none=True)
            local_key = updates.pop("local_key", None)
            if local_key is not None and local_key.strip():
                config_manager.set_secret(_key_secret_name(item_id), local_key.strip())
            items[idx] = {**d, **updates}
            _save_devices(items)
            return {"device": _public_device(items[idx])}
    raise HTTPException(status_code=404, detail="Dispositivo Tuya no encontrado.")


@router.delete("/devices/{item_id}")
def delete_device(item_id: str) -> dict[str, Any]:
    items = _load_devices()
    remaining = [d for d in items if d["id"] != item_id]
    if len(remaining) == len(items):
        raise HTTPException(status_code=404, detail="Dispositivo Tuya no encontrado.")
    config_manager.delete_secret(_key_secret_name(item_id))
    _save_devices(remaining)
    return {"deleted": item_id}


@router.post("/devices/{item_id}/power")
def power_device(item_id: str, payload: TuyaPowerRequest) -> dict[str, Any]:
    return set_tuya_power(item_id, payload.on)


@router.post("/devices/{item_id}/brightness")
def brightness_device(item_id: str, payload: TuyaBrightnessRequest) -> dict[str, Any]:
    return set_tuya_brightness(item_id, payload.level)


@router.get("/devices/{item_id}/status")
def status_device(item_id: str) -> dict[str, Any]:
    items = _load_devices()
    entry = next((d for d in items if d["id"] == item_id), None)
    if entry is None:
        raise HTTPException(status_code=404, detail="Dispositivo Tuya no encontrado.")
    try:
        dev = _build_tuya_client(entry)
        st = dev.status()
        dps = st.get("dps", {}) if isinstance(st, dict) else {}
        dp_key = str(entry.get("dp_switch", 1))
        return {"ok": True, "online": bool(dps), "on": dps.get(dp_key), "dps": dps}
    except Exception as exc:
        return {"ok": False, "online": False, "error": str(exc)}


@router.post("/scan")
def scan_lan() -> dict[str, Any]:
    try:
        import tinytuya

        found = tinytuya.deviceScan(verbose=False, maxretry=2)
        results = []
        for ip, info in (found or {}).items():
            results.append(
                {
                    "ip": ip,
                    "device_id": info.get("gwId") or info.get("id") or "",
                    "version": str(info.get("version") or "3.3"),
                    "product_key": info.get("productKey") or "",
                }
            )
        return {"ok": True, "found": results}
    except Exception as exc:
        return {"ok": False, "found": [], "error": str(exc)}


@router.post("/import-json")
def import_tuya_json(payload: TuyaImportRequest) -> dict[str, Any]:
    items = _load_devices()
    imported = 0
    for raw in payload.devices:
        name = str(raw.get("name") or raw.get("id") or "Dispositivo Tuya").strip()
        dev_id = str(raw.get("id") or raw.get("device_id") or "").strip()
        ip = str(raw.get("ip") or "").strip()
        key = str(raw.get("key") or raw.get("local_key") or "").strip()
        ver = str(raw.get("version") or "3.3")
        if ver not in ("3.1", "3.3", "3.4", "3.5"):
            ver = "3.3"
        if not dev_id:
            continue
        item_id = uuid.uuid4().hex[:10]
        if key:
            config_manager.set_secret(_key_secret_name(item_id), key)
        items.append(
            {
                "id": item_id,
                "name": name,
                "device_id": dev_id,
                "ip": ip or "0.0.0.0",
                "version": ver,
                "device_type": "light",
                "dp_switch": 1,
                "dp_brightness": 22,
                "aliases": [],
                "favorite": False,
            }
        )
        imported += 1
    _save_devices(items)
    return {"ok": True, "imported": imported, "devices": [_public_device(d) for d in items]}


def control_tuya_device(name: str, on: bool, brightness: int | None = None) -> dict[str, Any]:
    """Enciende, apaga o ajusta el brillo de un dispositivo Tuya/Smart Life local por su nombre."""
    needle = name.strip().lower()
    for d in _load_devices():
        candidates = [d["name"].lower()] + [a.lower() for a in d.get("aliases", [])]
        if any(needle in c or c in needle for c in candidates):
            res = set_tuya_power(d["id"], on)
            if brightness is not None and on:
                set_tuya_brightness(d["id"], brightness)
            return res
    return {"ok": False, "error": f"No encontré el dispositivo Tuya '{name}'."}


TOOLS = [control_tuya_device]
LOCAL_HANDLERS = {"control_tuya_device": control_tuya_device}

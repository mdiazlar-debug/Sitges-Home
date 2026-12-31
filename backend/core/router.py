"""Hybrid command router: Layer 1 (local, 0 tokens, voseo + neutral Spanish) + Explicit AI + Layer 2 (default AI Function Calling)."""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, Callable

from backend.core.ai_providers import ai_provider_manager
from backend.core.config import config_manager
from backend.core.fixture_loader import fixture_loader
from backend.core.os_adapter import os_adapter
from backend.core.voice_engine import normalize_spanish

logger = logging.getLogger("sitges_home.router")

SHUTDOWN_CONFIRMATION_MESSAGE = "Si apago la computadora, Sitges Home no podrá contestar más."

# Tabla de referencia rápida de comandos Capa 1 (voseo + español neutro)
LAYER1_REFERENCE: list[dict[str, Any]] = [
    {
        "category": "Reproducción",
        "examples": ["pausá / pausa / poné pausa", "seguí / sigue / reanudá", "adelantá 10 / retrocedé 10", "siguiente / anterior"],
        "action": "Windows SMTC + fallback SendInput",
    },
    {
        "category": "Volumen",
        "examples": ["subí el volumen / sube el volumen", "bajá el volumen / baja el volumen", "poné volumen en 40", "silenciá / sacá el silencio"],
        "action": "Volumen maestro PC (pycaw)",
    },
    {
        "category": "Apps y Webs",
        "examples": ["abrí Vidbox / abre Vidbox", "poné 1Tube / lanzá 1Tube"],
        "action": "Lanzador multi-monitor",
    },
    {
        "category": "Energía y PC",
        "examples": ["mantené la compu despierta", "desactivá mantener despierta", "apagá la compu (requiere confirmación)"],
        "action": "Keep-Awake / Apagado seguro",
    },
]


class HybridRouter:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._pending_shutdown_until: float = 0.0
        self._custom_local_matchers: list[Callable[[str, bool], dict[str, Any] | None]] = []

    def register_local_matcher(self, matcher: Callable[[str, bool], dict[str, Any] | None]) -> None:
        """Hook limpio para que los fixtures de Fase 3 (domótica, escenas, timers) sumen reglas Capa 1."""
        self._custom_local_matchers.append(matcher)

    def has_pending_shutdown(self) -> bool:
        with self._lock:
            return time.monotonic() < self._pending_shutdown_until

    def confirm_shutdown(self, confirmed: bool, simulate: bool = False) -> dict[str, Any]:
        with self._lock:
            self._pending_shutdown_until = 0.0
        if not confirmed:
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "shutdown_cancelled",
                "response": "Cancelado. La computadora seguirá encendida.",
                "spoken_response": "Cancelado, no apago la computadora.",
            }
        if simulate:
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "shutdown_confirmed_simulated",
                "response": "Confirmación recibida (modo simulación, no se apagó la PC).",
                "spoken_response": "Apagado simulado.",
            }
        res = os_adapter.power_action("shutdown")
        return {
            "ok": bool(res.get("ok")),
            "layer": "layer1",
            "intent": "shutdown_confirmed",
            "result": res,
            "response": "Apagando la computadora en 5 segundos.",
            "spoken_response": "Apagando la computadora.",
        }

    def route(self, text: str, simulate: bool = False) -> dict[str, Any]:
        raw = text.strip()
        norm = normalize_spanish(raw)
        if not norm:
            return {"ok": False, "layer": "none", "response": "No se recibió ninguna orden."}

        # 0. Si hay confirmación de apagado pendiente
        if self.has_pending_shutdown():
            if re.search(r"\b(si|confirmo|confirmar|hacelo|hazlo|dale|apagala|apaga)\b", norm):
                return self.confirm_shutdown(True, simulate=simulate)
            if re.search(r"\b(no|cancela|cancelar|dejalo|parar|mejor no)\b", norm):
                return self.confirm_shutdown(False, simulate=simulate)

        # 1. Ruteo explícito a IA por prefijo configurable ("consultá a gemini ...")
        explicit = self._match_explicit_ai(raw, norm, simulate=simulate)
        if explicit is not None:
            return explicit

        # 2. Capa 1 local (0 tokens)
        local = self._match_layer1(raw, norm, simulate=simulate)
        if local is not None:
            return local

        # 3. Hooks de fixtures (Fase 3: domótica, escenas, timers)
        for matcher in self._custom_local_matchers:
            matched = matcher(norm, simulate)
            if matched is not None:
                return matched

        # 4. Capa 2: IA predeterminada con Function Calling
        return self._route_layer2(raw, simulate=simulate)

    def _match_explicit_ai(self, raw: str, norm: str, simulate: bool) -> dict[str, Any] | None:
        ai_info = ai_provider_manager.list_providers()
        prefixes = sorted(
            [normalize_spanish(p) for p in ai_info["explicit_prefixes"] if p.strip()],
            key=len,
            reverse=True,
        )

        matched_prefix: str | None = None
        remainder = ""
        for prefix in prefixes:
            if norm.startswith(prefix + " "):
                matched_prefix = prefix
                remainder = norm[len(prefix) :].strip()
                break

        if not matched_prefix or not remainder:
            return None

        # Buscar alias de proveedor al comienzo del resto
        matched_provider: dict[str, Any] | None = None
        matched_alias: str | None = None
        question = remainder

        for prov in ai_info["providers"]:
            aliases = sorted(
                [normalize_spanish(a) for a in prov.get("aliases", []) if a.strip()] + [prov["id"]],
                key=len,
                reverse=True,
            )
            for alias in aliases:
                if remainder == alias or remainder.startswith(alias + " "):
                    matched_provider = prov
                    matched_alias = alias
                    question = remainder[len(alias) :].strip()
                    break
            if matched_provider:
                break

        if matched_provider is None:
            return None

        if not question:
            question = raw

        if simulate:
            return {
                "ok": True,
                "layer": "explicit_ai",
                "simulated": True,
                "prefix_matched": matched_prefix,
                "alias_matched": matched_alias,
                "provider_id": matched_provider["id"],
                "provider_name": matched_provider["name"],
                "has_key": matched_provider["has_key"],
                "requires_key": matched_provider["requires_key"],
                "question": question,
                "response": (
                    f"Ruteo explícito detectado → {matched_provider['name']} "
                    f"(prefijo '{matched_prefix}', alias '{matched_alias}'). Pregunta: \"{question}\""
                ),
            }

        if matched_provider["requires_key"] and not matched_provider["has_key"]:
            default_id = ai_info["default_provider"]
            default_prov = ai_provider_manager.get_provider(default_id)
            default_name = default_prov["name"] if default_prov else default_id
            msg = (
                f"{matched_provider['name']} no tiene clave configurada. "
                f"Podés configurarla en Voz e IAs o consultarle a {default_name}."
            )
            return {
                "ok": False,
                "layer": "explicit_ai",
                "missing_key": True,
                "provider_id": matched_provider["id"],
                "fallback_provider": default_id,
                "response": msg,
                "spoken_response": msg,
            }

        res = ai_provider_manager.query(provider_id=matched_provider["id"], prompt=question)
        return {
            "ok": bool(res.get("ok")),
            "layer": "explicit_ai",
            "provider_id": matched_provider["id"],
            "provider_name": matched_provider["name"],
            "question": question,
            "response": res.get("text") or res.get("error") or "Sin respuesta.",
            "spoken_response": res.get("text") or res.get("error") or "",
            "latency_ms": res.get("latency_ms"),
        }

    def _match_layer1(self, raw: str, norm: str, simulate: bool) -> dict[str, Any] | None:
        # --- Apagado de PC (confirmación explícita obligatoria) ---
        if re.search(r"\b(apaga|apagar)\b.*\b(compu|computadora|pc|notebook|equipo)\b", norm):
            if not simulate:
                with self._lock:
                    self._pending_shutdown_until = time.monotonic() + 25.0
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "shutdown_confirm_required",
                "requires_confirmation": True,
                "confirmation_action": "shutdown",
                "simulated": simulate,
                "response": SHUTDOWN_CONFIRMATION_MESSAGE,
                "spoken_response": SHUTDOWN_CONFIRMATION_MESSAGE,
            }

        # --- Keep-Awake ---
        if re.search(r"\b(desactiva|desactivar|apaga|apagar|quita|quitar)\b.*\b(despierta|keep awake)\b", norm):
            res = {"simulated": True} if simulate else os_adapter.set_keep_awake(enabled=False)
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "keep_awake_off",
                "simulated": simulate,
                "result": res,
                "response": "Modo mantener PC despierta desactivado.",
                "spoken_response": "Listo, ya desactivé mantener la compu despierta.",
            }
        if re.search(r"\b(mantene|manten|mantener|activa|activar)\b.*\b(despierta|keep awake)\b", norm):
            res = {"simulated": True} if simulate else os_adapter.set_keep_awake(enabled=True)
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "keep_awake_on",
                "simulated": simulate,
                "result": res,
                "response": "Modo mantener PC despierta activado.",
                "spoken_response": "Listo, mantengo la compu despierta.",
            }

        # --- Volumen (voseo + neutro) ---
        vol_set = re.search(r"\b(?:volumen|sonido)\s*(?:en|a|al)?\s*(\d{1,3})\b", norm)
        if vol_set:
            lvl = max(0, min(100, int(vol_set.group(1))))
            res = {"simulated": True, "level": lvl} if simulate else os_adapter.set_volume(lvl)
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "volume_set",
                "params": {"level": lvl},
                "simulated": simulate,
                "result": res,
                "response": f"Volumen ajustado al {lvl}%.",
                "spoken_response": f"Volumen en {lvl} por ciento.",
            }

        if re.search(r"\b(saca|sacar|quita|quitar|desactiva|desactivar)\b.*\b(silencio|mute)\b", norm) or re.search(
            r"\b(desmutea|desmutear)\b", norm
        ):
            res = {"simulated": True, "muted": False} if simulate else os_adapter.set_mute(False)
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "volume_unmute",
                "simulated": simulate,
                "result": res,
                "response": "Silencio desactivado.",
                "spoken_response": "Sonido restaurado.",
            }

        if re.search(r"\b(silencia|silenciar|mutea|mutear|sin sonido)\b", norm):
            res = {"simulated": True, "muted": True} if simulate else os_adapter.set_mute(True)
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "volume_mute",
                "simulated": simulate,
                "result": res,
                "response": "Audio silenciado.",
                "spoken_response": "",
            }

        if re.search(r"\b(subi|sube|subir|aumenta|aumentar|mas)\b.*\b(volumen|sonido)\b", norm):
            num_m = re.search(r"\b(\d{1,2})\b", norm)
            delta = int(num_m.group(1)) if num_m else 10
            if simulate:
                res = {"simulated": True, "delta": delta}
                msg = f"Subiendo volumen +{delta}%."
            else:
                cur = int(os_adapter.get_volume().get("level", 50))
                res = os_adapter.set_volume(min(100, cur + delta))
                msg = f"Volumen en {res['level']}%."
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "volume_up",
                "params": {"delta": delta},
                "simulated": simulate,
                "result": res,
                "response": msg,
                "spoken_response": msg,
            }

        if re.search(r"\b(baja|bajar|disminui|disminuye|menos)\b.*\b(volumen|sonido)\b", norm):
            num_m = re.search(r"\b(\d{1,2})\b", norm)
            delta = int(num_m.group(1)) if num_m else 10
            if simulate:
                res = {"simulated": True, "delta": -delta}
                msg = f"Bajando volumen -{delta}%."
            else:
                cur = int(os_adapter.get_volume().get("level", 50))
                res = os_adapter.set_volume(max(0, cur - delta))
                msg = f"Volumen en {res['level']}%."
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "volume_down",
                "params": {"delta": delta},
                "simulated": simulate,
                "result": res,
                "response": msg,
                "spoken_response": msg,
            }

        # --- Reproducción multimedia (SMTC + SendInput fallback) ---
        seek_fwd = re.search(r"\b(adelanta|adelantar|avanza|avanzar)\b(?:\s+(\d{1,3}))?", norm)
        if seek_fwd:
            secs = int(seek_fwd.group(2)) if seek_fwd.group(2) else 10
            res = {"simulated": True, "seconds": secs} if simulate else os_adapter.seek_relative(secs)
            ok = True if simulate else bool(res.get("ok"))
            msg = f"Adelantando {secs} segundos." if ok else str(res.get("error") or "No se pudo adelantar.")
            return {
                "ok": ok,
                "layer": "layer1",
                "intent": "media_seek_forward",
                "params": {"seconds": secs},
                "simulated": simulate,
                "result": res,
                "response": msg,
                "spoken_response": "" if ok else msg,
            }

        seek_bwd = re.search(r"\b(retrocede|retroceder|volve|vuelve|atrasa|atrasar)\b(?:\s+(\d{1,3}))?", norm)
        if seek_bwd:
            secs = int(seek_bwd.group(2)) if seek_bwd.group(2) else 10
            res = {"simulated": True, "seconds": -secs} if simulate else os_adapter.seek_relative(-secs)
            ok = True if simulate else bool(res.get("ok"))
            msg = f"Retrocediendo {secs} segundos." if ok else str(res.get("error") or "No se pudo retroceder.")
            return {
                "ok": ok,
                "layer": "layer1",
                "intent": "media_seek_backward",
                "params": {"seconds": -secs},
                "simulated": simulate,
                "result": res,
                "response": msg,
                "spoken_response": "" if ok else msg,
            }

        if re.search(r"\b(pausa|pausar|pone pausa|pon pausa|detene|deten)\b", norm):
            res = {"simulated": True} if simulate else os_adapter.send_media_key("play_pause")
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "media_pause",
                "simulated": simulate,
                "result": res,
                "response": "Reproducción en pausa.",
                "spoken_response": "",
            }

        if re.search(r"\b(segui|sigue|reanuda|reanudar|play|reproduci|reproducir)\b", norm):
            res = {"simulated": True} if simulate else os_adapter.send_media_key("play_pause")
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "media_play",
                "simulated": simulate,
                "result": res,
                "response": "Reanudando reproducción.",
                "spoken_response": "",
            }

        if re.search(r"\b(siguiente|proximo|proxima)\b", norm):
            res = {"simulated": True} if simulate else os_adapter.send_media_key("next")
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "media_next",
                "simulated": simulate,
                "result": res,
                "response": "Pasando al siguiente.",
                "spoken_response": "",
            }

        if re.search(r"\b(anterior)\b", norm):
            res = {"simulated": True} if simulate else os_adapter.send_media_key("previous")
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "media_previous",
                "simulated": simulate,
                "result": res,
                "response": "Volviendo al anterior.",
                "spoken_response": "",
            }

        # --- Lanzador de Apps y Webs (voseo + neutro) ---
        app_m = re.match(r"^(?:abri|abre|abrir|pone|ponme|pon|lanza|lanzar)\s+(.+)$", norm)
        if app_m:
            app_query = app_m.group(1).strip()
            from backend.fixtures.launcher.fixture import _load_apps, launch_app_entry

            for entry in _load_apps():
                ename = normalize_spanish(entry["name"])
                eid = normalize_spanish(entry["id"])
                if app_query in ename or ename in app_query or app_query == eid:
                    res = {"simulated": True, "app": entry["name"]} if simulate else launch_app_entry(entry)
                    return {
                        "ok": True,
                        "layer": "layer1",
                        "intent": "launch_app",
                        "params": {"app_id": entry["id"], "app_name": entry["name"]},
                        "simulated": simulate,
                        "result": res,
                        "response": f"Abriendo {entry['name']}.",
                        "spoken_response": f"Abriendo {entry['name']}.",
                    }

        return None

    def _route_layer2(self, raw: str, simulate: bool) -> dict[str, Any]:
        ai_cfg = config_manager.get_section("ai")
        default_id = ai_cfg.get("default_provider", "gemini")
        prov = ai_provider_manager.get_provider(default_id)

        if simulate:
            return {
                "ok": True,
                "layer": "layer2",
                "simulated": True,
                "provider_id": default_id,
                "provider_name": prov["name"] if prov else default_id,
                "tools_available": [fn.__name__ for fn in fixture_loader.get_active_tools()],
                "response": (
                    f"No coincidió con Capa 1 local → se enviaría a Capa 2 ({prov['name'] if prov else default_id}) "
                    "con Function Calling."
                ),
            }

        tools = fixture_loader.get_active_tools()
        res = ai_provider_manager.query(provider_id=default_id, prompt=raw, tools=tools)
        return {
            "ok": bool(res.get("ok")),
            "layer": "layer2",
            "provider_id": default_id,
            "provider_name": prov["name"] if prov else default_id,
            "response": res.get("text") or res.get("error") or "No pude procesar esa consulta.",
            "spoken_response": res.get("text") or res.get("error") or "",
            "tool_calls_executed": res.get("tool_calls_executed", []),
            "latency_ms": res.get("latency_ms"),
        }


hybrid_router = HybridRouter()

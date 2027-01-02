"""Hybrid command router: Layer 1 (local, 0 tokens, voseo + neutral Spanish, phonetic fuzzy matching) + Explicit AI + Layer 2 (default AI Function Calling)."""

from __future__ import annotations

import logging
import re
import threading
import time
from difflib import SequenceMatcher
from typing import Any, Callable

from backend.core.ai_providers import ai_provider_manager, build_voice_system_prompt
from backend.core.config import config_manager
from backend.core.fixture_loader import fixture_loader
from backend.core.os_adapter import os_adapter
from backend.core.scheduler import automation_manager
from backend.core.voice_engine import normalize_spanish
from backend.core.weather import weather_service

logger = logging.getLogger("sitges_home.router")

SHUTDOWN_CONFIRMATION_MESSAGE = "Si apago la computadora, Sitges Home no podrá contestar más."

NO_AI_CONFIGURED_MESSAGE = (
    "No hay un proveedor de IA configurado para responder esta consulta (Capa 2). "
    "Podés cargar una API Key (ej. Gemini/Groq) o usar Ollama local en Voz e IAs → Proveedores de IA. "
    "(El TTS offline Piper solo lee texto en voz alta, no genera respuestas.)"
)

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
        "category": "Domótica y TV",
        "examples": ["prendé la luz del living", "apaga el velador", "poné velador al 40%", "subí el volumen de la tele"],
        "action": "Tuya LAN / Sonoff / TV / WoL / HA",
    },
    {
        "category": "Escenas y Temporizadores",
        "examples": ["activá modo cine", "poné un temporizador de 10 minutos para el riego", "apagá velador en 20 minutos", "cancelá el temporizador"],
        "action": "Escenas y Scheduler SQLite",
    },
    {
        "category": "Radios y Ambiente",
        "examples": ["poné ruido de lluvia", "poné fogata / chimenea", "poné ruido blanco / rosa / marrón / viento", "poné [nombre de radio]", "apagá la radio en 30 minutos", "detené la radio"],
        "action": "Sonidos offline (Web Audio) y Radios guardadas",
    },
    {
        "category": "Energía y PC",
        "examples": ["mantené la compu despierta", "desactivá mantener despierta", "apagá la compu (requiere confirmación)"],
        "action": "Keep-Awake / Apagado seguro",
    },
]


_SPANISH_UNITS: dict[str, int] = {
    "un": 1,
    "uno": 1,
    "una": 1,
    "dos": 2,
    "tres": 3,
    "cuatro": 4,
    "cinco": 5,
    "seis": 6,
    "siete": 7,
    "ocho": 8,
    "nueve": 9,
    "diez": 10,
    "once": 11,
    "doce": 12,
    "trece": 13,
    "catorce": 14,
    "quince": 15,
    "dieciseis": 16,
    "diecisiete": 17,
    "dieciocho": 18,
    "diecinueve": 19,
    "veinte": 20,
    "veintiun": 21,
    "veintiuno": 21,
    "veintiuna": 21,
    "veintidos": 22,
    "veintitres": 23,
    "veinticuatro": 24,
    "veinticinco": 25,
    "veintiseis": 26,
    "veintisiete": 27,
    "veintiocho": 28,
    "veintinueve": 29,
}

_SPANISH_TENS: dict[str, int] = {
    "treinta": 30,
    "cuarenta": 40,
    "cincuenta": 50,
    "sesenta": 60,
    "setenta": 70,
    "ochenta": 80,
    "noventa": 90,
}


def normalize_spanish_time_numbers(norm: str) -> str:
    """Convierte expresiones de tiempo y números en español a dígitos para temporizadores.
    Ej: 'un minuto' -> '1 minuto', 'media hora' -> '30 minutos', 'treinta y cinco minutos' -> '35 minutos'.
    """
    s = norm

    # Expresiones idiomáticas de fracciones de hora
    s = re.sub(r"\b(?:una\s+)?hora\s+y\s+media\b", "90 minutos", s)
    s = re.sub(r"\btres\s+cuartos\s+de\s+hora\b", "45 minutos", s)
    s = re.sub(r"\b(?:un\s+)?cuarto\s+de\s+hora\b", "15 minutos", s)
    s = re.sub(r"\bmedia\s+hora\b", "30 minutos", s)
    s = re.sub(r"\bmedio\s+minuto\b", "30 segundos", s)

    # Compuestos "treinta y cinco" .. "noventa y nueve" seguidos de unidad de tiempo
    tens_pat = "|".join(_SPANISH_TENS.keys())
    units_1_9 = "un|uno|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve"

    def _repl_compound(m: re.Match[str]) -> str:
        val = _SPANISH_TENS[m.group(1)] + _SPANISH_UNITS[m.group(2)]
        return f"{val} {m.group(3)}"

    s = re.sub(
        rf"\b({tens_pat})\s+y\s+({units_1_9})\s+(segundos?|minutos?|horas?)\b",
        _repl_compound,
        s,
    )

    # Simples ("un", "dos", ..., "veintinueve", "treinta", ..., "noventa") seguidos de unidad de tiempo
    all_words = {**_SPANISH_UNITS, **_SPANISH_TENS}
    single_pat = "|".join(sorted(all_words.keys(), key=len, reverse=True))

    def _repl_single(m: re.Match[str]) -> str:
        return f"{all_words[m.group(1)]} {m.group(2)}"

    s = re.sub(
        rf"\b({single_pat})\s+(segundos?|minutos?|horas?)\b",
        _repl_single,
        s,
    )

    # "N horas y media" -> (N*60 + 30) minutos
    def _repl_hours_half(m: re.Match[str]) -> str:
        mins = int(m.group(1)) * 60 + 30
        return f"{mins} minutos"

    s = re.sub(r"\b(\d+)\s+horas?\s+y\s+media\b", _repl_hours_half, s)
    return s


def phonetic_spanish_key(text: str) -> str:
    """Normalización fonética básica del español para tolerar errores de transcripción STT."""
    s = normalize_spanish(text)
    s = s.replace("v", "b")
    s = s.replace("ll", "y")
    s = s.replace("qu", "k")
    s = re.sub(r"c([ei])", r"s\1", s)
    s = s.replace("z", "s")
    s = s.replace("h", "")
    s = s.replace("ie", "i")
    s = s.replace("ee", "i")
    s = s.replace("ph", "f")
    s = re.sub(r"([a-z])\1+", r"\1", s)
    return s


def fuzzy_match_best(
    query: str,
    candidates: list[tuple[Any, list[str]]],
    threshold: float = 0.76,
) -> tuple[Any | None, str | None, float]:
    """Busca el mejor candidato comparando con espacios, sin espacios y clave fonética."""
    q_norm = normalize_spanish(query)
    if not q_norm:
        return (None, None, 0.0)
    q_compact = q_norm.replace(" ", "")
    q_phon = phonetic_spanish_key(q_norm).replace(" ", "")

    best_item = None
    best_label = None
    best_score = 0.0

    for item, names in candidates:
        for raw_name in names:
            c_norm = normalize_spanish(raw_name)
            if not c_norm:
                continue
            c_compact = c_norm.replace(" ", "")
            c_phon = phonetic_spanish_key(c_norm).replace(" ", "")

            if q_norm == c_norm or q_compact == c_compact:
                return (item, raw_name, 1.0)
            if len(c_compact) >= 4 and (c_compact in q_compact or q_compact in c_compact):
                score = 0.94
            else:
                r1 = SequenceMatcher(None, q_norm, c_norm).ratio()
                r2 = SequenceMatcher(None, q_compact, c_compact).ratio()
                r3 = SequenceMatcher(None, q_phon, c_phon).ratio()
                score = max(r1, r2, r3)

            if score > best_score:
                best_score = score
                best_item = item
                best_label = raw_name

    if best_score >= threshold:
        return (best_item, best_label, round(best_score, 3))
    return (None, None, round(best_score, 3))


def _strip_wake_prefix(norm: str) -> str:
    voice_cfg = config_manager.get_section("voice")
    prefixes = [normalize_spanish(str(voice_cfg.get("wake_word", "")))]
    prefixes.extend(normalize_spanish(str(a)) for a in (voice_cfg.get("wake_word_aliases") or []))
    prefixes = sorted([p for p in set(prefixes) if p], key=len, reverse=True)
    for pref in prefixes:
        if norm.startswith(pref + " "):
            return norm[len(pref) :].strip()
    return norm


def _collect_all_domotics_candidates() -> list[tuple[dict[str, Any], list[str]]]:
    candidates: list[tuple[dict[str, Any], list[str]]] = []
    try:
        from backend.fixtures.tuya_lan.fixture import _load_devices as load_tuya

        for d in load_tuya():
            candidates.append(({"provider": "tuya_lan", **d}, [d["name"]] + list(d.get("aliases", []))))
    except Exception:
        pass
    try:
        from backend.fixtures.sonoff_lan.fixture import _load_devices as load_sonoff

        for d in load_sonoff():
            candidates.append(({"provider": "sonoff_lan", **d}, [d["name"]] + list(d.get("aliases", []))))
    except Exception:
        pass
    try:
        from backend.fixtures.wake_on_lan.fixture import _load_devices as load_wol

        for d in load_wol():
            candidates.append(({"provider": "wake_on_lan", **d}, [d["name"]] + list(d.get("aliases", []))))
    except Exception:
        pass
    try:
        from backend.fixtures.android_tv.fixture import _load_tvs

        for t in _load_tvs():
            candidates.append(({"provider": "android_tv", **t}, [t["name"]] + list(t.get("aliases", []))))
    except Exception:
        pass
    try:
        if fixture_loader.get_fixture("home_assistant") and fixture_loader.get_fixture("home_assistant").enabled:  # type: ignore[union-attr]
            from backend.fixtures.home_assistant.fixture import _load_ha_data

            for ent in _load_ha_data().get("entities", []):
                candidates.append(
                    ({"provider": "home_assistant", "id": ent["entity_id"], **ent}, [ent["name"], ent["entity_id"]] + list(ent.get("aliases", [])))
                )
    except Exception:
        pass
    return candidates


def _execute_domotics_power(device: dict[str, Any], on: bool, brightness: int | None = None) -> dict[str, Any]:
    prov = device.get("provider")
    if prov == "tuya_lan":
        from backend.fixtures.tuya_lan.fixture import set_tuya_brightness, set_tuya_power

        res = set_tuya_power(device["id"], on)
        if brightness is not None and on:
            set_tuya_brightness(device["id"], brightness)
        return res
    if prov == "sonoff_lan":
        from backend.fixtures.sonoff_lan.fixture import set_sonoff_power

        return set_sonoff_power(device["id"], on)
    if prov == "wake_on_lan":
        if not on:
            return {"ok": False, "error": "Wake-on-LAN solo soporta encender equipos."}
        from backend.fixtures.wake_on_lan.fixture import wake_device

        return wake_device(device["id"])
    if prov == "android_tv":
        import asyncio
        from backend.fixtures.android_tv.fixture import send_tv_key_async

        return asyncio.run(send_tv_key_async(device["id"], "POWER"))
    if prov == "home_assistant":
        from backend.fixtures.home_assistant.fixture import call_ha_entity_action

        return call_ha_entity_action(device["id"], "turn_on" if on else "turn_off", brightness)
    return {"ok": False, "error": f"Proveedor domótico no soportado: {prov}"}


class HybridRouter:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._pending_shutdown_until: float = 0.0
        self._custom_local_matchers: list[Callable[[str, bool], dict[str, Any] | None]] = []

    def register_local_matcher(self, matcher: Callable[[str, bool], dict[str, Any] | None]) -> None:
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

    def _attach_overlay_branding(self, result: dict[str, Any]) -> dict[str, Any]:
        layer = result.get("layer")
        if layer == "layer1":
            result["source_layer"] = "layer1"
            result["provider_id"] = None
            result["provider_label"] = "Capa 1 · Local"
            result["accent_color"] = ai_provider_manager.get_layer1_overlay_color()
        elif layer in ("layer2", "explicit_ai"):
            actual_pid = result.get("provider_id")
            short_name = ai_provider_manager.get_provider_short_label(actual_pid)
            used_fb = bool(result.get("used_fallback"))
            result["source_layer"] = "layer2"
            result["provider_label"] = f"{short_name} · Respaldo" if used_fb else short_name
            result["accent_color"] = ai_provider_manager.get_provider_overlay_color(actual_pid)
        return result

    def route(self, text: str, simulate: bool = False) -> dict[str, Any]:
        raw = text.strip()
        norm = _strip_wake_prefix(normalize_spanish(raw))
        if not norm:
            return {"ok": False, "layer": "none", "clean_text": "", "response": "No se recibió ninguna orden."}

        # 0. Si hay confirmación de apagado pendiente
        if self.has_pending_shutdown():
            if re.search(r"\b(si|confirmo|confirmar|hacelo|hazlo|dale|apagala|apaga)\b", norm):
                return self._attach_overlay_branding(self.confirm_shutdown(True, simulate=simulate))
            if re.search(r"\b(no|cancela|cancelar|dejalo|parar|mejor no)\b", norm):
                return self._attach_overlay_branding(self.confirm_shutdown(False, simulate=simulate))

        # 1. Ruteo explícito a IA por prefijo configurable ("consultá a gemini ...")
        explicit = self._match_explicit_ai(raw, norm, simulate=simulate)
        if explicit is not None:
            explicit["clean_text"] = norm
            return self._attach_overlay_branding(explicit)

        # 2. Capa 1 local (0 tokens)
        local = self._match_layer1(raw, norm, simulate=simulate)
        if local is not None:
            local["clean_text"] = norm
            return self._attach_overlay_branding(local)

        # 3. Hooks adicionales
        for matcher in self._custom_local_matchers:
            matched = matcher(norm, simulate)
            if matched is not None:
                matched["clean_text"] = norm
                return self._attach_overlay_branding(matched)

        # 4. Capa 2: IA predeterminada con Function Calling
        layer2 = self._route_layer2(raw, simulate=simulate)
        layer2["clean_text"] = norm
        return self._attach_overlay_branding(layer2)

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

        res = ai_provider_manager.query_with_fallback(prompt=question, preferred_provider=matched_provider["id"])
        notices = list(res.get("fallback_notices") or [])
        body_text = res.get("text") or res.get("error") or "Sin respuesta."
        spoken_text = body_text
        if notices and config_manager.get_section("ai").get("fallback_tts_notice", True) and res.get("ok"):
            spoken_text = f"{notices[-1]} {body_text}"
        return {
            "ok": bool(res.get("ok")),
            "layer": "explicit_ai",
            "provider_id": res.get("provider") or matched_provider["id"],
            "provider_name": res.get("provider_name") or matched_provider["name"],
            "question": question,
            "response": body_text,
            "spoken_response": spoken_text,
            "fallback_notices": notices,
            "used_fallback": bool(res.get("used_fallback")),
            "ollama_suggestion": res.get("ollama_suggestion"),
            "latency_ms": res.get("latency_ms"),
        }

    def _match_layer1(self, raw: str, norm: str, simulate: bool) -> dict[str, Any] | None:
        # --- 1. Apagado de PC (confirmación explícita EXCLUSIVA e intacta) ---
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

        # --- 1.5 Aspiradora robot (categoría Tuya sd) ---
        if re.search(r"\b(aspiradora|gadnic|robot)\b", norm):
            try:
                from backend.fixtures.tuya_lan.fixture import execute_vacuum_action, list_vacuums

                vacuums = list_vacuums(refresh=False)
            except Exception:
                vacuums = []

            if vacuums:
                vac_name = vacuums[0]["name"]
                vac_action: str | None = None
                vac_msg = ""
                if re.search(r"\b(carga|cargar|base|volve|volver|volvela|mandala|manda)\b", norm) and re.search(
                    r"\b(carga|cargar|base)\b", norm
                ):
                    vac_action = "charge"
                    vac_msg = f"Mandando a cargar a {vac_name}."
                elif re.search(r"\b(busca|buscar|buscala|donde esta|ubicacion|encontra)\b", norm):
                    vac_action = "seek"
                    vac_msg = f"Haciendo sonar a {vac_name} para ubicarla."
                elif re.search(r"\b(pausa|pausar|pausala|frena|frenar|detene|detener|para|parar)\b", norm):
                    vac_action = "pause"
                    vac_msg = f"Pausando {vac_name}."
                elif re.search(r"\b(limpia|limpiar|pone|poner|encende|encender|prende|prender|inicia|iniciar|arranca)\b", norm):
                    vac_action = "start"
                    vac_msg = f"Poniendo a limpiar {vac_name}."

                if vac_action:
                    if simulate:
                        return {
                            "ok": True,
                            "layer": "layer1",
                            "intent": f"vacuum_{vac_action}",
                            "simulated": True,
                            "response": vac_msg,
                            "spoken_response": vac_msg,
                        }
                    res = execute_vacuum_action(vac_action, vacuums[0]["id"])
                    ok = bool(res.get("ok"))
                    text = vac_msg if ok else (res.get("error") or f"No pude controlar {vac_name}.")
                    return {
                        "ok": ok,
                        "layer": "layer1",
                        "intent": f"vacuum_{vac_action}",
                        "simulated": False,
                        "response": text,
                        "spoken_response": text,
                        "result": res,
                    }

        # --- 1.8 Radios en vivo y Sonidos ambiente (Capa 1 local) ---
        radio_time_norm = normalize_spanish_time_numbers(norm)
        radio_sleep_m = re.match(
            r"^(?:apaga|apagar|detene|detener|para|parar)\s+(?:la\s+|el\s+)?(?:radio|sonido|ruido|ambiente)(?:\s+ambiente)?\s+en\s+(\d+)\s+(segundos?|minutos?|horas?)$",
            radio_time_norm,
        )
        if radio_sleep_m:
            amount = int(radio_sleep_m.group(1))
            unit = radio_sleep_m.group(2)
            mins = amount * 60.0 if unit.startswith("hora") else (amount / 60.0 if unit.startswith("segundo") else float(amount))
            res: dict[str, Any] = {"simulated": True, "minutes": mins}
            if not simulate:
                import asyncio
                from backend.core.radio_ambient import radio_ambient_manager

                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(radio_ambient_manager.set_sleep_timer(mins))
                except RuntimeError:
                    asyncio.run(radio_ambient_manager.set_sleep_timer(mins))
                res = radio_ambient_manager.get_state()
            msg = f"Programado: la radio se apagará suavemente en {amount} {unit}."
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "radio_sleep_timer",
                "params": {"minutes": mins},
                "simulated": simulate,
                "result": res,
                "response": msg,
                "spoken_response": msg,
            }

        if re.search(
            r"\b(apaga|apagar|detene|deten|detener|para|parar|corta|cortar)\b.*\b(radio|sonido ambiente|ruido blanco|ruido rosa|ruido marron|ruido de lluvia|lluvia|sonido de lluvia|viento|fogata|fuego|lena|chimenea)\b",
            norm,
        ) or re.match(r"^(?:apaga|apagar|detene|deten|detener|para|parar)\s+(?:la\s+radio|el\s+sonido|el\s+ruido|la\s+fogata|la\s+chimenea)$", norm):
            res = {"simulated": True}
            if not simulate:
                import asyncio
                from backend.core.radio_ambient import radio_ambient_manager

                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(radio_ambient_manager.stop(reason="voice"))
                except RuntimeError:
                    asyncio.run(radio_ambient_manager.stop(reason="voice"))
                res = radio_ambient_manager.get_state()
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "radio_stop",
                "simulated": simulate,
                "result": res,
                "response": "Radio / sonido ambiente detenido.",
                "spoken_response": "Listo, detuve el sonido.",
            }

        ambient_play_m = re.search(
            r"\b(pone|pon|poner|reproduci|reproducir|activa|activar|prende|prender)\b.*\b(?:ruido|sonido)?\s*(?:de\s+)?(lluvia|blanco|rosa|marron|viento|fogata|fuego|lena|chimenea)\b",
            norm,
        )
        if ambient_play_m and re.search(r"\b(ruido|sonido|lluvia|viento|ambiente|fogata|fuego|lena|chimenea)\b", norm):
            amb_map = {
                "blanco": ("white", "Ruido blanco"),
                "rosa": ("pink", "Ruido rosa"),
                "marron": ("brown", "Ruido marrón"),
                "lluvia": ("rain", "Lluvia suave"),
                "viento": ("wind", "Viento suave"),
                "fogata": ("fireplace", "Fogata (leña crepitando)"),
                "fuego": ("fireplace", "Fogata (leña crepitando)"),
                "lena": ("fireplace", "Fogata (leña crepitando)"),
                "chimenea": ("fireplace", "Fogata (leña crepitando)"),
            }
            amb_id, amb_label = amb_map[ambient_play_m.group(2)]
            res = {"simulated": True, "ambient_id": amb_id}
            if not simulate:
                import asyncio
                from backend.core.radio_ambient import radio_ambient_manager

                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(radio_ambient_manager.play_ambient(amb_id))
                except RuntimeError:
                    asyncio.run(radio_ambient_manager.play_ambient(amb_id))
                res = radio_ambient_manager.get_state()
            msg = f"Reproduciendo {amb_label}."
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "ambient_play",
                "params": {"ambient_id": amb_id},
                "simulated": simulate,
                "result": res,
                "response": msg,
                "spoken_response": msg,
            }

        radio_play_m = re.match(
            r"^(?:pone|pon|poner|reproduci|reproducir|escucha|escuchar|sintoniza|sintonizar)\s+(?:la\s+radio\s+|radio\s+)?(.+)$",
            norm,
        )
        if radio_play_m:
            q_radio = radio_play_m.group(1).strip()
            try:
                from backend.core.radio_ambient import radio_ambient_manager

                st = radio_ambient_manager.find_station_by_name(q_radio)
            except Exception:
                st = None
            if st is not None:
                res = {"simulated": True, "station_id": st["id"], "station_name": st["name"]}
                if not simulate:
                    import asyncio
                    from backend.core.radio_ambient import radio_ambient_manager

                    try:
                        loop = asyncio.get_running_loop()
                        loop.create_task(radio_ambient_manager.play_station(st["id"]))
                    except RuntimeError:
                        asyncio.run(radio_ambient_manager.play_station(st["id"]))
                    res = radio_ambient_manager.get_state()
                msg = f"Reproduciendo {st['name']}."
                return {
                    "ok": True,
                    "layer": "layer1",
                    "intent": "radio_play",
                    "params": {"station_id": st["id"], "station_name": st["name"]},
                    "simulated": simulate,
                    "result": res,
                    "response": msg,
                    "spoken_response": msg,
                }

        # --- 2. Temporizadores (cancelar, temporizador simple, apagar dispositivo en N min) ---
        if re.search(r"\b(cancela|cancelar|borra|borrar|detene|deten)\b.*\btemporizador", norm):
            res = {"simulated": True} if simulate else automation_manager.cancel_timer()
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "timer_cancel",
                "simulated": simulate,
                "result": res,
                "response": "Temporizador cancelado.",
                "spoken_response": "Temporizador cancelado.",
            }

        # "apagá [alias] en [N] [minutos/segundos/horas]" (con soporte de números en palabras)
        timer_norm = normalize_spanish_time_numbers(norm)
        delayed_off = re.match(
            r"^(?:apaga|apagar)\s+(.+?)\s+en\s+(\d+)\s+(segundos?|minutos?|horas?)$", timer_norm
        )
        if delayed_off:
            target_q = re.sub(r"^(el|la|los|las)\s+", "", delayed_off.group(1).strip())
            amount = int(delayed_off.group(2))
            unit = delayed_off.group(3)
            mult = 3600 if unit.startswith("hora") else 60 if unit.startswith("minuto") else 1
            seconds = amount * mult
            dev, label, score = fuzzy_match_best(target_q, _collect_all_domotics_candidates(), threshold=0.72)
            if dev is not None:
                action = (
                    {"type": "tuya_power", "params": {"device_id": dev["id"], "on": False}}
                    if dev["provider"] == "tuya_lan"
                    else {"type": "sonoff_power", "params": {"device_id": dev["id"], "on": False}}
                    if dev["provider"] == "sonoff_lan"
                    else {"type": "ha_action", "params": {"entity_id": dev["id"], "action": "turn_off"}}
                    if dev["provider"] == "home_assistant"
                    else {"type": "android_tv_key", "params": {"tv_id": dev["id"], "key": "POWER"}}
                )
                res = (
                    {"simulated": True, "duration_seconds": seconds, "device": dev["name"]}
                    if simulate
                    else automation_manager.create_timer(seconds, label=f"Apagar {dev['name']}", action=action)
                )
                msg = f"Programado: apagar {dev['name']} en {amount} {unit}."
                return {
                    "ok": True,
                    "layer": "layer1",
                    "intent": "timer_device_off",
                    "best_match": label,
                    "match_score": score,
                    "simulated": simulate,
                    "result": res,
                    "response": msg,
                    "spoken_response": msg,
                }

        # "poné un temporizador de [N] [segundos/minutos/horas] [para etiqueta]"
        timer_m = re.search(
            r"\btemporizador\s+(?:de\s+)?(\d+)\s+(segundos?|minutos?|horas?)(?:\s+(?:para|de)\s+(.+))?$",
            timer_norm,
        )
        if timer_m:
            amount = int(timer_m.group(1))
            unit = timer_m.group(2)
            label = (timer_m.group(3) or "").strip()
            mult = 3600 if unit.startswith("hora") else 60 if unit.startswith("minuto") else 1
            seconds = amount * mult
            res = (
                {"simulated": True, "duration_seconds": seconds, "label": label}
                if simulate
                else automation_manager.create_timer(seconds, label=label)
            )
            msg = f"Temporizador de {amount} {unit}" + (f" para {label}" if label else "") + " iniciado."
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "timer_create",
                "params": {"duration_seconds": seconds, "label": label},
                "simulated": simulate,
                "result": res,
                "response": msg,
                "spoken_response": msg,
            }

        # --- 3. Keep-Awake ---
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

        # --- 4. Volumen de la TV (Android TV / TCL) ---
        if re.search(r"\b(tele|televisor|tv)\b", norm):
            from backend.fixtures.android_tv.fixture import control_android_tv

            if re.search(r"\b(subi|sube|subir|mas)\b.*\bvolumen\b", norm):
                res = {"simulated": True, "key": "VOLUME_UP"} if simulate else control_android_tv("VOLUME_UP")
                return {
                    "ok": True,
                    "layer": "layer1",
                    "intent": "tv_volume_up",
                    "simulated": simulate,
                    "result": res,
                    "response": "Subiendo el volumen de la TV.",
                    "spoken_response": "",
                }
            if re.search(r"\b(baja|bajar|menos)\b.*\bvolumen\b", norm):
                res = {"simulated": True, "key": "VOLUME_DOWN"} if simulate else control_android_tv("VOLUME_DOWN")
                return {
                    "ok": True,
                    "layer": "layer1",
                    "intent": "tv_volume_down",
                    "simulated": simulate,
                    "result": res,
                    "response": "Bajando el volumen de la TV.",
                    "spoken_response": "",
                }
            if re.search(r"\b(silencia|silenciar|mutea|mutear)\b", norm):
                res = {"simulated": True, "key": "MUTE"} if simulate else control_android_tv("MUTE")
                return {
                    "ok": True,
                    "layer": "layer1",
                    "intent": "tv_mute",
                    "simulated": simulate,
                    "result": res,
                    "response": "Silenciando la TV.",
                    "spoken_response": "",
                }

        # --- 5. Volumen maestro PC (voseo + neutro) ---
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

        # --- 6. Reproducción multimedia (SMTC + SendInput fallback) ---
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

        # --- 7. Escenas ("activá modo cine", "modo cine", "buenas noches") ---
        scenes = automation_manager.list_scenes()
        scene_candidates = [(sc, [sc["name"]] + list(sc.get("aliases", []))) for sc in scenes]
        scene_m = re.match(r"^(?:activa|activar|ejecuta|ejecutar|pone|pon)\s+(?:la\s+escena\s+)?(.+)$", norm)
        scene_query = scene_m.group(1).strip() if scene_m else norm
        matched_scene, scene_label, scene_score = fuzzy_match_best(
            scene_query,
            scene_candidates,
            threshold=0.78 if scene_m else 0.88,
        )
        if matched_scene is not None:
            if not matched_scene.get("enabled", True):
                msg = f"La escena '{matched_scene['name']}' está deshabilitada. Habilitala primero para ejecutarla."
                return {
                    "ok": False,
                    "layer": "layer1",
                    "intent": "run_scene_disabled",
                    "disabled": True,
                    "best_match": scene_label,
                    "match_score": scene_score,
                    "params": {"scene_id": matched_scene["id"], "scene_name": matched_scene["name"]},
                    "simulated": simulate,
                    "response": msg,
                    "spoken_response": f"La escena {matched_scene['name']} está deshabilitada.",
                }
            res = {"simulated": True, "scene": matched_scene["name"]} if simulate else automation_manager.run_scene(matched_scene["id"], source="voice")
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "run_scene",
                "best_match": scene_label,
                "match_score": scene_score,
                "params": {"scene_id": matched_scene["id"], "scene_name": matched_scene["name"]},
                "simulated": simulate,
                "result": res,
                "response": f"Escena '{matched_scene['name']}' ejecutada.",
                "spoken_response": matched_scene.get("announcement") or f"Escena {matched_scene['name']} activada.",
            }

        # --- 8. Domótica por alias (brillo / encender / apagar directo sin confirmación) ---
        dim_m = re.match(r"^(?:pone|pon|ajusta|ajustar)\s+(.+?)\s+(?:al|a|en)\s+(\d{1,3})\s*(?:por ciento)?$", norm)
        if dim_m:
            target_q = re.sub(r"^(el|la|los|las)\s+", "", dim_m.group(1).strip())
            lvl = max(0, min(100, int(dim_m.group(2))))
            dev, label, score = fuzzy_match_best(target_q, _collect_all_domotics_candidates(), threshold=0.74)
            if dev is not None:
                res = {"simulated": True, "device": dev["name"], "brightness": lvl} if simulate else _execute_domotics_power(dev, True, brightness=lvl)
                return {
                    "ok": True,
                    "layer": "layer1",
                    "intent": "domotics_brightness",
                    "best_match": label,
                    "match_score": score,
                    "params": {"device": dev["name"], "provider": dev["provider"], "brightness": lvl},
                    "simulated": simulate,
                    "result": res,
                    "response": f"{dev['name']} ajustado al {lvl}%.",
                    "spoken_response": f"{dev['name']} al {lvl} por ciento.",
                }

        dom_m = re.match(r"^(prende|prender|encende|enciende|encender|apaga|apagar)\s+(.+)$", norm)
        if dom_m:
            verb = dom_m.group(1)
            turn_on = verb.startswith(("prende", "encend", "enciend"))
            target_q = re.sub(r"^(el|la|los|las)\s+", "", dom_m.group(2).strip())
            dev, label, score = fuzzy_match_best(target_q, _collect_all_domotics_candidates(), threshold=0.74)
            if dev is not None:
                res = (
                    {"simulated": True, "device": dev["name"], "provider": dev["provider"], "on": turn_on}
                    if simulate
                    else _execute_domotics_power(dev, turn_on)
                )
                verb_past = "Encendiendo" if turn_on else "Apagando"
                return {
                    "ok": True,
                    "layer": "layer1",
                    "intent": "domotics_on" if turn_on else "domotics_off",
                    "best_match": label,
                    "match_score": score,
                    "params": {"device": dev["name"], "provider": dev["provider"], "on": turn_on},
                    "simulated": simulate,
                    "result": res,
                    "response": f"{verb_past} {dev['name']}.",
                    "spoken_response": f"{verb_past} {dev['name']}.",
                }

        # --- 9. Lanzador de Apps y Webs (fuzzy fonético tolerante a espacios y verbos distorsionados) ---
        from backend.fixtures.launcher.fixture import _load_apps, launch_app_entry

        app_candidates = [
            (entry, [entry["name"], entry["id"]] + list(entry.get("aliases", [])))
            for entry in _load_apps()
        ]
        app_m = re.match(r"^(?:abri|abre|abrir|pone|ponme|pon|lanza|lanzar)\s+(.+)$", norm)
        matched_app = None
        app_label = None
        app_score = 0.0

        if app_m:
            matched_app, app_label, app_score = fuzzy_match_best(
                app_m.group(1).strip(), app_candidates, threshold=0.76
            )
        else:
            words = norm.split()
            # Verbo inicial distorsionado por STT (ej. "Habrede, vid box." / "Avidí, vid box,")
            if len(words) >= 2:
                first_phon = phonetic_spanish_key(words[0])
                open_verbs = ("abri", "abre", "abrir", "pone", "pon", "lansa")
                verb_sim = max(SequenceMatcher(None, first_phon, v).ratio() for v in open_verbs)
                if verb_sim >= 0.55:
                    rest_q = " ".join(words[1:])
                    matched_app, app_label, app_score = fuzzy_match_best(
                        rest_q, app_candidates, threshold=0.76
                    )
            # Frase muy corta (<= 3 palabras) que nombra directamente una app registrada (acción reversible)
            if matched_app is None and 1 <= len(words) <= 3:
                matched_app, app_label, app_score = fuzzy_match_best(
                    norm, app_candidates, threshold=0.82
                )

        if matched_app is not None:
            res = {"simulated": True, "app": matched_app["name"]} if simulate else launch_app_entry(matched_app)
            return {
                "ok": True,
                "layer": "layer1",
                "intent": "launch_app",
                "best_match": app_label,
                "match_score": app_score,
                "params": {"app_id": matched_app["id"], "app_name": matched_app["name"]},
                "simulated": simulate,
                "result": res,
                "response": f"Abriendo {matched_app['name']}.",
                "spoken_response": f"Abriendo {matched_app['name']}.",
            }

        return None

    def _has_any_configured_ai(self) -> bool:
        ai_info = ai_provider_manager.list_providers()
        for p in ai_info["providers"]:
            if p["requires_key"] and p["has_key"]:
                return True
            if not p["requires_key"] and p["enabled"]:
                return True
        return False

    def _route_layer2(self, raw: str, simulate: bool) -> dict[str, Any]:
        ai_cfg = config_manager.get_section("ai")
        default_id = ai_cfg.get("default_provider", "gemini")
        prov = ai_provider_manager.get_provider(default_id)

        if not self._has_any_configured_ai():
            return {
                "ok": False,
                "layer": "layer2",
                "simulated": simulate,
                "missing_ai": True,
                "provider_id": default_id,
                "provider_name": prov["name"] if prov else default_id,
                "response": NO_AI_CONFIGURED_MESSAGE,
                "spoken_response": (
                    "No hay un proveedor de inteligencia artificial configurado para responder esa consulta. "
                    "Podés cargar una API Key o activar Ollama local en Voz e IAs."
                ),
            }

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
        sys_prompt = build_voice_system_prompt()
        norm_q = normalize_spanish(raw)
        if re.search(r"\b(clima|tiempo|temperatura|lluvia|llover|llueve|pronostico|grados|calor|frio|viento)\b", norm_q):
            w_ctx = weather_service.build_voice_weather_context()
            if w_ctx:
                sys_prompt = f"{sys_prompt}\n{w_ctx}"

        res = ai_provider_manager.query_with_fallback(
            prompt=raw,
            preferred_provider=default_id,
            system_prompt=sys_prompt,
            tools=tools,
        )
        notices = list(res.get("fallback_notices") or [])
        body_text = res.get("text") or res.get("error") or "No pude procesar esa consulta."
        spoken_text = body_text
        if notices and ai_cfg.get("fallback_tts_notice", True) and res.get("ok"):
            spoken_text = f"{notices[-1]} {body_text}"
        return {
            "ok": bool(res.get("ok")),
            "layer": "layer2",
            "provider_id": res.get("provider") or default_id,
            "provider_name": res.get("provider_name") or (prov["name"] if prov else default_id),
            "response": body_text,
            "spoken_response": spoken_text,
            "fallback_notices": notices,
            "used_fallback": bool(res.get("used_fallback")),
            "ollama_suggestion": res.get("ollama_suggestion"),
            "tool_calls_executed": res.get("tool_calls_executed", []),
            "latency_ms": res.get("latency_ms"),
        }


hybrid_router = HybridRouter()

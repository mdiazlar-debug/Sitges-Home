"""Multi-AI BYOK connector with dynamic model discovery, automatic quota/credit fallback,
cooldown persistence in SQLite, auto-reactivation, and guided local Ollama fallback.

Providers:
1. gemini (google-genai SDK)
2. groq (Groq OpenAI-compatible fast endpoint)
3. openrouter (OpenRouter with :free / zero-pricing detection)
4. mistral (Mistral OpenAI-compatible endpoint)
5. openai (OpenAI / ChatGPT)
6. xai_grok (xAI Grok API)
7. ollama (local, no API key required)
8. openai_compatible (custom base URL + model)

API keys are stored exclusively in the OS keyring (Windows Credential Manager)
and are never written to config.json, SQLite, logs, or HTTP responses.
"""

from __future__ import annotations

import ctypes
import email.utils
import inspect
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

import httpx

from backend.core.config import config_manager

logger = logging.getLogger("sitges_home.ai_providers")

VALID_PROVIDERS = (
    "gemini",
    "groq",
    "openrouter",
    "mistral",
    "openai",
    "xai_grok",
    "ollama",
    "openai_compatible",
)

CLOUD_PROVIDERS = (
    "gemini",
    "groq",
    "openrouter",
    "mistral",
    "openai",
    "xai_grok",
    "openai_compatible",
)

VOICE_SYSTEM_PROMPT = (
    "Tu nombre es Sitges Home, un asistente doméstico de escritorio, pero NO asumas que el usuario está en Sitges, España. "
    "Respondé en español rioplatense, de forma clara, breve y directa en 2 a 4 oraciones pensadas para leerse en voz alta, "
    "sin markdown complejo, sin listas largas salvo que el usuario lo pida, y SIN cerrar con frases como "
    "'¿Puedo ayudarte con algo más?' ni preguntas de relleno."
)


def build_voice_system_prompt() -> str:
    """Construye el system prompt de Capa 2 inyectando la ubicación real configurada (sin asumir Sitges, España)."""
    loc = config_manager.get_section("location")
    parts = [VOICE_SYSTEM_PROMPT]
    lat = loc.get("latitude")
    lon = loc.get("longitude")
    tz = str(loc.get("timezone") or "").strip()
    city = str(loc.get("city_name") or "").strip()
    loc_bits: list[str] = []
    if city:
        loc_bits.append(f"ciudad: {city}")
    if lat is not None and lon is not None:
        loc_bits.append(f"coordenadas: {lat}, {lon}")
    if tz:
        loc_bits.append(f"zona horaria: {tz}")
    if loc_bits:
        parts.append(f"Ubicación real configurada del usuario: {', '.join(loc_bits)}.")
    return " ".join(parts)

# Backoff escalonado para 429 sin tiempo explícito: 60 s -> 5 min -> 15 min -> 1 h
QUOTA_BACKOFF_STEPS_SECONDS = (60, 300, 900, 3600)
NO_CREDIT_COOLDOWN_SECONDS = 6 * 3600  # 6 horas o hasta reactivación manual

HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
DEFAULT_OVERLAY_COLOR_LAYER1 = "#10B981"

DEFAULT_PROVIDER_OVERLAY_COLORS: dict[str, str] = {
    "gemini": "#3B82F6",
    "groq": "#F97316",
    "openrouter": "#8B5CF6",
    "mistral": "#F59E0B",
    "openai": "#14B8A6",
    "xai_grok": "#94A3B8",
    "xai": "#94A3B8",
    "ollama": "#6366F1",
    "openai_compatible": "#EC4899",
}

PROVIDER_SHORT_LABELS: dict[str, str] = {
    "gemini": "Gemini",
    "groq": "Groq",
    "openrouter": "OpenRouter",
    "mistral": "Mistral",
    "openai": "OpenAI",
    "xai_grok": "Grok",
    "ollama": "Ollama",
    "openai_compatible": "IA Compatible",
}


def validate_hex_color(value: Any, default: str) -> str:
    """Valida estrictamente ^#[0-9A-Fa-f]{6}$; si falta o es inválido, devuelve el color por defecto."""
    if isinstance(value, str):
        s = value.strip()
        if HEX_COLOR_RE.fullmatch(s):
            return s.upper()
    return default.upper()


DEFAULT_BASE_URLS: dict[str, str] = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "mistral": "https://api.mistral.ai/v1",
    "openai": "https://api.openai.com/v1",
    "xai_grok": "https://api.x.ai/v1",
    "ollama": "http://localhost:11434",
    "openai_compatible": "",
}

FALLBACK_MODELS: dict[str, list[dict[str, Any]]] = {
    "gemini": [
        {"id": "gemini-2.5-flash", "label": "gemini-2.5-flash", "is_free": True},
        {"id": "gemini-2.5-flash-lite", "label": "gemini-2.5-flash-lite", "is_free": True},
        {"id": "gemini-2.0-flash", "label": "gemini-2.0-flash", "is_free": True},
        {"id": "gemini-2.5-pro", "label": "gemini-2.5-pro", "is_free": False},
    ],
    "groq": [
        {"id": "llama-3.3-70b-versatile", "label": "llama-3.3-70b-versatile", "is_free": True},
        {"id": "llama-3.1-8b-instant", "label": "llama-3.1-8b-instant", "is_free": True},
        {"id": "mixtral-8x7b-32768", "label": "mixtral-8x7b-32768", "is_free": True},
    ],
    "openrouter": [
        {"id": "meta-llama/llama-3.3-70b-instruct:free", "label": "llama-3.3-70b-instruct:free", "is_free": True},
        {"id": "google/gemma-3-27b-it:free", "label": "gemma-3-27b-it:free", "is_free": True},
        {"id": "mistralai/mistral-small-3.1-24b-instruct:free", "label": "mistral-small-3.1-24b-instruct:free", "is_free": True},
        {"id": "openai/gpt-4o-mini", "label": "openai/gpt-4o-mini", "is_free": False},
    ],
    "mistral": [
        {"id": "mistral-small-latest", "label": "mistral-small-latest", "is_free": False},
        {"id": "mistral-large-latest", "label": "mistral-large-latest", "is_free": False},
        {"id": "open-mistral-nemo", "label": "open-mistral-nemo", "is_free": False},
    ],
    "openai": [
        {"id": "gpt-4o-mini", "label": "gpt-4o-mini", "is_free": False},
        {"id": "gpt-4.1-mini", "label": "gpt-4.1-mini", "is_free": False},
        {"id": "gpt-4o", "label": "gpt-4o", "is_free": False},
    ],
    "xai_grok": [
        {"id": "grok-2-latest", "label": "grok-2-latest", "is_free": False},
        {"id": "grok-3-mini", "label": "grok-3-mini", "is_free": False},
    ],
    "ollama": [
        {"id": "llama3.2", "label": "llama3.2", "is_free": True},
        {"id": "qwen2.5:3b", "label": "qwen2.5:3b", "is_free": True},
        {"id": "qwen2.5:1.5b", "label": "qwen2.5:1.5b", "is_free": True},
    ],
    "openai_compatible": [
        {"id": "custom-model", "label": "custom-model", "is_free": False},
    ],
}


def _secret_key_name(provider_id: str) -> str:
    return f"ai_api_key_{provider_id}"


def _sanitize_error_text(raw: str) -> str:
    """Elimina cualquier secreto o API Key de textos de error antes de loguear o devolver por HTTP."""
    text = str(raw or "")
    text = re.sub(r"Bearer\s+[A-Za-z0-9._\-]+", "Bearer [REDACTED]", text, flags=re.IGNORECASE)
    text = re.sub(r"(?:sk|gsk|xai|AIza|or)[-_]?[A-Za-z0-9_\-]{12,}", "[REDACTED_KEY]", text)
    text = re.sub(r"key=[A-Za-z0-9_\-]{10,}", "key=[REDACTED]", text, flags=re.IGNORECASE)
    return text[:400]


def _parse_duration_header(value: str) -> int | None:
    """Parsea headers como '120', '2m30s', '45s', '1h', o fecha HTTP Retry-After."""
    v = (value or "").strip()
    if not v:
        return None
    # Número puro (segundos)
    try:
        secs = float(v)
        if secs > 0:
            return max(5, int(round(secs)))
    except ValueError:
        pass

    # Duración compuesta estilo Groq/OpenAI ('2m30s', '45.5s', '1h5m', '500ms')
    m_parts = re.findall(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h)", v.lower())
    if m_parts:
        total = 0.0
        for num_s, unit in m_parts:
            num = float(num_s)
            if unit == "ms":
                total += num / 1000.0
            elif unit == "s":
                total += num
            elif unit == "m":
                total += num * 60.0
            elif unit == "h":
                total += num * 3600.0
        if total > 0:
            return max(5, int(round(total)))

    # Fecha HTTP (RFC 7231)
    try:
        dt = email.utils.parsedate_to_datetime(v)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        if delta > 0:
            return max(5, int(round(delta)))
    except Exception:
        pass

    return None


def _extract_error_metadata(exc: Exception) -> tuple[int | None, dict[str, str], str]:
    """Extrae status_code, headers (lowercase) y cuerpo/mensaje de excepciones httpx, openai o google-genai."""
    status_code: int | None = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if not isinstance(status_code, int):
        status_code = None

    headers: dict[str, str] = {}
    body_text = str(exc)

    resp = getattr(exc, "response", None)
    if resp is not None:
        if status_code is None:
            sc = getattr(resp, "status_code", None)
            if isinstance(sc, int):
                status_code = sc
        raw_headers = getattr(resp, "headers", None)
        if raw_headers:
            try:
                headers = {str(k).lower(): str(v) for k, v in raw_headers.items()}
            except Exception:
                pass
        try:
            resp_text = getattr(resp, "text", None)
            if isinstance(resp_text, str) and resp_text:
                body_text = f"{body_text}\n{resp_text}"
        except Exception:
            pass

    body_attr = getattr(exc, "body", None)
    if body_attr is not None:
        try:
            body_text = f"{body_text}\n{json.dumps(body_attr, ensure_ascii=False)}"
        except Exception:
            body_text = f"{body_text}\n{body_attr}"

    # Fallback: detectar código HTTP en el mensaje
    if status_code is None:
        m = re.search(r"\b(401|402|403|429)\b", body_text)
        if m:
            status_code = int(m.group(1))

    return (status_code, headers, body_text)


def classify_provider_error(exc: Exception) -> dict[str, Any]:
    """Clasifica un error de proveedor en: invalid_key | no_credit | quota | other
    y calcula retry_after_seconds siguiendo la prioridad:
    1) Header Retry-After
    2) Headers x-ratelimit-reset-*
    3) Campo JSON retryDelay (Gemini)
    """
    status_code, headers, body_text = _extract_error_metadata(exc)
    low = body_text.lower()

    # 1. API Key inválida (NO usar cooldown; requiere corregir la clave)
    if status_code == 401 or any(
        pat in low
        for pat in (
            "invalid_api_key",
            "incorrect api key",
            "api key not valid",
            "api_key_invalid",
            "unauthorized",
            "authentication failed",
        )
    ):
        return {
            "kind": "invalid_key",
            "status_code": status_code,
            "retry_after_seconds": None,
            "message": _sanitize_error_text(str(exc)),
        }

    # 2. Saldo / créditos agotados (HTTP 402 o menciones de crédito/facturación)
    is_no_credit = status_code == 402 or any(
        pat in low
        for pat in (
            "insufficient_balance",
            "insufficient_credits",
            "out of credits",
            "payment required",
            "billing_hard_limit",
            "exceeded your current quota",
            "billing",
            "credits",
        )
    )

    # 3. Cuota / rate limit (HTTP 429 o patrones JSON)
    is_quota = status_code == 429 or any(
        pat in low
        for pat in (
            "insufficient_quota",
            "resource_exhausted",
            "quota",
            "rate_limit",
            "rate limit",
            "too many requests",
        )
    )

    if not is_no_credit and not is_quota:
        return {
            "kind": "other",
            "status_code": status_code,
            "retry_after_seconds": None,
            "message": _sanitize_error_text(str(exc)),
        }

    # Detección de tiempo de espera en orden estricto:
    retry_secs: int | None = None

    # (1) Header Retry-After
    if "retry-after" in headers:
        retry_secs = _parse_duration_header(headers["retry-after"])

    # (2) Headers de reseteo (x-ratelimit-reset-requests, x-ratelimit-reset-tokens y equivalentes)
    if retry_secs is None:
        for hkey in (
            "x-ratelimit-reset-requests",
            "x-ratelimit-reset-tokens",
            "x-ratelimit-reset",
            "ratelimit-reset",
        ):
            if hkey in headers:
                retry_secs = _parse_duration_header(headers[hkey])
                if retry_secs is not None:
                    break

    # (3) Campo retryDelay en JSON de error de Gemini (ej. "retryDelay": "42s")
    if retry_secs is None:
        m_delay = re.search(r'"retryDelay"\s*:\s*"([^"]+)"', body_text)
        if m_delay:
            retry_secs = _parse_duration_header(m_delay.group(1))

    # Distinguir no_credit (402) vs quota (429)
    kind = "no_credit" if (status_code == 402 or (is_no_credit and status_code != 429)) else "quota"
    return {
        "kind": kind,
        "status_code": status_code,
        "retry_after_seconds": retry_secs,
        "message": _sanitize_error_text(str(exc)),
    }


def _detect_hardware_for_ollama() -> dict[str, Any]:
    """Estima CPU y RAM disponible para recomendar un modelo Ollama liviano sin instalar nada."""
    cpu_cores = os.cpu_count() or 4
    ram_gb = 8.0
    if sys.platform == "win32":
        try:
            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            mem = _MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                ram_gb = round(mem.ullTotalPhys / (1024**3), 1)
        except Exception:
            pass

    if ram_gb < 6.0:
        model = "qwen2.5:1.5b"
        reason = f"Tu equipo tiene ~{ram_gb} GB de RAM ({cpu_cores} hilos): modelo ultraliviano (~1 GB) para buena fluidez."
    elif ram_gb < 12.0:
        model = "llama3.2:3b"
        reason = f"Tu equipo tiene ~{ram_gb} GB de RAM ({cpu_cores} hilos): excelente equilibrio entre velocidad y español (~2 GB)."
    elif ram_gb < 18.0:
        model = "qwen2.5:7b"
        reason = f"Tu equipo tiene ~{ram_gb} GB de RAM ({cpu_cores} hilos): soporta un modelo de 7B (~4.7 GB) con buena calidad."
    else:
        model = "llama3.1:8b"
        reason = f"Tu equipo tiene ~{ram_gb} GB de RAM ({cpu_cores} hilos): puede correr modelos de 8B (~4.9 GB) cómodamente."

    return {
        "cpu_cores": cpu_cores,
        "ram_gb": ram_gb,
        "recommended_model": model,
        "recommended_reason": reason,
        "download_url": "https://ollama.com/download",
        "install_command": f"ollama pull {model}",
    }


def _callable_to_openai_tool(fn: Callable[..., Any]) -> dict[str, Any]:
    sig = inspect.signature(fn)
    properties: dict[str, Any] = {}
    required: list[str] = []
    for param_name, param in sig.parameters.items():
        ann = param.annotation
        jtype = "string"
        if ann is int:
            jtype = "integer"
        elif ann is float:
            jtype = "number"
        elif ann is bool:
            jtype = "boolean"
        properties[param_name] = {"type": jtype}
        if param.default is inspect.Parameter.empty:
            required.append(param_name)
    return {
        "type": "function",
        "function": {
            "name": fn.__name__,
            "description": (fn.__doc__ or fn.__name__).strip(),
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


class AIProviderManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._notice_callback: Callable[[dict[str, Any]], None] | None = None
        self._init_tables()

    def set_notice_callback(self, callback: Callable[[dict[str, Any]], None]) -> None:
        self._notice_callback = callback

    def _emit_notice(self, payload: dict[str, Any]) -> None:
        if self._notice_callback:
            try:
                self._notice_callback(payload)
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
                CREATE TABLE IF NOT EXISTS ai_provider_state (
                    provider_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL DEFAULT 'active',
                    cooldown_until REAL,
                    backoff_level INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_model_cache (
                    provider_id TEXT PRIMARY KEY,
                    models_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.commit()

    # =========================================================================
    # Runtime state & cooldown persistence (SQLite)
    # =========================================================================
    def _get_state_row(self, provider_id: str) -> dict[str, Any]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT provider_id, status, cooldown_until, backoff_level, last_error FROM ai_provider_state WHERE provider_id = ?",
                (provider_id,),
            ).fetchone()
        if not row:
            return {
                "status": "active",
                "cooldown_until": None,
                "cooldown_remaining_seconds": 0,
                "backoff_level": 0,
                "last_error": "",
                "was_in_cooldown": False,
            }

        status = str(row["status"] or "active")
        cooldown_until = float(row["cooldown_until"]) if row["cooldown_until"] is not None else None
        backoff_level = int(row["backoff_level"] or 0)
        last_error = str(row["last_error"] or "")
        now = time.time()

        # Reactivación automática al expirar cooldown_until (sin polling en segundo plano)
        if status in ("cooldown", "no_credit") and cooldown_until is not None and now >= cooldown_until:
            return {
                "status": "active",
                "cooldown_until": None,
                "cooldown_remaining_seconds": 0,
                "backoff_level": backoff_level,
                "last_error": "",
                "was_in_cooldown": True,
            }

        remaining = max(0, int(cooldown_until - now)) if (cooldown_until and status in ("cooldown", "no_credit")) else 0
        return {
            "status": status,
            "cooldown_until": cooldown_until if remaining > 0 else None,
            "cooldown_remaining_seconds": remaining,
            "backoff_level": backoff_level,
            "last_error": last_error,
            "was_in_cooldown": False,
        }

    def _record_provider_failure(self, provider_id: str, err_info: dict[str, Any]) -> dict[str, Any]:
        kind = err_info["kind"]
        msg = err_info.get("message", "")
        with self._lock:
            cur = self._get_state_row(provider_id)
            now = time.time()

            if kind == "invalid_key":
                status = "invalid_key"
                cooldown_until = None
                backoff_level = 0
                wait_secs = 0
            elif kind == "no_credit":
                status = "no_credit"
                wait_secs = err_info.get("retry_after_seconds") or NO_CREDIT_COOLDOWN_SECONDS
                cooldown_until = now + wait_secs
                backoff_level = cur["backoff_level"] + 1
            else:
                # kind == "quota"
                status = "cooldown"
                explicit = err_info.get("retry_after_seconds")
                if explicit is not None:
                    wait_secs = int(explicit)
                    backoff_level = cur["backoff_level"]
                else:
                    idx = min(cur["backoff_level"], len(QUOTA_BACKOFF_STEPS_SECONDS) - 1)
                    wait_secs = QUOTA_BACKOFF_STEPS_SECONDS[idx]
                    backoff_level = cur["backoff_level"] + 1
                cooldown_until = now + wait_secs

            with self._conn() as conn:
                conn.execute(
                    """
                    INSERT INTO ai_provider_state (provider_id, status, cooldown_until, backoff_level, last_error, updated_at)
                    VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(provider_id) DO UPDATE SET
                        status=excluded.status,
                        cooldown_until=excluded.cooldown_until,
                        backoff_level=excluded.backoff_level,
                        last_error=excluded.last_error,
                        updated_at=CURRENT_TIMESTAMP
                    """,
                    (provider_id, status, cooldown_until, backoff_level, msg),
                )
                conn.commit()
            return {"status": status, "cooldown_until": cooldown_until, "wait_seconds": wait_secs}

    def clear_provider_cooldown(self, provider_id: str) -> dict[str, Any]:
        if provider_id not in VALID_PROVIDERS:
            raise ValueError(f"Proveedor desconocido: {provider_id}")
        with self._lock:
            with self._conn() as conn:
                conn.execute(
                    """
                    INSERT INTO ai_provider_state (provider_id, status, cooldown_until, backoff_level, last_error, updated_at)
                    VALUES (?, 'active', NULL, 0, '', CURRENT_TIMESTAMP)
                    ON CONFLICT(provider_id) DO UPDATE SET
                        status='active',
                        cooldown_until=NULL,
                        backoff_level=0,
                        last_error='',
                        updated_at=CURRENT_TIMESTAMP
                    """,
                    (provider_id,),
                )
                conn.commit()
        return self.get_provider(provider_id) or {}

    # =========================================================================
    # Model Cache (SQLite) + Dynamic Model Fetching
    # =========================================================================
    def _get_cached_models(self, provider_id: str) -> tuple[list[dict[str, Any]], str | None]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT models_json, updated_at FROM ai_model_cache WHERE provider_id = ?",
                (provider_id,),
            ).fetchone()
        if not row:
            return ([], None)
        try:
            models = json.loads(row["models_json"] or "[]")
            if isinstance(models, list) and models:
                return (models, row["updated_at"])
        except Exception:
            pass
        return ([], None)

    def _save_cached_models(self, provider_id: str, models: list[dict[str, Any]]) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO ai_model_cache (provider_id, models_json, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(provider_id) DO UPDATE SET
                    models_json=excluded.models_json,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (provider_id, json.dumps(models, ensure_ascii=False)),
            )
            conn.commit()

    def get_models_for_provider(self, provider_id: str, refresh: bool = False) -> dict[str, Any]:
        if provider_id not in VALID_PROVIDERS:
            raise ValueError(f"Proveedor desconocido: {provider_id}")
        provider = self.get_provider(provider_id)
        assert provider is not None

        if not refresh:
            cached, updated_at = self._get_cached_models(provider_id)
            if cached:
                return {
                    "ok": True,
                    "provider_id": provider_id,
                    "source": "cache",
                    "updated_at": updated_at,
                    "models": cached,
                }
            return {
                "ok": True,
                "provider_id": provider_id,
                "source": "fallback",
                "updated_at": None,
                "models": list(FALLBACK_MODELS.get(provider_id, [])),
            }

        # Consulta real al API del proveedor usando la clave en keyring
        api_key = config_manager.get_secret(_secret_key_name(provider_id)) or ""
        if provider["requires_key"] and not api_key and provider_id != "openrouter":
            cached, updated_at = self._get_cached_models(provider_id)
            return {
                "ok": False,
                "provider_id": provider_id,
                "source": "cache" if cached else "fallback",
                "updated_at": updated_at,
                "models": cached or list(FALLBACK_MODELS.get(provider_id, [])),
                "error": f"Cargá tu API Key de {provider['name']} para consultar sus modelos en vivo.",
            }

        try:
            models = self._fetch_live_models(provider_id, api_key, provider["base_url"])
            if models:
                self._save_cached_models(provider_id, models)
                return {
                    "ok": True,
                    "provider_id": provider_id,
                    "source": "live",
                    "updated_at": datetime.now().isoformat(timespec="seconds"),
                    "models": models,
                }
            return {
                "ok": False,
                "provider_id": provider_id,
                "source": "fallback",
                "models": list(FALLBACK_MODELS.get(provider_id, [])),
                "error": "El proveedor respondió sin modelos disponibles.",
            }
        except Exception as exc:
            err_msg = _sanitize_error_text(str(exc))
            logger.warning("Error actualizando modelos de %s: %s", provider_id, err_msg)
            cached, updated_at = self._get_cached_models(provider_id)
            return {
                "ok": False,
                "provider_id": provider_id,
                "source": "cache" if cached else "fallback",
                "updated_at": updated_at,
                "models": cached or list(FALLBACK_MODELS.get(provider_id, [])),
                "error": f"No se pudo consultar en vivo ({err_msg}). Mostrando lista local.",
            }

    def _fetch_live_models(self, provider_id: str, api_key: str, base_url: str) -> list[dict[str, Any]]:
        with httpx.Client(timeout=12.0) as client:
            if provider_id == "gemini":
                gem_base = (base_url or DEFAULT_BASE_URLS["gemini"]).rstrip("/")
                resp = client.get(
                    f"{gem_base}/models",
                    params={"pageSize": 100},
                    headers={"x-goog-api-key": api_key},
                )
                resp.raise_for_status()
                items = []
                for m in resp.json().get("models", []):
                    methods = m.get("supportedGenerationMethods") or []
                    if "generateContent" not in methods:
                        continue
                    mid = str(m.get("name", "")).removeprefix("models/")
                    if not mid:
                        continue
                    items.append(
                        {
                            "id": mid,
                            "label": str(m.get("displayName") or mid),
                            "is_free": "flash" in mid.lower(),
                        }
                    )
                return sorted(items, key=lambda x: x["id"])

            if provider_id == "ollama":
                url = (base_url or "http://127.0.0.1:11434").rstrip("/") + "/api/tags"
                resp = client.get(url)
                resp.raise_for_status()
                items = []
                for m in resp.json().get("models", []):
                    name = str(m.get("name", "")).strip()
                    if name:
                        items.append({"id": name, "label": name, "is_free": True})
                return items

            if provider_id == "openrouter":
                headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
                resp = client.get("https://openrouter.ai/api/v1/models", headers=headers)
                resp.raise_for_status()
                items = []
                for m in resp.json().get("data", []):
                    mid = str(m.get("id", "")).strip()
                    if not mid:
                        continue
                    pricing = m.get("pricing") or {}
                    p_prompt = str(pricing.get("prompt", "")).strip()
                    p_comp = str(pricing.get("completion", "")).strip()
                    is_free = mid.endswith(":free") or (p_prompt in ("0", "0.0") and p_comp in ("0", "0.0"))
                    items.append(
                        {
                            "id": mid,
                            "label": str(m.get("name") or mid),
                            "is_free": is_free,
                        }
                    )
                # Priorizar modelos gratuitos arriba
                return sorted(items, key=lambda x: (not x["is_free"], x["id"]))

            # Groq, OpenAI, xAI Grok, Mistral, OpenAI-compatible
            endpoint_map = {
                "groq": "https://api.groq.com/openai/v1/models",
                "openai": "https://api.openai.com/v1/models",
                "xai_grok": "https://api.x.ai/v1/models",
                "mistral": "https://api.mistral.ai/v1/models",
            }
            url = endpoint_map.get(provider_id) or (base_url.rstrip("/") + "/models")
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            resp = client.get(url, headers=headers)
            resp.raise_for_status()
            items = []
            for m in resp.json().get("data", []):
                mid = str(m.get("id", "")).strip()
                if not mid:
                    continue
                items.append(
                    {
                        "id": mid,
                        "label": mid,
                        "is_free": provider_id == "groq",
                    }
                )
            return sorted(items, key=lambda x: x["id"])

    # =========================================================================
    # Provider Configuration & Priority Order
    # =========================================================================
    def _get_priority_order(self, ai_cfg: dict[str, Any]) -> list[str]:
        raw = list(ai_cfg.get("priority_order") or [])
        cleaned = [pid for pid in raw if pid in VALID_PROVIDERS]
        for pid in VALID_PROVIDERS:
            if pid not in cleaned:
                cleaned.append(pid)
        return cleaned

    def set_priority_order(self, order: list[str]) -> list[str]:
        cleaned = [pid for pid in order if pid in VALID_PROVIDERS]
        for pid in VALID_PROVIDERS:
            if pid not in cleaned:
                cleaned.append(pid)
        config_manager.update_section("ai", {"priority_order": cleaned})
        return cleaned

    def set_fallback_settings(
        self,
        auto_fallback: bool | None = None,
        fallback_tts_notice: bool | None = None,
    ) -> dict[str, Any]:
        patch: dict[str, Any] = {}
        if auto_fallback is not None:
            patch["auto_fallback"] = bool(auto_fallback)
        if fallback_tts_notice is not None:
            patch["fallback_tts_notice"] = bool(fallback_tts_notice)
        if patch:
            config_manager.update_section("ai", patch)
        ai_cfg = config_manager.get_section("ai")
        return {
            "auto_fallback": bool(ai_cfg.get("auto_fallback", True)),
            "fallback_tts_notice": bool(ai_cfg.get("fallback_tts_notice", True)),
        }

    def get_layer1_overlay_color(self) -> str:
        ai_cfg = config_manager.get_section("ai")
        return validate_hex_color(ai_cfg.get("overlay_color_layer1"), DEFAULT_OVERLAY_COLOR_LAYER1)

    def set_layer1_overlay_color(self, color: str) -> str:
        s = str(color or "").strip()
        if not HEX_COLOR_RE.fullmatch(s):
            raise ValueError("Color inválido. Usá formato hexadecimal #RRGGBB.")
        clean = s.upper()
        config_manager.update_section("ai", {"overlay_color_layer1": clean})
        return clean

    def get_provider_overlay_color(self, provider_id: str | None) -> str:
        if not provider_id:
            return self.get_layer1_overlay_color()
        pid = "xai_grok" if provider_id == "xai" else provider_id
        default_col = DEFAULT_PROVIDER_OVERLAY_COLORS.get(pid, "#0EA5E9")
        ai_cfg = config_manager.get_section("ai")
        entry = (ai_cfg.get("providers") or {}).get(pid, {})
        return validate_hex_color(entry.get("overlay_color"), default_col)

    def get_provider_short_label(self, provider_id: str | None) -> str:
        if not provider_id:
            return "IA"
        return PROVIDER_SHORT_LABELS.get(provider_id, provider_id)

    def list_providers(self) -> dict[str, Any]:
        ai_cfg = config_manager.get_section("ai")
        providers_cfg = ai_cfg.get("providers", {})
        order = self._get_priority_order(ai_cfg)
        items: list[dict[str, Any]] = []

        for idx, pid in enumerate(order):
            entry = dict(providers_cfg.get(pid, {}))
            has_key = bool(config_manager.get_secret(_secret_key_name(pid)))
            rt = self._get_state_row(pid)
            cached, updated_at = self._get_cached_models(pid)
            models_list = cached if cached else list(FALLBACK_MODELS.get(pid, []))
            default_color = DEFAULT_PROVIDER_OVERLAY_COLORS.get(pid, "#0EA5E9")
            items.append(
                {
                    "id": pid,
                    "name": entry.get("name", pid),
                    "enabled": bool(entry.get("enabled", False)),
                    "model": entry.get("model", ""),
                    "base_url": entry.get("base_url", ""),
                    "default_base_url": DEFAULT_BASE_URLS.get(pid, ""),
                    "overlay_color": validate_hex_color(entry.get("overlay_color"), default_color),
                    "default_overlay_color": default_color,
                    "aliases": list(entry.get("aliases", [])),
                    "requires_key": bool(entry.get("requires_key", True)),
                    "key_url": entry.get("key_url", ""),
                    "has_key": has_key,
                    "ready": (not entry.get("requires_key", True)) or has_key,
                    "priority": idx,
                    "runtime_status": rt["status"],
                    "cooldown_until": rt["cooldown_until"],
                    "cooldown_remaining_seconds": rt["cooldown_remaining_seconds"],
                    "last_error": rt["last_error"],
                    "models": models_list,
                    "models_source": "cache" if cached else "fallback",
                    "models_updated_at": updated_at,
                }
            )

        return {
            "default_provider": ai_cfg.get("default_provider", "gemini"),
            "overlay_color_layer1": self.get_layer1_overlay_color(),
            "default_overlay_color_layer1": DEFAULT_OVERLAY_COLOR_LAYER1,
            "auto_fallback": bool(ai_cfg.get("auto_fallback", True)),
            "fallback_tts_notice": bool(ai_cfg.get("fallback_tts_notice", True)),
            "priority_order": order,
            "explicit_prefixes": list(ai_cfg.get("explicit_prefixes", ["consultá a", "consultá en"])),
            "providers": items,
        }

    def get_provider(self, provider_id: str) -> dict[str, Any] | None:
        for p in self.list_providers()["providers"]:
            if p["id"] == provider_id:
                return p
        return None

    def set_api_key(self, provider_id: str, api_key: str) -> bool:
        if provider_id not in VALID_PROVIDERS:
            raise ValueError(f"Proveedor desconocido: {provider_id}")
        clean = api_key.strip()
        if not clean:
            return config_manager.delete_secret(_secret_key_name(provider_id))
        saved = config_manager.set_secret(_secret_key_name(provider_id), clean)
        if saved:
            # Al guardar una nueva clave, limpiar estado invalid_key/cooldown previo
            self.clear_provider_cooldown(provider_id)
        return saved

    def delete_api_key(self, provider_id: str) -> bool:
        if provider_id not in VALID_PROVIDERS:
            raise ValueError(f"Proveedor desconocido: {provider_id}")
        return config_manager.delete_secret(_secret_key_name(provider_id))

    def update_provider(self, provider_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        if provider_id not in VALID_PROVIDERS:
            raise ValueError(f"Proveedor desconocido: {provider_id}")
        allowed = {"enabled", "model", "base_url", "aliases", "overlay_color"}
        safe_updates = {k: v for k, v in updates.items() if k in allowed}
        if "overlay_color" in safe_updates:
            raw_col = str(safe_updates["overlay_color"] or "").strip()
            if not HEX_COLOR_RE.fullmatch(raw_col):
                raise ValueError("Color inválido. Usá formato hexadecimal #RRGGBB.")
            safe_updates["overlay_color"] = raw_col.upper()
        config_manager.update_section("ai", {"providers": {provider_id: safe_updates}})
        return self.get_provider(provider_id) or {}

    def set_default_provider(self, provider_id: str) -> dict[str, Any]:
        if provider_id not in VALID_PROVIDERS:
            raise ValueError(f"Proveedor desconocido: {provider_id}")
        config_manager.update_section("ai", {"default_provider": provider_id})
        return {"default_provider": provider_id}

    def set_explicit_prefixes(self, prefixes: list[str]) -> list[str]:
        cleaned = [p.strip() for p in prefixes if p and p.strip()]
        if not cleaned:
            cleaned = ["consultá a", "consultá en"]
        config_manager.update_section("ai", {"explicit_prefixes": cleaned})
        return cleaned

    # =========================================================================
    # Local Ollama Health & Hardware Recommendation
    # =========================================================================
    def check_ollama_status(self, base_url: str | None = None) -> dict[str, Any]:
        if base_url is None:
            prov = self.get_provider("ollama")
            base_url = (prov["base_url"] if prov else "http://127.0.0.1:11434") or "http://127.0.0.1:11434"
        url = base_url.rstrip("/") + "/api/tags"
        hw = _detect_hardware_for_ollama()
        try:
            with httpx.Client(timeout=2.5) as client:
                resp = client.get(url)
                resp.raise_for_status()
                models = [str(m.get("name", "")).strip() for m in resp.json().get("models", []) if m.get("name")]
            return {
                "running": True,
                "has_models": len(models) > 0,
                "models": models,
                "base_url": base_url,
                **hw,
            }
        except Exception:
            return {
                "running": False,
                "has_models": False,
                "models": [],
                "base_url": base_url,
                **hw,
            }

    # =========================================================================
    # Single-provider Query + Automatic Fallback Chain
    # =========================================================================
    def query(
        self,
        provider_id: str,
        prompt: str,
        system_prompt: str | None = None,
        tools: list[Callable[..., Any]] | None = None,
        model_override: str | None = None,
    ) -> dict[str, Any]:
        effective_system_prompt = system_prompt if system_prompt is not None else build_voice_system_prompt()
        provider = self.get_provider(provider_id)
        if provider is None:
            return {"ok": False, "provider": provider_id, "error": f"Proveedor desconocido: {provider_id}"}

        api_key = config_manager.get_secret(_secret_key_name(provider_id)) or ""
        if provider["requires_key"] and not api_key:
            return {
                "ok": False,
                "provider": provider_id,
                "provider_name": provider["name"],
                "missing_key": True,
                "error": f"{provider['name']} no tiene una API Key configurada.",
            }

        rt_before = self._get_state_row(provider_id)
        model_name = model_override or provider["model"]
        started = time.monotonic()

        try:
            if provider_id == "gemini":
                res = self._query_gemini(api_key, model_name, prompt, effective_system_prompt, tools)
            elif provider_id == "ollama":
                res = self._query_ollama(provider["base_url"], model_name, prompt, effective_system_prompt, tools)
            else:
                res = self._query_openai_compatible(
                    api_key=api_key or "not-needed",
                    base_url=provider["base_url"] or None,
                    model=model_name,
                    prompt=prompt,
                    system_prompt=effective_system_prompt,
                    tools=tools,
                )

            # Si venía de un cooldown expirado, limpiarlo y emitir aviso de reactivación
            reactivated_notice: str | None = None
            if rt_before["was_in_cooldown"] or rt_before["backoff_level"] > 0 or rt_before["status"] != "active":
                self.clear_provider_cooldown(provider_id)
                if rt_before["was_in_cooldown"]:
                    reactivated_notice = f"{provider['name']} volvió a estar disponible."
                    self._emit_notice({"type": "reactivated", "provider_id": provider_id, "message": reactivated_notice})

            res["provider"] = provider_id
            res["provider_name"] = provider["name"]
            res["model"] = model_name
            res["latency_ms"] = round((time.monotonic() - started) * 1000)
            if reactivated_notice:
                res["reactivated_notice"] = reactivated_notice
            return res
        except Exception as exc:
            err_info = classify_provider_error(exc)
            sanitized = err_info["message"]
            logger.warning("Error consultando proveedor %s (%s): %s", provider_id, err_info["kind"], sanitized)
            cooldown_info: dict[str, Any] = {}
            if err_info["kind"] in ("quota", "no_credit", "invalid_key"):
                cooldown_info = self._record_provider_failure(provider_id, err_info)
            return {
                "ok": False,
                "provider": provider_id,
                "provider_name": provider["name"],
                "model": model_name,
                "latency_ms": round((time.monotonic() - started) * 1000),
                "error_kind": err_info["kind"],
                "status_code": err_info["status_code"],
                "cooldown": cooldown_info,
                "error": sanitized,
            }

    def query_with_fallback(
        self,
        prompt: str,
        preferred_provider: str | None = None,
        system_prompt: str | None = None,
        tools: list[Callable[..., Any]] | None = None,
    ) -> dict[str, Any]:
        effective_system_prompt = system_prompt if system_prompt is not None else build_voice_system_prompt()
        """Consulta siguiendo la cadena de prioridad (nube -> free -> local Ollama).
        Ante 429/402/cuota marca cooldown_until, emite aviso breve y salta al siguiente proveedor disponible.
        """
        info = self.list_providers()
        auto_fallback = bool(info.get("auto_fallback", True))
        by_id = {p["id"]: p for p in info["providers"]}
        primary_id = preferred_provider or info["default_provider"]

        # Si el usuario eligió Ollama directamente o el fallback está desactivado, consulta directa
        if not auto_fallback or primary_id == "ollama":
            return self.query(primary_id, prompt, system_prompt=effective_system_prompt, tools=tools)

        # Armar cadena de candidatos en la nube respetando priority_order
        ordered_ids: list[str] = []
        if primary_id in CLOUD_PROVIDERS and primary_id in by_id:
            ordered_ids.append(primary_id)
        for pid in info["priority_order"]:
            if pid in CLOUD_PROVIDERS and pid not in ordered_ids and pid in by_id:
                ordered_ids.append(pid)

        # Filtrar candidatos configurados (con clave o sin requerir clave) y habilitados
        candidates: list[dict[str, Any]] = []
        skipped_in_cooldown: list[dict[str, Any]] = []
        for pid in ordered_ids:
            p = by_id[pid]
            if not p["ready"]:
                continue
            if pid != primary_id and not p["enabled"]:
                continue
            if p["runtime_status"] in ("cooldown", "no_credit") and p["cooldown_remaining_seconds"] > 0:
                skipped_in_cooldown.append(p)
                continue
            if p["runtime_status"] == "invalid_key":
                continue
            candidates.append(p)

        notices: list[str] = []
        last_error: dict[str, Any] | None = None

        for idx, cand in enumerate(candidates):
            res = self.query(cand["id"], prompt, system_prompt=effective_system_prompt, tools=tools)
            if res.get("ok"):
                if res.get("reactivated_notice"):
                    notices.append(res["reactivated_notice"])
                res["fallback_notices"] = notices
                res["used_fallback"] = cand["id"] != primary_id
                return res

            last_error = res
            kind = res.get("error_kind", "other")
            next_cand = candidates[idx + 1] if (idx + 1) < len(candidates) else None

            if kind in ("quota", "no_credit"):
                reason_txt = "se quedó sin crédito" if kind == "no_credit" else "llegó al límite"
                if next_cand:
                    notice = f"{cand['name']} {reason_txt}, pasando a {next_cand['name']}."
                else:
                    notice = f"{cand['name']} {reason_txt}."
                notices.append(notice)
                self._emit_notice({"type": "fallback", "from": cand["id"], "to": next_cand["id"] if next_cand else None, "message": notice})
                continue
            if kind == "invalid_key" and next_cand:
                notice = f"{cand['name']} tiene API Key inválida, pasando a {next_cand['name']}."
                notices.append(notice)
                self._emit_notice({"type": "fallback", "from": cand["id"], "to": next_cand["id"], "message": notice})
                continue
            # Error transitorio distinto: probar siguiente si existe
            if next_cand:
                notice = f"{cand['name']} no respondió, intentando con {next_cand['name']}."
                notices.append(notice)
                continue

        # Sin proveedores en la nube disponibles -> intentar Ollama local
        ollama_status = self.check_ollama_status()
        if ollama_status["running"] and ollama_status["has_models"]:
            ollama_prov = by_id.get("ollama") or {}
            configured_model = str(ollama_prov.get("model") or "").strip()
            chosen_model = configured_model if configured_model in ollama_status["models"] else ollama_status["models"][0]
            local_notice = "Sin cupo en las IAs en la nube; pasando a la IA local (Ollama)."
            notices.append(local_notice)
            self._emit_notice({"type": "fallback_local", "to": "ollama", "model": chosen_model, "message": local_notice})
            local_res = self.query(
                "ollama",
                prompt,
                system_prompt=effective_system_prompt,
                tools=tools,
                model_override=chosen_model,
            )
            local_res["fallback_notices"] = notices
            local_res["used_fallback"] = True
            return local_res

        # Ningún proveedor nube ni Ollama local disponible -> sugerencia guiada de Ollama (sin instalar nada)
        msg = (
            "Todas las IAs en la nube alcanzaron su límite o no están disponibles, "
            "y no se detectó Ollama local con modelos descargados. "
            "Podés configurar Ollama local o esperar a que se renueve el cupo."
        )
        self._emit_notice(
            {
                "type": "ollama_suggestion",
                "message": msg,
                "ollama_suggestion": ollama_status,
            }
        )
        return {
            "ok": False,
            "provider": primary_id,
            "provider_name": by_id.get(primary_id, {}).get("name", primary_id),
            "all_exhausted": True,
            "fallback_notices": notices,
            "ollama_suggestion": ollama_status,
            "last_error": last_error.get("error") if last_error else None,
            "error": msg,
        }

    def test_connection(self, provider_id: str) -> dict[str, Any]:
        return self.query(
            provider_id=provider_id,
            prompt="Respondé únicamente con la palabra: OK",
            system_prompt="Sos un asistente de diagnóstico. Respondé en una sola palabra.",
            tools=None,
        )

    def _query_gemini(
        self,
        api_key: str,
        model: str,
        prompt: str,
        system_prompt: str,
        tools: list[Callable[..., Any]] | None,
    ) -> dict[str, Any]:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        config_kwargs: dict[str, Any] = {"system_instruction": system_prompt}
        if tools:
            config_kwargs["tools"] = tools

        response = client.models.generate_content(
            model=model or "gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(**config_kwargs),
        )
        text = (response.text or "").strip()
        return {"ok": True, "text": text or "Listo.", "tool_calls_executed": []}

    def _query_openai_compatible(
        self,
        api_key: str,
        base_url: str | None,
        model: str,
        prompt: str,
        system_prompt: str,
        tools: list[Callable[..., Any]] | None,
    ) -> dict[str, Any]:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=base_url, timeout=25.0)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ]
        tool_schemas = [_callable_to_openai_tool(fn) for fn in (tools or [])]
        tools_by_name = {fn.__name__: fn for fn in (tools or [])}

        kwargs: dict[str, Any] = {"model": model, "messages": messages}
        if tool_schemas:
            kwargs["tools"] = tool_schemas
            kwargs["tool_choice"] = "auto"

        completion = client.chat.completions.create(**kwargs)
        choice = completion.choices[0].message
        executed: list[dict[str, Any]] = []

        if getattr(choice, "tool_calls", None):
            messages.append(choice.model_dump())
            for tc in choice.tool_calls:
                fn_name = tc.function.name
                fn = tools_by_name.get(fn_name)
                if fn is None:
                    continue
                args = json.loads(tc.function.arguments or "{}")
                tool_out = fn(**args)
                executed.append({"tool": fn_name, "args": args, "result": tool_out})
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(tool_out, ensure_ascii=False),
                    }
                )
            followup = client.chat.completions.create(model=model, messages=messages)
            final_text = (followup.choices[0].message.content or "").strip()
            return {"ok": True, "text": final_text or "Acción ejecutada.", "tool_calls_executed": executed}

        return {"ok": True, "text": (choice.content or "").strip(), "tool_calls_executed": executed}

    def _query_ollama(
        self,
        base_url: str,
        model: str,
        prompt: str,
        system_prompt: str,
        tools: list[Callable[..., Any]] | None,
    ) -> dict[str, Any]:
        url = (base_url or "http://127.0.0.1:11434").rstrip("/") + "/api/chat"
        payload: dict[str, Any] = {
            "model": model or "llama3.2",
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
        }
        if tools:
            payload["tools"] = [_callable_to_openai_tool(fn) for fn in tools]

        with httpx.Client(timeout=30.0) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()

        msg = data.get("message", {})
        executed: list[dict[str, Any]] = []
        tool_calls = msg.get("tool_calls") or []
        tools_by_name = {fn.__name__: fn for fn in (tools or [])}
        if tool_calls:
            for tc in tool_calls:
                fn_info = tc.get("function", {})
                fn = tools_by_name.get(fn_info.get("name", ""))
                if fn:
                    args = fn_info.get("arguments") or {}
                    tool_out = fn(**args)
                    executed.append({"tool": fn.__name__, "args": args, "result": tool_out})
        text = str(msg.get("content", "")).strip() or ("Acción ejecutada." if executed else "Sin respuesta.")
        return {"ok": True, "text": text, "tool_calls_executed": executed}


ai_provider_manager = AIProviderManager()

"""Multi-AI BYOK connector supporting 6 distinct providers.

Providers:
1. gemini (google-genai SDK)
2. groq (Groq OpenAI-compatible fast endpoint)
3. openai (OpenAI / ChatGPT)
4. xai_grok (xAI Grok API)
5. ollama (local, no API key required)
6. openai_compatible (custom base URL + model)

API keys are stored exclusively in the OS keyring (Windows Credential Manager)
and are never written to config.json, SQLite, or logs.
"""

from __future__ import annotations

import inspect
import json
import logging
import time
from typing import Any, Callable

import httpx

from backend.core.config import config_manager

logger = logging.getLogger("sitges_home.ai_providers")

VALID_PROVIDERS = ("gemini", "groq", "openai", "xai_grok", "ollama", "openai_compatible")

VOICE_SYSTEM_PROMPT = (
    "Sos Sitges Home, un asistente doméstico de escritorio en español. "
    "Respondé de forma clara, directa y natural en 2 a 4 oraciones pensadas para leerse en voz alta, "
    "sin markdown complejo ni listas largas salvo que el usuario lo pida."
)


def _secret_key_name(provider_id: str) -> str:
    return f"ai_api_key_{provider_id}"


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
    def list_providers(self) -> dict[str, Any]:
        ai_cfg = config_manager.get_section("ai")
        providers_cfg = ai_cfg.get("providers", {})
        items: list[dict[str, Any]] = []

        for pid in VALID_PROVIDERS:
            entry = dict(providers_cfg.get(pid, {}))
            has_key = bool(config_manager.get_secret(_secret_key_name(pid)))
            items.append(
                {
                    "id": pid,
                    "name": entry.get("name", pid),
                    "enabled": bool(entry.get("enabled", False)),
                    "model": entry.get("model", ""),
                    "base_url": entry.get("base_url", ""),
                    "aliases": list(entry.get("aliases", [])),
                    "requires_key": bool(entry.get("requires_key", True)),
                    "key_url": entry.get("key_url", ""),
                    "has_key": has_key,
                    "ready": (not entry.get("requires_key", True)) or has_key,
                }
            )

        return {
            "default_provider": ai_cfg.get("default_provider", "gemini"),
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
        return config_manager.set_secret(_secret_key_name(provider_id), clean)

    def delete_api_key(self, provider_id: str) -> bool:
        if provider_id not in VALID_PROVIDERS:
            raise ValueError(f"Proveedor desconocido: {provider_id}")
        return config_manager.delete_secret(_secret_key_name(provider_id))

    def update_provider(self, provider_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        if provider_id not in VALID_PROVIDERS:
            raise ValueError(f"Proveedor desconocido: {provider_id}")
        allowed = {"enabled", "model", "base_url", "aliases"}
        safe_updates = {k: v for k, v in updates.items() if k in allowed}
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

    def query(
        self,
        provider_id: str,
        prompt: str,
        system_prompt: str = VOICE_SYSTEM_PROMPT,
        tools: list[Callable[..., Any]] | None = None,
    ) -> dict[str, Any]:
        provider = self.get_provider(provider_id)
        if provider is None:
            return {"ok": False, "provider": provider_id, "error": f"Proveedor desconocido: {provider_id}"}

        api_key = config_manager.get_secret(_secret_key_name(provider_id)) or ""
        if provider["requires_key"] and not api_key:
            return {
                "ok": False,
                "provider": provider_id,
                "missing_key": True,
                "error": f"{provider['name']} no tiene una API Key configurada.",
            }

        started = time.monotonic()
        try:
            if provider_id == "gemini":
                res = self._query_gemini(api_key, provider["model"], prompt, system_prompt, tools)
            elif provider_id == "ollama":
                res = self._query_ollama(provider["base_url"], provider["model"], prompt, system_prompt, tools)
            else:
                res = self._query_openai_compatible(
                    api_key=api_key or "not-needed",
                    base_url=provider["base_url"] or None,
                    model=provider["model"],
                    prompt=prompt,
                    system_prompt=system_prompt,
                    tools=tools,
                )
            res["provider"] = provider_id
            res["provider_name"] = provider["name"]
            res["model"] = provider["model"]
            res["latency_ms"] = round((time.monotonic() - started) * 1000)
            return res
        except Exception as exc:
            logger.warning("Error consultando proveedor %s: %s", provider_id, exc)
            return {
                "ok": False,
                "provider": provider_id,
                "provider_name": provider["name"],
                "model": provider["model"],
                "latency_ms": round((time.monotonic() - started) * 1000),
                "error": str(exc),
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

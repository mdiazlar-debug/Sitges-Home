"""Modular Fixture Loader (Option C contract: manifest.json + fixture.py)."""

from __future__ import annotations

import importlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from backend.core.config import config_manager


@dataclass
class LoadedFixture:
    id: str
    manifest: dict[str, Any]
    enabled: bool
    module_path: str
    router: APIRouter | None = None
    tools: list[Callable[..., Any]] = field(default_factory=list)
    local_handlers: dict[str, Callable[..., Any]] = field(default_factory=dict)
    error: str | None = None

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.manifest.get("name", self.id),
            "version": self.manifest.get("version", "0.1.0"),
            "description": self.manifest.get("description", ""),
            "category": self.manifest.get("category", "general"),
            "enabled": self.enabled,
            "enabled_by_default": self.manifest.get("enabled_by_default", True),
            "permissions": self.manifest.get("permissions", []),
            "settings_schema": self.manifest.get("settings_schema", {}),
            "ui_card": self.manifest.get("ui_card", {}),
            "voice_triggers": self.manifest.get("voice_triggers", []),
            "tools_count": len(self.tools),
            "has_router": self.router is not None,
            "error": self.error,
        }


def _default_fixtures_dir() -> Path:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            cand = Path(meipass) / "backend" / "fixtures"
            if cand.exists():
                return cand
        exe_cand = Path(sys.executable).resolve().parent / "_internal" / "backend" / "fixtures"
        if exe_cand.exists():
            return exe_cand
    return Path(__file__).resolve().parent.parent / "fixtures"


class FixtureLoader:
    def __init__(self, fixtures_dir: Path | None = None) -> None:
        self.fixtures_dir = fixtures_dir or _default_fixtures_dir()
        self._fixtures: dict[str, LoadedFixture] = {}

    def discover_and_register(self, app: FastAPI) -> list[LoadedFixture]:
        saved_enabled = config_manager.get_section("fixtures").get("enabled", {})
        loaded: list[LoadedFixture] = []

        if not self.fixtures_dir.exists():
            return loaded

        for manifest_path in sorted(self.fixtures_dir.glob("*/manifest.json")):
            fixture_dir = manifest_path.parent
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception as exc:
                fid = fixture_dir.name
                self._fixtures[fid] = LoadedFixture(
                    id=fid,
                    manifest={"id": fid, "name": fid},
                    enabled=False,
                    module_path=str(fixture_dir),
                    error=f"Error leyendo manifest.json: {exc}",
                )
                continue

            fid = str(manifest.get("id") or fixture_dir.name)
            enabled = bool(saved_enabled.get(fid, manifest.get("enabled_by_default", True)))
            module_name = f"backend.fixtures.{fixture_dir.name}.fixture"

            fixture_entry = LoadedFixture(
                id=fid,
                manifest=manifest,
                enabled=enabled,
                module_path=module_name,
            )

            try:
                mod = importlib.import_module(module_name)
                router = getattr(mod, "router", None)
                tools = list(getattr(mod, "TOOLS", []))
                local_handlers = dict(getattr(mod, "LOCAL_HANDLERS", {}))

                fixture_entry.router = router
                fixture_entry.tools = tools
                fixture_entry.local_handlers = local_handlers

                if isinstance(router, APIRouter):
                    app.include_router(router, prefix=f"/api/fixtures/{fid}", tags=[f"fixture:{fid}"])
            except Exception as exc:
                fixture_entry.error = f"Error cargando módulo: {exc}"
                fixture_entry.enabled = False

            self._fixtures[fid] = fixture_entry
            loaded.append(fixture_entry)

        # Middleware para bloquear llamadas HTTP a fixtures desactivados en caliente
        # Nunca intercepta preflight CORS (OPTIONS)
        @app.middleware("http")
        async def _fixture_enabled_guard(request: Request, call_next):
            if request.method == "OPTIONS":
                return await call_next(request)
            path = request.url.path
            prefix = "/api/fixtures/"
            if path.startswith(prefix):
                rest = path[len(prefix) :]
                parts = rest.split("/", 1)
                if len(parts) == 2 and parts[0] in self._fixtures:
                    fid = parts[0]
                    subpath = parts[1]
                    if subpath != "toggle" and not self._fixtures[fid].enabled:
                        return JSONResponse(
                            status_code=503,
                            content={
                                "detail": f"El fixture '{fid}' está desactivado.",
                                "fixture_id": fid,
                                "disabled": True,
                            },
                        )
            return await call_next(request)

        return loaded

    def list_fixtures(self) -> list[dict[str, Any]]:
        return [item.to_public_dict() for item in self._fixtures.values()]

    def get_fixture(self, fixture_id: str) -> LoadedFixture | None:
        return self._fixtures.get(fixture_id)

    def set_enabled(self, fixture_id: str, enabled: bool) -> dict[str, Any]:
        fixture = self._fixtures.get(fixture_id)
        if fixture is None:
            raise HTTPException(status_code=404, detail=f"Fixture '{fixture_id}' no encontrado")

        fixture.enabled = bool(enabled)
        enabled_map = config_manager.get_section("fixtures").get("enabled", {})
        enabled_map[fixture_id] = fixture.enabled
        config_manager.update_section("fixtures", {"enabled": enabled_map})
        config_manager.log_event(
            "info",
            "fixture_loader",
            f"Fixture '{fixture_id}' {'activado' if fixture.enabled else 'desactivado'}",
        )
        return fixture.to_public_dict()

    def get_active_tools(self) -> list[Callable[..., Any]]:
        tools: list[Callable[..., Any]] = []
        for fixture in self._fixtures.values():
            if fixture.enabled:
                tools.extend(fixture.tools)
        return tools


fixture_loader = FixtureLoader()

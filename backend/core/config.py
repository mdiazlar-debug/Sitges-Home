"""Configuration manager (config.json + SQLite hub.db + keyring secrets)."""

from __future__ import annotations

import copy
import json
import os
import sqlite3
import sys
import threading
from pathlib import Path
from typing import Any

from backend.core.branding import BRANDING

try:
    import keyring
except Exception:  # pragma: no cover - optional fallback in restricted envs
    keyring = None  # type: ignore[assignment]


DEFAULT_CONFIG: dict[str, Any] = {
    "display": {
        "control_monitor_id": None,
        "tv_monitor_id": None,
        "overlay_monitor_id": None,
    },
    "keep_awake": {
        "enabled": False,
        "keep_display_on": False,
        "only_when_plugged_in": True,
    },
    "fixtures": {
        "enabled": {},
    },
    "auth": {
        "authenticated": False,
        "mode": "guest",
        "provider": None,
        "display_name": "Invitado",
        "subtitle": "Solo local",
        "email": None,
        "avatar_url": None,
        "last_backup_at": None,
    },
    "onboarding": {
        "completed": False,
        "guest_mode_allowed": True,
        "required_steps": ["voice_model", "primary_ai"],
        "optional_steps": ["google_drive"],
    },
    "remote": {
        "enabled": False,
        "host": BRANDING.default_host,
        "port": BRANDING.default_port,
    },
    "system": {
        "autostart": False,
        "language": "es",
        "mic_muted": False,
    },
}


def resolve_data_dir() -> Path:
    env_dir = os.environ.get("SITGES_HOME_DATA_DIR", "").strip()
    if env_dir:
        base = Path(env_dir)
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        base = Path(appdata) / BRANDING.app_slug
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / BRANDING.app_slug
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        base = Path(xdg) / BRANDING.app_slug

    base.mkdir(parents=True, exist_ok=True)
    return base


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


class ConfigManager:
    def __init__(self, data_dir: Path | None = None) -> None:
        self._lock = threading.RLock()
        self.data_dir = data_dir or resolve_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.data_dir / "config.json"
        self.db_path = self.data_dir / "hub.db"
        self.browser_profiles_dir = self.data_dir / "browser_profiles"
        self.browser_profiles_dir.mkdir(parents=True, exist_ok=True)

        self._config: dict[str, Any] = self._load_config()
        self._init_db()

    def _load_config(self) -> dict[str, Any]:
        if not self.config_path.exists():
            data = copy.deepcopy(DEFAULT_CONFIG)
            self._write_config_unlocked(data)
            return data
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            merged = _deep_merge(DEFAULT_CONFIG, raw if isinstance(raw, dict) else {})
            return merged
        except Exception:
            data = copy.deepcopy(DEFAULT_CONFIG)
            self._write_config_unlocked(data)
            return data

    def _write_config_unlocked(self, data: dict[str, Any]) -> None:
        tmp_path = self.config_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(self.config_path)

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kv_store (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS power_originals (
                    setting_name TEXT PRIMARY KEY,
                    original_value TEXT NOT NULL,
                    saved_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    level TEXT NOT NULL,
                    source TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.commit()

    def get_all(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._config)

    def get_section(self, section: str) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._config.get(section, {}))

    def update_section(self, section: str, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            current = self._config.get(section, {})
            if isinstance(current, dict):
                self._config[section] = _deep_merge(current, updates)
            else:
                self._config[section] = copy.deepcopy(updates)
            self._write_config_unlocked(self._config)
            return copy.deepcopy(self._config[section])

    def get_auth_status(self) -> dict[str, Any]:
        auth = self.get_section("auth")
        auth["backup_extension"] = BRANDING.backup_extension
        auth["drive_backup_folder"] = BRANDING.drive_backup_folder
        return auth

    def log_event(self, level: str, source: str, message: str) -> None:
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    "INSERT INTO events_log (level, source, message) VALUES (?, ?, ?)",
                    (level, source, message),
                )
                conn.commit()
        except Exception:
            pass

    # --- Secret management via OS keyring (never plaintext in config.json) ---
    def get_secret(self, name: str) -> str | None:
        if keyring is None:
            return None
        try:
            return keyring.get_password(BRANDING.keyring_service, name)
        except Exception:
            return None

    def set_secret(self, name: str, value: str) -> bool:
        if keyring is None:
            return False
        try:
            keyring.set_password(BRANDING.keyring_service, name, value)
            return True
        except Exception:
            return False

    def delete_secret(self, name: str) -> bool:
        if keyring is None:
            return False
        try:
            keyring.delete_password(BRANDING.keyring_service, name)
            return True
        except Exception:
            return False


config_manager = ConfigManager()

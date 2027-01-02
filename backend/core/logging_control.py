"""Dynamic runtime logging controller for %APPDATA%\\sitges-home\\logs\\backend.log."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from backend.core.branding import BRANDING
from backend.core.config import config_manager

LOG_MAX_BYTES = 2 * 1024 * 1024  # 2 MB
LOG_BACKUP_COUNT = 2

# Loggers ruidosos de terceros que nunca aportan valor en backend.log en nivel INFO
NOISY_INFO_LOGGERS = (
    "apscheduler.executors.default",
    "apscheduler.scheduler",
    "httpx",
    "httpcore",
    "faster_whisper",
)


class VerboseLogFilter(logging.Filter):
    """Permite siempre WARNING/ERROR/CRITICAL y [startup]; filtra INFO según verbose_logging."""

    def __init__(self, verbose: bool = False) -> None:
        super().__init__()
        self.verbose = bool(verbose)

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno >= logging.WARNING:
            return True
        msg = record.getMessage()
        if "[startup]" in msg:
            return True
        if not self.verbose:
            return False
        # Incluso en modo verbose, evitar el spam periódico de APScheduler/httpx
        if record.name.startswith(NOISY_INFO_LOGGERS):
            return False
        return True


class LoggingController:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._handler: RotatingFileHandler | None = None
        self._filter = VerboseLogFilter(verbose=False)
        self._configured = False

    def logs_dir(self) -> Path:
        d = config_manager.data_dir / "logs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def log_path(self) -> Path:
        return self.logs_dir() / "backend.log"

    def is_verbose(self) -> bool:
        return bool(config_manager.get_section("system").get("verbose_logging", False))

    def configure(self) -> Path:
        with self._lock:
            log_file = self.log_path()
            # Protección --noconsole en PyInstaller
            if sys.stdout is None or sys.stderr is None:
                try:
                    stream = open(log_file, "a", encoding="utf-8", errors="replace", buffering=1)
                    if sys.stdout is None:
                        sys.stdout = stream
                    if sys.stderr is None:
                        sys.stderr = stream
                except Exception:
                    pass

            self._filter.verbose = self.is_verbose()
            root = logging.getLogger()
            root.setLevel(logging.INFO)

            if self._handler is None:
                handler = RotatingFileHandler(
                    log_file,
                    maxBytes=LOG_MAX_BYTES,
                    backupCount=LOG_BACKUP_COUNT,
                    encoding="utf-8",
                )
                handler.setFormatter(
                    logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
                )
                handler.addFilter(self._filter)
                root.addHandler(handler)
                self._handler = handler

            if not self._configured:
                self._configured = True
                logging.getLogger("sitges_home.main").info(
                    "[startup] version=%s frozen=%s data_dir=%s verbose=%s",
                    BRANDING.app_version,
                    bool(getattr(sys, "frozen", False)),
                    str(config_manager.data_dir),
                    self._filter.verbose,
                )
            return log_file

    def set_verbose(self, enabled: bool) -> dict[str, Any]:
        flag = bool(enabled)
        with self._lock:
            config_manager.update_section("system", {"verbose_logging": flag})
            self._filter.verbose = flag
        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        log_file = self.log_path()
        size = log_file.stat().st_size if log_file.is_file() else 0
        return {
            "verbose_logging": self.is_verbose(),
            "log_path": str(log_file),
            "logs_dir": str(self.logs_dir()),
            "size_bytes": size,
            "exists": log_file.is_file(),
            "max_bytes": LOG_MAX_BYTES,
            "backup_count": LOG_BACKUP_COUNT,
        }

    def clear_log(self) -> dict[str, Any]:
        with self._lock:
            log_file = self.log_path()
            if self._handler is not None:
                self._handler.acquire()
                try:
                    if self._handler.stream is not None:
                        self._handler.stream.flush()
                        self._handler.stream.seek(0)
                        self._handler.stream.truncate(0)
                    elif log_file.is_file():
                        log_file.write_text("", encoding="utf-8")
                finally:
                    self._handler.release()
            elif log_file.is_file():
                log_file.write_text("", encoding="utf-8")

            for i in range(1, LOG_BACKUP_COUNT + 1):
                rotated = Path(f"{log_file}.{i}")
                rotated.unlink(missing_ok=True)
        return self.get_status()

    def open_logs_folder(self) -> dict[str, Any]:
        folder = self.logs_dir()
        try:
            if sys.platform == "win32":
                os.startfile(str(folder))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(folder)])
            else:
                subprocess.Popen(["xdg-open", str(folder)])
            return {"ok": True, "logs_dir": str(folder)}
        except Exception as exc:
            return {"ok": False, "logs_dir": str(folder), "error": str(exc)}


logging_controller = LoggingController()

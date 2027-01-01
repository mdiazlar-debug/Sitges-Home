"""Guided voice model manager (Vosk, faster-whisper, optional Piper).

Models are always downloaded to the user data directory (never inside the repo or installer),
with real-time progress reporting, cancellation, and integrity checks.
"""

from __future__ import annotations

import logging
import shutil
import threading
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

import httpx

from backend.core.config import config_manager

logger = logging.getLogger("sitges_home.model_manager")


@dataclass(frozen=True)
class ModelSpec:
    id: str
    kind: str  # "vosk" | "whisper" | "piper"
    name: str
    description: str
    size_mb: int
    url: str
    folder_name: str
    required: bool = False
    whisper_size: str | None = None
    note: str = ""


MODEL_CATALOG: dict[str, ModelSpec] = {
    "vosk-es": ModelSpec(
        id="vosk-es",
        kind="vosk",
        name="Vosk Español Compacto (0.42)",
        description="Detección local de palabra de activación (wake word) editable en caliente sin reentrenar.",
        size_mb=39,
        url="https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip",
        folder_name="vosk-model-small-es-0.42",
        required=True,
    ),
    "whisper-tiny": ModelSpec(
        id="whisper-tiny",
        kind="whisper",
        name="Whisper Tiny (rápido)",
        description="Transcripción local ultrarrápida para PCs con pocos recursos.",
        size_mb=75,
        url="Systran/faster-whisper-tiny",
        folder_name="whisper-tiny",
        whisper_size="tiny",
    ),
    "whisper-base": ModelSpec(
        id="whisper-base",
        kind="whisper",
        name="Whisper Base (recomendado)",
        description="Balance óptimo entre velocidad y precisión en español rioplatense y neutro.",
        size_mb=145,
        url="Systran/faster-whisper-base",
        folder_name="whisper-base",
        required=True,
        whisper_size="base",
    ),
    "whisper-small": ModelSpec(
        id="whisper-small",
        kind="whisper",
        name="Whisper Small (alta precisión)",
        description="Mayor precisión en ambientes con TV o ruido de fondo (usa más RAM/CPU).",
        size_mb=480,
        url="Systran/faster-whisper-small",
        folder_name="whisper-small",
        whisper_size="small",
    ),
    "piper-es": ModelSpec(
        id="piper-es",
        kind="piper",
        name="Piper TTS Offline (Español AR)",
        description="Síntesis de voz 100% offline como respaldo sin internet.",
        size_mb=65,
        url="https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_AR/daniela/high/es_AR-daniela-high.onnx",
        folder_name="piper-es-ar",
        required=False,
        note="Opcional: Piper tiene menos variantes rioplatenses y menor naturalidad que edge-tts.",
    ),
}


class ModelManager:
    def __init__(self) -> None:
        self.models_dir = config_manager.data_dir / "models"
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._active_downloads: dict[str, dict[str, Any]] = {}
        self._cancel_flags: dict[str, threading.Event] = {}
        self._progress_callback: Callable[[dict[str, Any]], None] | None = None

    def set_progress_callback(self, cb: Callable[[dict[str, Any]], None]) -> None:
        self._progress_callback = cb

    def _emit_progress(self, payload: dict[str, Any]) -> None:
        if self._progress_callback:
            try:
                self._progress_callback(payload)
            except Exception:
                pass

    def get_model_path(self, model_id: str) -> Path | None:
        spec = MODEL_CATALOG.get(model_id)
        if spec is None:
            return None
        path = self.models_dir / spec.folder_name
        return path if self._is_installed(spec, path) else None

    def get_vosk_model_path(self) -> Path | None:
        return self.get_model_path("vosk-es")

    def get_whisper_model_path(self, size: str = "base") -> Path | None:
        return self.get_model_path(f"whisper-{size}")

    def resolve_active_whisper(self, preferred_size: str = "base") -> tuple[str | None, Path | None]:
        """Devuelve (size, path) estrictamente desde models_dir (cero descargas ocultas en ~/.cache)."""
        preferred_path = self.get_whisper_model_path(preferred_size)
        if preferred_path is not None:
            return (preferred_size, preferred_path)
        for fallback_size in ("base", "tiny", "small"):
            path = self.get_whisper_model_path(fallback_size)
            if path is not None:
                return (fallback_size, path)
        return (None, None)

    def _is_installed(self, spec: ModelSpec, path: Path) -> bool:
        if not path.exists():
            return False
        if spec.kind == "vosk":
            return (path / "conf" / "model.conf").exists() or (path / "am" / "final.mdl").exists()
        if spec.kind == "whisper":
            return (path / "model.bin").exists()
        if spec.kind == "piper":
            return any(path.glob("*.onnx"))
        return False

    def list_models(self) -> list[dict[str, Any]]:
        voice_cfg = config_manager.get_section("voice")
        preferred_whisper = str(voice_cfg.get("whisper_size", "base"))
        active_whisper_size, _ = self.resolve_active_whisper(preferred_whisper)
        vosk_installed = self.get_vosk_model_path() is not None
        piper_active = voice_cfg.get("tts_engine") == "piper" and self.get_model_path("piper-es") is not None

        result: list[dict[str, Any]] = []
        with self._lock:
            for spec in MODEL_CATALOG.values():
                path = self.models_dir / spec.folder_name
                installed = self._is_installed(spec, path)
                dl = self._active_downloads.get(spec.id)
                is_active = False
                if spec.kind == "vosk":
                    is_active = installed and vosk_installed
                elif spec.kind == "whisper":
                    is_active = installed and (spec.whisper_size == active_whisper_size)
                elif spec.kind == "piper":
                    is_active = installed and piper_active

                result.append(
                    {
                        **asdict(spec),
                        "installed": installed,
                        "active": is_active,
                        "path": str(path) if installed else None,
                        "downloading": dl is not None and dl.get("status") == "downloading",
                        "progress": dl.get("progress", 100 if installed else 0) if dl else (100 if installed else 0),
                        "status": dl.get("status") if dl else ("installed" if installed else "not_installed"),
                        "error": dl.get("error") if dl else None,
                    }
                )
        return result

    def start_download(self, model_id: str) -> dict[str, Any]:
        spec = MODEL_CATALOG.get(model_id)
        if spec is None:
            raise ValueError(f"Modelo desconocido: {model_id}")

        with self._lock:
            current = self._active_downloads.get(model_id)
            if current and current.get("status") == "downloading":
                return current

            cancel_ev = threading.Event()
            self._cancel_flags[model_id] = cancel_ev
            state = {
                "model_id": model_id,
                "status": "downloading",
                "progress": 0,
                "downloaded_mb": 0.0,
                "total_mb": float(spec.size_mb),
                "error": None,
            }
            self._active_downloads[model_id] = state

        thread = threading.Thread(
            target=self._download_worker,
            args=(spec, cancel_ev),
            daemon=True,
        )
        thread.start()
        return state

    def cancel_download(self, model_id: str) -> dict[str, Any]:
        with self._lock:
            ev = self._cancel_flags.get(model_id)
            if ev:
                ev.set()
            if model_id in self._active_downloads:
                self._active_downloads[model_id]["status"] = "cancelled"
        self._emit_progress({"model_id": model_id, "status": "cancelled", "progress": 0})
        return {"model_id": model_id, "cancelled": True}

    def delete_model(self, model_id: str) -> dict[str, Any]:
        spec = MODEL_CATALOG.get(model_id)
        if spec is None:
            raise ValueError(f"Modelo desconocido: {model_id}")
        target = self.models_dir / spec.folder_name
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        with self._lock:
            self._active_downloads.pop(model_id, None)
        return {"model_id": model_id, "deleted": True}

    def _update_state(self, model_id: str, **updates: Any) -> None:
        with self._lock:
            state = self._active_downloads.setdefault(model_id, {"model_id": model_id})
            state.update(updates)
            snapshot = dict(state)
        self._emit_progress(snapshot)

    def _download_worker(self, spec: ModelSpec, cancel_ev: threading.Event) -> None:
        target_dir = self.models_dir / spec.folder_name
        try:
            if spec.kind == "vosk":
                self._download_vosk_zip(spec, target_dir, cancel_ev)
            elif spec.kind == "whisper":
                self._download_whisper(spec, target_dir, cancel_ev)
            elif spec.kind == "piper":
                self._download_piper(spec, target_dir, cancel_ev)

            if cancel_ev.is_set():
                shutil.rmtree(target_dir, ignore_errors=True)
                self._update_state(spec.id, status="cancelled", progress=0)
                return

            if not self._is_installed(spec, target_dir):
                raise RuntimeError("La verificación de integridad del modelo falló tras la descarga.")

            self._update_state(spec.id, status="installed", progress=100, error=None)
            config_manager.log_event("info", "model_manager", f"Modelo '{spec.id}' instalado correctamente.")
        except Exception as exc:
            logger.exception("Error descargando modelo %s", spec.id)
            self._update_state(spec.id, status="error", error=str(exc))

    def _download_vosk_zip(self, spec: ModelSpec, target_dir: Path, cancel_ev: threading.Event) -> None:
        zip_path = self.models_dir / f"{spec.folder_name}.zip.tmp"
        try:
            with httpx.stream("GET", spec.url, follow_redirects=True, timeout=60.0) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length") or spec.size_mb * 1024 * 1024)
                downloaded = 0
                with open(zip_path, "wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=131072):
                        if cancel_ev.is_set():
                            return
                        fh.write(chunk)
                        downloaded += len(chunk)
                        pct = min(92, int((downloaded / max(1, total)) * 92))
                        self._update_state(
                            spec.id,
                            status="downloading",
                            progress=pct,
                            downloaded_mb=round(downloaded / (1024 * 1024), 1),
                            total_mb=round(total / (1024 * 1024), 1),
                        )

            self._update_state(spec.id, status="extracting", progress=95)
            if target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(self.models_dir)
        finally:
            if zip_path.exists():
                zip_path.unlink(missing_ok=True)

    def _download_whisper(self, spec: ModelSpec, target_dir: Path, cancel_ev: threading.Event) -> None:
        from faster_whisper.utils import download_model

        self._update_state(spec.id, status="downloading", progress=15)
        if cancel_ev.is_set():
            return
        target_dir.mkdir(parents=True, exist_ok=True)
        download_model(spec.whisper_size or "base", output_dir=str(target_dir))
        self._update_state(spec.id, status="downloading", progress=95)

    def _download_piper(self, spec: ModelSpec, target_dir: Path, cancel_ev: threading.Event) -> None:
        target_dir.mkdir(parents=True, exist_ok=True)
        urls = [
            (spec.url, target_dir / "es_AR-daniela-high.onnx"),
            (spec.url + ".json", target_dir / "es_AR-daniela-high.onnx.json"),
        ]
        for idx, (url, dest) in enumerate(urls):
            with httpx.stream("GET", url, follow_redirects=True, timeout=60.0) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length") or spec.size_mb * 1024 * 1024)
                downloaded = 0
                with open(dest, "wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=131072):
                        if cancel_ev.is_set():
                            return
                        fh.write(chunk)
                        downloaded += len(chunk)
                        if idx == 0:
                            pct = min(95, int((downloaded / max(1, total)) * 95))
                            self._update_state(
                                spec.id,
                                status="downloading",
                                progress=pct,
                                downloaded_mb=round(downloaded / (1024 * 1024), 1),
                                total_mb=round(total / (1024 * 1024), 1),
                            )


model_manager = ModelManager()

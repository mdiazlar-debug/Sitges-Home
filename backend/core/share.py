"""LAN Drop (Compartir) module: local text/link/file sharing over LAN with streaming, Range, and AirDrop-like targeting."""

from __future__ import annotations

import logging
import mimetypes
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import unquote, urlparse

from fastapi import HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from backend.core.branding import BRANDING
from backend.core.config import config_manager
from backend.core.os_adapter import os_adapter

logger = logging.getLogger("sitges_home.share")

DEFAULT_MAX_FILE_MB = 500
DEFAULT_RETENTION_HOURS = 24
CHUNK_SIZE = 64 * 1024  # 64 KB streaming chunks
PEER_TTL_SECONDS = 900  # 15 minutos

SAFE_PREVIEW_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
SAFE_PREVIEW_VIDEO_EXTS = {".mp4", ".webm"}
SAFE_PREVIEW_EXTS = SAFE_PREVIEW_IMAGE_EXTS | SAFE_PREVIEW_VIDEO_EXTS

FORCE_ATTACHMENT_EXTS = {
    ".html",
    ".htm",
    ".xhtml",
    ".svg",
    ".xml",
    ".js",
    ".mjs",
    ".cjs",
    ".css",
    ".exe",
    ".msi",
    ".bat",
    ".cmd",
    ".ps1",
    ".vbs",
    ".scr",
    ".com",
    ".hta",
    ".sh",
    ".php",
    ".jar",
    ".lnk",
}

_EXT_RE = re.compile(r"^\.[a-z0-9]{1,12}$")


def sanitize_filename(raw_name: str) -> str:
    """Sanitiza nombres de archivo eliminando path traversal y caracteres de control."""
    cleaned = str(raw_name or "").replace("\\", "/")
    base = Path(cleaned).name
    base = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]+", "_", base).strip(" .")
    if not base or base in (".", ".."):
        base = "archivo"
    return base[:160]


def _safe_extension(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    return ext if _EXT_RE.match(ext) else ""


def is_safe_preview(filename: str) -> str | None:
    ext = Path(filename).suffix.lower()
    if ext in SAFE_PREVIEW_IMAGE_EXTS:
        return "image"
    if ext in SAFE_PREVIEW_VIDEO_EXTS:
        return "video"
    return None


def must_force_attachment(filename: str, mime_type: str = "") -> bool:
    ext = Path(filename).suffix.lower()
    if ext in FORCE_ATTACHMENT_EXTS:
        return True
    low_mime = (mime_type or "").lower()
    if any(t in low_mime for t in ("html", "svg", "javascript", "ecmascript", "xml", "executable")):
        return True
    return ext not in SAFE_PREVIEW_EXTS


def validate_external_http_url(raw_url: str) -> str:
    url = str(raw_url or "").strip()
    if not url or any(ch in url for ch in ("\r", "\n", "\t")):
        raise HTTPException(status_code=400, detail="Enlace inválido.")
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(
            status_code=400,
            detail="Solo se permiten enlaces http:// o https:// para abrir en TV.",
        )
    return url


def _extract_first_url(text: str) -> str | None:
    t = text.strip()
    if re.match(r"^https?://\S+$", t, re.IGNORECASE):
        return t
    m = re.search(r"https?://[^\s]+", t, re.IGNORECASE)
    return m.group(0) if m else None


class ShareManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._peers: dict[str, float] = {}
        self._ensure_schema()

    def shared_dir(self) -> Path:
        d = config_manager.data_dir / "shared_files"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(config_manager.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS shared_items (
                        id TEXT PRIMARY KEY,
                        kind TEXT NOT NULL,
                        text_content TEXT NOT NULL DEFAULT '',
                        original_name TEXT NOT NULL DEFAULT '',
                        stored_name TEXT NOT NULL DEFAULT '',
                        mime_type TEXT NOT NULL DEFAULT 'application/octet-stream',
                        size_bytes INTEGER NOT NULL DEFAULT 0,
                        sender_name TEXT NOT NULL DEFAULT 'Equipo',
                        target_name TEXT NOT NULL DEFAULT 'Todos',
                        created_at TEXT NOT NULL,
                        expires_at TEXT
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    def get_settings(self) -> dict[str, int]:
        sec = config_manager.get_section("share")
        max_mb = int(sec.get("max_file_mb", DEFAULT_MAX_FILE_MB) or DEFAULT_MAX_FILE_MB)
        retention_h = int(sec.get("retention_hours", DEFAULT_RETENTION_HOURS) if sec.get("retention_hours") is not None else DEFAULT_RETENTION_HOURS)
        return {
            "max_file_mb": max(1, min(4096, max_mb)),
            "retention_hours": max(0, min(24 * 90, retention_h)),
        }

    def update_settings(self, max_file_mb: int | None = None, retention_hours: int | None = None) -> dict[str, int]:
        cur = self.get_settings()
        if max_file_mb is not None:
            cur["max_file_mb"] = max(1, min(4096, int(max_file_mb)))
        if retention_hours is not None:
            cur["retention_hours"] = max(0, min(24 * 90, int(retention_hours)))
        config_manager.update_section("share", cur)
        return cur

    def announce_peer(self, peer_name: str | None) -> None:
        clean = str(peer_name or "").strip()[:48]
        if not clean or clean.lower() == "todos":
            return
        with self._lock:
            self._peers[clean] = time.time()

    def list_peers(self) -> list[str]:
        now = time.time()
        with self._lock:
            alive = {k: ts for k, ts in self._peers.items() if now - ts <= PEER_TTL_SECONDS}
            self._peers = alive
            return ["Todos"] + sorted(alive.keys(), key=str.lower)

    def purge_expired(self) -> int:
        self._ensure_schema()
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        removed = 0
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute(
                    "SELECT id, stored_name FROM shared_items WHERE expires_at IS NOT NULL AND expires_at <= ?",
                    (now_iso,),
                ).fetchall()
                for r in rows:
                    stored = str(r["stored_name"] or "")
                    if stored:
                        (self.shared_dir() / stored).unlink(missing_ok=True)
                    conn.execute("DELETE FROM shared_items WHERE id = ?", (r["id"],))
                    removed += 1
                if removed:
                    conn.commit()
            finally:
                conn.close()
        return removed

    def _compute_expires_at(self) -> str | None:
        hours = self.get_settings()["retention_hours"]
        if hours <= 0:
            return None
        return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        kind = str(row["kind"])
        orig_name = str(row["original_name"] or "")
        mime = str(row["mime_type"] or "application/octet-stream")
        text = str(row["text_content"] or "")
        preview_kind = is_safe_preview(orig_name) if kind == "file" else None
        detected_url = _extract_first_url(text) if kind == "text" else None
        can_open_tv = bool(detected_url) if kind == "text" else (preview_kind is not None)
        return {
            "id": str(row["id"]),
            "kind": kind,
            "text_content": text,
            "detected_url": detected_url,
            "original_name": orig_name,
            "mime_type": mime,
            "size_bytes": int(row["size_bytes"] or 0),
            "preview_kind": preview_kind,
            "force_attachment": must_force_attachment(orig_name, mime) if kind == "file" else False,
            "can_open_tv": can_open_tv,
            "sender_name": str(row["sender_name"] or "Equipo"),
            "target_name": str(row["target_name"] or "Todos"),
            "created_at": str(row["created_at"]),
            "expires_at": row["expires_at"],
        }

    def list_items(self, peer_name: str | None = None) -> dict[str, Any]:
        if peer_name:
            self.announce_peer(peer_name)
        self.purge_expired()
        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute("SELECT * FROM shared_items ORDER BY created_at DESC LIMIT 200").fetchall()
            finally:
                conn.close()
        return {
            "items": [self._row_to_dict(r) for r in rows],
            "peers": self.list_peers(),
            "settings": self.get_settings(),
        }

    def create_text_item(
        self,
        text: str,
        sender_name: str = "Equipo",
        target_name: str = "Todos",
    ) -> dict[str, Any]:
        clean_text = str(text or "").strip()
        if not clean_text:
            raise HTTPException(status_code=400, detail="El texto o enlace no puede estar vacío.")
        if len(clean_text) > 50_000:
            raise HTTPException(status_code=400, detail="El texto supera el límite de 50.000 caracteres.")

        sender = (str(sender_name or "").strip() or "Equipo")[:48]
        target = (str(target_name or "").strip() or "Todos")[:48]
        self.announce_peer(sender)

        item_id = uuid.uuid4().hex[:12]
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        expires_at = self._compute_expires_at()

        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    """
                    INSERT INTO shared_items
                        (id, kind, text_content, original_name, stored_name, mime_type, size_bytes, sender_name, target_name, created_at, expires_at)
                    VALUES (?, 'text', ?, '', '', 'text/plain', ?, ?, ?, ?, ?)
                    """,
                    (item_id, clean_text, len(clean_text.encode("utf-8")), sender, target, now_iso, expires_at),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM shared_items WHERE id = ?", (item_id,)).fetchone()
            finally:
                conn.close()
        return self._row_to_dict(row)

    async def save_stream_upload(
        self,
        request: Request,
        filename: str = "archivo",
        content_type: str = "application/octet-stream",
        sender_name: str = "Equipo",
        target_name: str = "Todos",
    ) -> dict[str, Any]:
        orig_name = sanitize_filename(unquote(filename or "archivo"))
        ext = _safe_extension(orig_name)
        item_id = uuid.uuid4().hex[:12]
        stored_name = f"{item_id}{ext}"
        dest = self.shared_dir() / stored_name

        max_mb = self.get_settings()["max_file_mb"]
        max_bytes = max_mb * 1024 * 1024
        total = 0
        try:
            with open(dest, "wb") as out_f:
                async for chunk in request.stream():
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"El archivo supera el límite máximo permitido ({max_mb} MB).",
                        )
                    out_f.write(chunk)
        except HTTPException:
            dest.unlink(missing_ok=True)
            raise
        except Exception as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail=f"Error guardando archivo: {exc}") from exc

        guessed_mime, _ = mimetypes.guess_type(orig_name)
        mime_type = guessed_mime or content_type or "application/octet-stream"
        sender = (unquote(str(sender_name or "")).strip() or "Equipo")[:48]
        target = (unquote(str(target_name or "")).strip() or "Todos")[:48]
        self.announce_peer(sender)

        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        expires_at = self._compute_expires_at()

        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    """
                    INSERT INTO shared_items
                        (id, kind, text_content, original_name, stored_name, mime_type, size_bytes, sender_name, target_name, created_at, expires_at)
                    VALUES (?, 'file', '', ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (item_id, orig_name, stored_name, mime_type, total, sender, target, now_iso, expires_at),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM shared_items WHERE id = ?", (item_id,)).fetchone()
            finally:
                conn.close()
        return self._row_to_dict(row)

    def get_item_row(self, item_id: str) -> sqlite3.Row:
        self.purge_expired()
        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                row = conn.execute("SELECT * FROM shared_items WHERE id = ?", (item_id,)).fetchone()
            finally:
                conn.close()
        if row is None:
            raise HTTPException(status_code=404, detail="Elemento compartido no encontrado o vencido.")
        return row

    def build_file_response(self, item_id: str, request: Request, inline: bool = False) -> Response:
        row = self.get_item_row(item_id)
        if row["kind"] != "file":
            raise HTTPException(status_code=400, detail="El elemento seleccionado es texto, no un archivo.")
        stored_name = str(row["stored_name"] or "")
        orig_name = sanitize_filename(str(row["original_name"] or "archivo"))
        mime_type = str(row["mime_type"] or "application/octet-stream")

        file_path = (self.shared_dir() / stored_name).resolve()
        if self.shared_dir().resolve() not in file_path.parents or not file_path.is_file():
            raise HTTPException(status_code=404, detail="Archivo no disponible en disco.")

        file_size = file_path.stat().st_size
        force_att = must_force_attachment(orig_name, mime_type)
        disposition = "inline" if (inline and not force_att) else "attachment"
        safe_cd_name = orig_name.replace('"', "_")

        base_headers = {
            "Accept-Ranges": "bytes",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'{disposition}; filename="{safe_cd_name}"',
            "Cache-Control": "private, no-store",
        }

        range_header = request.headers.get("range")
        start = 0
        end = max(0, file_size - 1)
        status_code = 200

        if range_header and range_header.lower().startswith("bytes=") and file_size > 0:
            spec = range_header[6:].split(",", 1)[0].strip()
            parts = spec.split("-", 1)
            try:
                if parts[0] == "":
                    # Suffix range: bytes=-500
                    suffix = int(parts[1])
                    start = max(0, file_size - suffix)
                    end = file_size - 1
                else:
                    start = int(parts[0])
                    end = int(parts[1]) if len(parts) > 1 and parts[1] else file_size - 1
            except ValueError as exc:
                raise HTTPException(status_code=416, detail="Cabecera Range inválida.") from exc

            if start < 0 or start >= file_size or end < start:
                raise HTTPException(status_code=416, detail="Rango fuera de límites.")
            end = min(end, file_size - 1)
            status_code = 206
            base_headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"

        content_length = (end - start + 1) if file_size > 0 else 0
        base_headers["Content-Length"] = str(content_length)

        def _iter_file() -> Iterator[bytes]:
            with open(file_path, "rb") as f:
                f.seek(start)
                remaining = content_length
                while remaining > 0:
                    data = f.read(min(CHUNK_SIZE, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        return StreamingResponse(
            _iter_file(),
            status_code=status_code,
            media_type="application/octet-stream" if force_att else mime_type,
            headers=base_headers,
        )

    def delete_item(self, item_id: str) -> bool:
        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                row = conn.execute("SELECT stored_name FROM shared_items WHERE id = ?", (item_id,)).fetchone()
                if row is None:
                    return False
                stored = str(row["stored_name"] or "")
                if stored:
                    (self.shared_dir() / stored).unlink(missing_ok=True)
                conn.execute("DELETE FROM shared_items WHERE id = ?", (item_id,))
                conn.commit()
                return True
            finally:
                conn.close()

    def clear_all(self) -> int:
        self._ensure_schema()
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute("SELECT stored_name FROM shared_items").fetchall()
                for r in rows:
                    stored = str(r["stored_name"] or "")
                    if stored:
                        (self.shared_dir() / stored).unlink(missing_ok=True)
                cur = conn.execute("DELETE FROM shared_items")
                conn.commit()
                return cur.rowcount
            finally:
                conn.close()

    def open_on_tv(self, item_id: str) -> dict[str, Any]:
        row = self.get_item_row(item_id)
        item = self._row_to_dict(row)
        if item["kind"] == "text":
            url = validate_external_http_url(item["detected_url"] or item["text_content"])
        else:
            if not item["preview_kind"]:
                raise HTTPException(
                    status_code=400,
                    detail="Solo se pueden abrir en TV imágenes (JPG/PNG/WEBP) o videos (MP4/WEBM).",
                )
            url = f"http://127.0.0.1:{BRANDING.default_port}/api/share/files/{item_id}?inline=1"

        monitors = os_adapter.get_monitors()
        disp_cfg = config_manager.get_section("displays")
        tv_mon_id = disp_cfg.get("tv_monitor_id")
        target_mon = next((m for m in monitors if getattr(m, "id", None) == tv_mon_id), None)
        if target_mon is None:
            non_primary = [m for m in monitors if not getattr(m, "is_primary", False)]
            target_mon = non_primary[0] if non_primary else (monitors[0] if monitors else None)

        res = os_adapter.launch_app_url(
            url=url,
            fullscreen=True,
            target_monitor=target_mon,
            profile_name="share_tv",
        )
        return {"ok": bool(res.get("ok", True)), "url": url, "result": res}


share_manager = ShareManager()

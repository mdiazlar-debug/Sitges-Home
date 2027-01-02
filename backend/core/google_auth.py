"""Optional Google OAuth 2.0 (Authorization Code + PKCE + loopback) and Drive appDataFolder sync.

- 100% optional: Sitges Home works fully in Guest mode without any Google account.
- OAuth client credentials are provided by the user via %APPDATA%\\sitges-home\\google_oauth_client.json (outside repo).
- Tokens (access_token, refresh_token) are stored exclusively in OS keyring, never in config.json, SQLite, or logs.
- Backups are encrypted locally (.sitgesbackup) BEFORE uploading to Google Drive appDataFolder.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import logging
import os
import secrets
import sys
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from backend.core.backup import build_backup_filename, export_backup_bytes, import_backup_bytes
from backend.core.branding import BRANDING
from backend.core.config import config_manager

logger = logging.getLogger("sitges_home.google_auth")

GOOGLE_AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URI = "https://www.googleapis.com/oauth2/v3/userinfo"
GOOGLE_DRIVE_FILES_URI = "https://www.googleapis.com/drive/v3/files"
GOOGLE_DRIVE_UPLOAD_URI = "https://www.googleapis.com/upload/drive/v3/files"

GOOGLE_SCOPES = [
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/drive.appdata",
]

KEYRING_TOKENS_KEY = "google_oauth_tokens"


def generate_pkce_pair() -> tuple[str, str]:
    """Genera (code_verifier, code_challenge S256) conforme a RFC 7636."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode("ascii").rstrip("=")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return (verifier, challenge)


def _client_config_path() -> Path:
    return config_manager.data_dir / "google_oauth_client.json"


def _embedded_client_config_path() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "backend" / "oauth_client_embedded.json"
        if cand.is_file():
            return cand
    if getattr(sys, "frozen", False):
        exe_cand = Path(sys.executable).resolve().parent / "_internal" / "backend" / "oauth_client_embedded.json"
        if exe_cand.is_file():
            return exe_cand
    return Path(__file__).resolve().parent.parent / "oauth_client_embedded.json"


def _parse_client_json_file(path: Path) -> dict[str, str] | None:
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        block = raw.get("installed") or raw.get("web") or raw
        client_id = str(block.get("client_id") or "").strip()
        client_secret = str(block.get("client_secret") or "").strip()
        if not client_id:
            return None
        return {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": str(block.get("auth_uri") or GOOGLE_AUTH_URI),
            "token_uri": str(block.get("token_uri") or GOOGLE_TOKEN_URI),
        }
    except Exception:
        return None


def _resolve_client_config() -> tuple[dict[str, str] | None, str]:
    """Prioridad: 1) override usuario en AppData, 2) cliente embebido en build, 3) ninguno."""
    user_cfg = _parse_client_json_file(_client_config_path())
    if user_cfg is not None:
        return (user_cfg, "user")
    emb_cfg = _parse_client_json_file(_embedded_client_config_path())
    if emb_cfg is not None:
        return (emb_cfg, "embedded")
    return (None, "none")


def _load_client_config() -> dict[str, str] | None:
    cfg, _src = _resolve_client_config()
    return cfg


def format_oauth_error_es(error_code: str | None) -> str:
    code = str(error_code or "").strip()
    if code == "access_denied":
        return (
            "Google denegó el acceso (access_denied). Si el proyecto de Google Cloud está en modo Prueba, "
            "tu cuenta de Google debe estar habilitada como usuario de prueba, o podés cargar tu propio "
            "client_secret.json en la sección Avanzado."
        )
    if not code:
        return "No se pudo completar el inicio de sesión con Google."
    return f"Inicio de sesión cancelado o rechazado por Google ({code})."


def _mask_client_id(cid: str) -> str:
    if len(cid) <= 12:
        return "***"
    return f"{cid[:6]}…{cid[-8:]}"


class GoogleDriveAuthManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._login_in_progress = False
        self._last_login_error: str | None = None
        self._auth_event_cb: Callable[[dict[str, Any]], None] | None = None

    def set_event_callback(self, cb: Callable[[dict[str, Any]], None]) -> None:
        self._auth_event_cb = cb

    def _emit_auth_change(self) -> None:
        if self._auth_event_cb:
            try:
                self._auth_event_cb(self.get_status())
            except Exception:
                pass

    def get_status(self) -> dict[str, Any]:
        client_cfg, client_source = _resolve_client_config()
        has_user_override = _parse_client_json_file(_client_config_path()) is not None
        has_embedded_client = _parse_client_json_file(_embedded_client_config_path()) is not None
        auth_status = config_manager.get_auth_status()
        has_tokens = bool(self._read_tokens())
        return {
            **auth_status,
            "configured": client_cfg is not None,
            "client_source": client_source,
            "has_user_override": has_user_override,
            "has_embedded_client": has_embedded_client,
            "client_id_masked": _mask_client_id(client_cfg["client_id"]) if client_cfg else None,
            "authenticated": bool(auth_status.get("authenticated")) and has_tokens,
            "login_in_progress": self._login_in_progress,
            "last_error": self._last_login_error,
            "scope_note": "Acceso mínimo drive.appdata (carpeta privada de la app en Google Drive).",
            "setup_guide": [
                "Creá un proyecto en Google Cloud Console y habilitá la API de Google Drive.",
                "En Credenciales, creá un ID de cliente OAuth 2.0 de tipo 'Aplicación de escritorio' y descargá el JSON.",
                "Cargá ese archivo client_secret.json aquí abajo (se guarda localmente fuera del repositorio).",
            ],
        }

    def save_client_config(self, raw_json: str) -> dict[str, Any]:
        try:
            parsed = json.loads(raw_json)
        except Exception as exc:
            raise ValueError("El archivo no es un JSON válido.") from exc

        block = parsed.get("installed") or parsed.get("web") or parsed
        client_id = str(block.get("client_id") or "").strip()
        if not client_id:
            raise ValueError("El JSON no contiene un campo 'client_id' válido (Desktop OAuth client).")

        path = _client_config_path()
        path.write_text(json.dumps(parsed, indent=2, ensure_ascii=False), encoding="utf-8")
        self._last_login_error = None
        return self.get_status()

    def remove_client_config(self) -> dict[str, Any]:
        self.logout()
        _client_config_path().unlink(missing_ok=True)
        return self.get_status()

    def _read_tokens(self) -> dict[str, Any] | None:
        raw = config_manager.get_secret(KEYRING_TOKENS_KEY)
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) and data.get("access_token") else None
        except Exception:
            return None

    def _save_tokens(self, tokens: dict[str, Any]) -> bool:
        return config_manager.set_secret(KEYRING_TOKENS_KEY, json.dumps(tokens, ensure_ascii=False))

    def start_oauth_login(self, open_browser: bool = True) -> dict[str, Any]:
        client_cfg = _load_client_config()
        if client_cfg is None:
            return {
                "ok": False,
                "configured": False,
                "error": "Sincronización con Drive no configurada. Cargá primero tu archivo client_secret.json de Google Cloud.",
            }

        verifier, challenge = generate_pkce_pair()
        state = secrets.token_urlsafe(24)

        result_holder: dict[str, Any] = {}
        done_event = threading.Event()

        class _CallbackHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, _format: str, *_args: Any) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/callback":
                    self.send_response(404)
                    self.end_headers()
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                result_holder["code"] = (qs.get("code") or [None])[0]
                result_holder["state"] = (qs.get("state") or [None])[0]
                result_holder["error"] = (qs.get("error") or [None])[0]

                ok_html = (
                    "<!doctype html><html lang='es'><head><meta charset='utf-8'>"
                    "<title>Sitges Home · Google</title>"
                    "<style>body{background:#0B1220;color:#F8FAFC;font-family:Inter,system-ui,sans-serif;"
                    "display:flex;align-items:center;justify-content:center;height:100vh;margin:0}"
                    ".card{background:#0F172A;border:1px solid #1E293B;border-radius:16px;padding:32px;max-width:420px;text-align:center}"
                    "h1{color:#10B981;font-size:20px;margin:0 0 8px}p{color:#94A3B8;font-size:14px;margin:0}</style></head>"
                    "<body><div class='card'><h1>¡Autenticación recibida!</h1>"
                    "<p>Ya podés cerrar esta pestaña y volver a Sitges Home.</p></div></body></html>"
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(ok_html.encode("utf-8"))
                done_event.set()

        server = http.server.HTTPServer(("127.0.0.1", 0), _CallbackHandler)
        port = server.server_address[1]
        redirect_uri = f"http://127.0.0.1:{port}/callback"

        params = {
            "client_id": client_cfg["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(GOOGLE_SCOPES),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "access_type": "offline",
            "prompt": "consent",
        }
        auth_url = f"{client_cfg['auth_uri']}?{urllib.parse.urlencode(params)}"

        self._login_in_progress = True
        self._last_login_error = None

        def _wait_worker() -> None:
            server.timeout = 1.0
            deadline = time.monotonic() + 180.0
            try:
                while not done_event.is_set() and time.monotonic() < deadline:
                    server.handle_request()
                if not done_event.is_set():
                    self._last_login_error = "Tiempo de espera agotado para iniciar sesión con Google."
                    return
                if result_holder.get("error"):
                    self._last_login_error = format_oauth_error_es(result_holder.get("error"))
                    return
                if result_holder.get("state") != state or not result_holder.get("code"):
                    self._last_login_error = "Respuesta OAuth inválida (state/code)."
                    return
                self._exchange_code_for_tokens(
                    client_cfg=client_cfg,
                    code=str(result_holder["code"]),
                    verifier=verifier,
                    redirect_uri=redirect_uri,
                )
            except Exception as exc:
                self._last_login_error = f"Error completando OAuth Google: {exc}"
                logger.warning("Error OAuth Google: %s", exc)
            finally:
                try:
                    server.server_close()
                except Exception:
                    pass
                self._login_in_progress = False
                self._emit_auth_change()

        threading.Thread(target=_wait_worker, daemon=True).start()

        if open_browser:
            try:
                if sys.platform == "win32":
                    os.startfile(auth_url)  # type: ignore[attr-defined]
                else:
                    webbrowser.open(auth_url)
            except Exception as exc:
                logger.warning("No se pudo abrir el navegador para OAuth Google: %s", exc)

        return {"ok": True, "auth_url": auth_url, "redirect_uri": redirect_uri}

    def _exchange_code_for_tokens(
        self,
        client_cfg: dict[str, str],
        code: str,
        verifier: str,
        redirect_uri: str,
    ) -> dict[str, Any]:
        form_data = {
            "client_id": client_cfg["client_id"],
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }
        if client_cfg.get("client_secret"):
            form_data["client_secret"] = client_cfg["client_secret"]

        with httpx.Client(timeout=15.0) as client:
            tok_resp = client.post(client_cfg["token_uri"], data=form_data)
            tok_resp.raise_for_status()
            tok = tok_resp.json()

            access_token = str(tok.get("access_token") or "")
            if not access_token:
                raise RuntimeError("Google no devolvió access_token.")

            expires_in = int(tok.get("expires_in", 3600))
            stored_tokens = {
                "access_token": access_token,
                "refresh_token": str(tok.get("refresh_token") or ""),
                "expires_at": time.time() + max(60, expires_in - 60),
                "token_type": str(tok.get("token_type") or "Bearer"),
            }
            self._save_tokens(stored_tokens)

            # Obtener perfil básico (nombre, email, foto)
            prof_resp = client.get(
                GOOGLE_USERINFO_URI,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            profile = prof_resp.json() if prof_resp.status_code == 200 else {}

        config_manager.update_section(
            "auth",
            {
                "authenticated": True,
                "mode": "google",
                "provider": "google",
                "display_name": str(profile.get("name") or profile.get("email") or "Cuenta Google"),
                "email": profile.get("email"),
                "avatar_url": profile.get("picture"),
            },
        )
        self._last_login_error = None
        return self.get_status()

    def _get_valid_access_token(self) -> str:
        tokens = self._read_tokens()
        if not tokens:
            raise RuntimeError("No hay una sesión de Google activa.")
        if time.time() < float(tokens.get("expires_at", 0)):
            return str(tokens["access_token"])

        refresh_token = str(tokens.get("refresh_token") or "")
        client_cfg = _load_client_config()
        if not refresh_token or not client_cfg:
            raise RuntimeError("La sesión de Google venció. Volvé a iniciar sesión.")

        form_data = {
            "client_id": client_cfg["client_id"],
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
        if client_cfg.get("client_secret"):
            form_data["client_secret"] = client_cfg["client_secret"]

        with httpx.Client(timeout=15.0) as client:
            resp = client.post(client_cfg["token_uri"], data=form_data)
            resp.raise_for_status()
            tok = resp.json()

        access_token = str(tok.get("access_token") or "")
        if not access_token:
            raise RuntimeError("No se pudo renovar el token de Google.")
        tokens["access_token"] = access_token
        tokens["expires_at"] = time.time() + max(60, int(tok.get("expires_in", 3600)) - 60)
        self._save_tokens(tokens)
        return access_token

    def logout(self) -> dict[str, Any]:
        config_manager.delete_secret(KEYRING_TOKENS_KEY)
        config_manager.update_section(
            "auth",
            {
                "authenticated": False,
                "mode": "guest",
                "provider": None,
                "display_name": "Invitado",
                "email": None,
                "avatar_url": None,
            },
        )
        self._last_login_error = None
        self._emit_auth_change()
        return self.get_status()

    # =========================================================================
    # Google Drive appDataFolder Backups
    # =========================================================================
    def list_drive_backups(self) -> list[dict[str, Any]]:
        token = self._get_valid_access_token()
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                GOOGLE_DRIVE_FILES_URI,
                params={
                    "spaces": "appDataFolder",
                    "fields": "files(id,name,createdTime,modifiedTime,size,appProperties)",
                    "orderBy": "modifiedTime desc",
                    "pageSize": 30,
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            files = resp.json().get("files", [])
        out: list[dict[str, Any]] = []
        for f in files:
            name = str(f.get("name") or "")
            props = f.get("appProperties") if isinstance(f.get("appProperties"), dict) else {}
            inc_sec: bool | None = None
            if "includes_secrets" in props:
                inc_sec = str(props["includes_secrets"]).lower() == "true"
            elif "_con_claves." in name.lower():
                inc_sec = True
            elif "_sin_claves." in name.lower():
                inc_sec = False
            out.append(
                {
                    "id": f.get("id"),
                    "name": name,
                    "created_at": f.get("createdTime"),
                    "modified_at": f.get("modifiedTime"),
                    "size_bytes": int(f.get("size") or 0),
                    "includes_secrets": inc_sec,
                }
            )
        return out

    def upload_backup_to_drive(self, password: str, include_secrets: bool = True) -> dict[str, Any]:
        token = self._get_valid_access_token()
        # Cifrar SIEMPRE en local ANTES de subir a Drive
        encrypted_bytes, meta = export_backup_bytes(password=password, include_secrets=include_secrets)
        filename = str(meta.get("filename") or build_backup_filename(include_secrets))

        boundary = f"sitges_{secrets.token_hex(12)}"
        file_meta = json.dumps(
            {
                "name": filename,
                "parents": ["appDataFolder"],
                "appProperties": {"includes_secrets": "true" if include_secrets else "false"},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        body = (
            f"--{boundary}\r\n"
            f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
        ).encode("utf-8") + file_meta + (
            f"\r\n--{boundary}\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8") + encrypted_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

        with httpx.Client(timeout=45.0) as client:
            resp = client.post(
                GOOGLE_DRIVE_UPLOAD_URI,
                params={"uploadType": "multipart", "fields": "id,name,size,modifiedTime"},
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": f"multipart/related; boundary={boundary}",
                },
                content=body,
            )
            resp.raise_for_status()
            uploaded = resp.json()

        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        config_manager.update_section("auth", {"last_backup_at": now_iso})
        self._emit_auth_change()
        return {"ok": True, "file": uploaded, "meta": meta}

    def restore_backup_from_drive(self, file_id: str, password: str) -> dict[str, Any]:
        token = self._get_valid_access_token()
        with httpx.Client(timeout=45.0) as client:
            resp = client.get(
                f"{GOOGLE_DRIVE_FILES_URI}/{urllib.parse.quote(file_id, safe='')}",
                params={"alt": "media"},
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            raw_bytes = resp.content
        return import_backup_bytes(raw_bytes, password=password)

    def delete_drive_backup(self, file_id: str) -> dict[str, Any]:
        token = self._get_valid_access_token()
        with httpx.Client(timeout=15.0) as client:
            resp = client.delete(
                f"{GOOGLE_DRIVE_FILES_URI}/{urllib.parse.quote(file_id, safe='')}",
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
        return {"ok": True, "deleted": file_id}


google_auth_manager = GoogleDriveAuthManager()

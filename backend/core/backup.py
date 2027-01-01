"""Encrypted portable backup (.sitgesbackup) using Scrypt + AES-256-GCM.

Packages:
- config.json
- hub.db (consistent SQLite backup API snapshot)
- fixture JSON data files (apps, tuya/sonoff/wol/tv/ha configs)
- icons/* (local app favicons & custom images)
- Optional (off by default): secrets from OS keyring (encrypted inside the archive)

Explicitly excludes:
- models/ (Vosk, Whisper, Piper)
- certs/ (Android TV private certificates)
- browser_profiles/, backups/, logs, google_oauth_client.json
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from backend.core.branding import BRANDING
from backend.core.config import config_manager

BACKUP_FORMAT = "sitges-backup"
BACKUP_SCHEMA_VERSION = 1
SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32

EXCLUDED_TOP_FILES = {
    "google_oauth_client.json",
    "hub.db",
    "hub.db-wal",
    "hub.db-shm",
}

EXCLUDED_DIRS = {
    "models",
    "certs",
    "browser_profiles",
    "backups",
    "logs",
    "__pycache__",
}


def _derive_key(password: str, salt: bytes, n: int = SCRYPT_N, r: int = SCRYPT_R, p: int = SCRYPT_P) -> bytes:
    kdf = Scrypt(salt=salt, length=SCRYPT_DKLEN, n=n, r=r, p=p)
    return kdf.derive(password.encode("utf-8"))


def _collect_known_secrets() -> dict[str, str]:
    """Recopila secretos conocidos desde keyring para incluirlos SOLO si el usuario lo solicita explícitamente."""
    keys_to_check: list[str] = [
        "ai_api_key_gemini",
        "ai_api_key_groq",
        "ai_api_key_openrouter",
        "ai_api_key_mistral",
        "ai_api_key_openai",
        "ai_api_key_xai_grok",
        "ai_api_key_openai_compatible",
        "smartlife_session",
        "ha_long_lived_token",
    ]
    # Claves locales Tuya por dispositivo
    try:
        from backend.fixtures.tuya_lan.fixture import _load_devices

        for dev in _load_devices():
            did = dev.get("id")
            if did:
                keys_to_check.append(f"tuya_local_key_{did}")
    except Exception:
        pass

    secrets_map: dict[str, str] = {}
    for k in dict.fromkeys(keys_to_check):
        val = config_manager.get_secret(k)
        if val:
            secrets_map[k] = val
    return secrets_map


def _snapshot_sqlite_bytes(db_path: Path) -> bytes | None:
    if not db_path.is_file():
        return None
    tmp_fd, tmp_name = tempfile.mkstemp(suffix=".db")
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    try:
        src = sqlite3.connect(str(db_path))
        dst = sqlite3.connect(str(tmp_path))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)


def export_backup_bytes(
    password: str,
    include_secrets: bool = False,
    data_dir: Path | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Genera un archivo .sitgesbackup cifrado en memoria y devuelve (bytes, metadata)."""
    if not password or len(password) < 8:
        raise ValueError("La contraseña de respaldo debe tener al menos 8 caracteres.")

    root = (data_dir or config_manager.data_dir).resolve()
    zip_buf = io.BytesIO()
    packed_files: list[str] = []

    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. JSON files in root (config.json, apps.json, tuya_devices.json, etc.)
        for item in sorted(root.iterdir()):
            if item.is_file() and item.suffix.lower() == ".json" and item.name not in EXCLUDED_TOP_FILES:
                zf.write(item, arcname=item.name)
                packed_files.append(item.name)

        # 2. Consistent SQLite snapshot of hub.db
        db_bytes = _snapshot_sqlite_bytes(root / "hub.db")
        if db_bytes is not None:
            zf.writestr("hub.db", db_bytes)
            packed_files.append("hub.db")

        # 3. Local icons (icons/*)
        icons_dir = root / "icons"
        if icons_dir.is_dir():
            for icon_file in sorted(icons_dir.iterdir()):
                if icon_file.is_file():
                    arc = f"icons/{icon_file.name}"
                    zf.write(icon_file, arcname=arc)
                    packed_files.append(arc)

        # 4. Optional secrets from keyring + google_oauth_client.json (ONLY if user explicitly checked it)
        secrets_count = 0
        if include_secrets:
            secrets_map = _collect_known_secrets()
            secrets_count = len(secrets_map)
            zf.writestr("secrets.json", json.dumps(secrets_map, ensure_ascii=False))
            packed_files.append("secrets.json")

            oauth_client_path = root / "google_oauth_client.json"
            if oauth_client_path.is_file():
                zf.write(oauth_client_path, arcname="google_oauth_client.json")
                packed_files.append("google_oauth_client.json")

        # 5. Internal manifest
        internal_manifest = {
            "app_name": BRANDING.app_name,
            "app_version": BRANDING.app_version,
            "schema_version": BACKUP_SCHEMA_VERSION,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "includes_secrets": include_secrets,
            "files": packed_files,
        }
        zf.writestr("backup_manifest.json", json.dumps(internal_manifest, indent=2, ensure_ascii=False))

    plaintext_zip = zip_buf.getvalue()
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _derive_key(password, salt)
    aad = f"{BACKUP_FORMAT}:v{BACKUP_SCHEMA_VERSION}".encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext_zip, aad)
    sha256_ct = hashlib.sha256(ciphertext).hexdigest()

    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    envelope = {
        "format": BACKUP_FORMAT,
        "schema_version": BACKUP_SCHEMA_VERSION,
        "app_name": BRANDING.app_name,
        "app_version": BRANDING.app_version,
        "created_at": created_at,
        "includes_secrets": bool(include_secrets),
        "kdf": "scrypt",
        "kdf_params": {"n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P, "dklen": SCRYPT_DKLEN},
        "cipher": "AES-256-GCM",
        "salt_b64": base64.b64encode(salt).decode("ascii"),
        "nonce_b64": base64.b64encode(nonce).decode("ascii"),
        "sha256_ciphertext": sha256_ct,
        "ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"),
    }
    raw_out = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
    meta = {
        "created_at": created_at,
        "size_bytes": len(raw_out),
        "files_count": len(packed_files),
        "includes_secrets": bool(include_secrets),
        "secrets_count": secrets_count,
    }
    return (raw_out, meta)


def _create_pre_restore_snapshot(root: Path) -> str:
    backups_dir = root / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    snap_path = backups_dir / f"pre-restore-{ts}.zip"
    with zipfile.ZipFile(snap_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(root.iterdir()):
            if item.is_file() and item.suffix.lower() == ".json" and item.name not in EXCLUDED_TOP_FILES:
                zf.write(item, arcname=item.name)
        db_bytes = _snapshot_sqlite_bytes(root / "hub.db")
        if db_bytes is not None:
            zf.writestr("hub.db", db_bytes)
        icons_dir = root / "icons"
        if icons_dir.is_dir():
            for f in sorted(icons_dir.iterdir()):
                if f.is_file():
                    zf.write(f, arcname=f"icons/{f.name}")
    return str(snap_path)


def decrypt_backup_bytes(raw_bytes: bytes, password: str) -> tuple[bytes, dict[str, Any]]:
    """Valida el sobre, checksum y contraseña; devuelve (zip_plaintext, envelope_meta) sin tocar disco."""
    if not password:
        raise ValueError("Ingresá la contraseña del respaldo.")
    try:
        envelope = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise ValueError("El archivo no es un respaldo .sitgesbackup válido.") from exc

    if envelope.get("format") != BACKUP_FORMAT:
        raise ValueError("Formato de respaldo no reconocido.")

    try:
        salt = base64.b64decode(envelope["salt_b64"])
        nonce = base64.b64decode(envelope["nonce_b64"])
        ciphertext = base64.b64decode(envelope["ciphertext_b64"])
    except Exception as exc:
        raise ValueError("El archivo de respaldo está corrupto.") from exc

    expected_hash = str(envelope.get("sha256_ciphertext") or "")
    actual_hash = hashlib.sha256(ciphertext).hexdigest()
    if expected_hash and expected_hash != actual_hash:
        raise ValueError("Checksum inválido: el archivo de respaldo está dañado o incompleto.")

    kdf_p = envelope.get("kdf_params") or {}
    key = _derive_key(
        password,
        salt,
        n=int(kdf_p.get("n", SCRYPT_N)),
        r=int(kdf_p.get("r", SCRYPT_R)),
        p=int(kdf_p.get("p", SCRYPT_P)),
    )
    schema_v = int(envelope.get("schema_version", 1))
    aad = f"{BACKUP_FORMAT}:v{schema_v}".encode("utf-8")

    try:
        plaintext_zip = AESGCM(key).decrypt(nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise ValueError("Contraseña incorrecta o archivo de respaldo dañado.") from exc

    meta = {
        "app_name": envelope.get("app_name"),
        "app_version": envelope.get("app_version"),
        "schema_version": schema_v,
        "created_at": envelope.get("created_at"),
        "includes_secrets": bool(envelope.get("includes_secrets", False)),
    }
    return (plaintext_zip, meta)


def import_backup_bytes(
    raw_bytes: bytes,
    password: str,
    target_data_dir: Path | None = None,
    restore_secrets: bool = True,
) -> dict[str, Any]:
    """Valida e importa un archivo .sitgesbackup creando primero una copia preventiva local."""
    plaintext_zip, meta = decrypt_backup_bytes(raw_bytes, password)

    # Validar que el ZIP interno es íntegro antes de tocar cualquier archivo local
    try:
        with zipfile.ZipFile(io.BytesIO(plaintext_zip), mode="r") as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                raise ValueError(f"Archivo interno dañado: {bad_member}")
            members = zf.namelist()
    except zipfile.BadZipFile as exc:
        raise ValueError("El contenido descifrado del respaldo no es un archivo válido.") from exc

    is_live_dir = target_data_dir is None
    root = (target_data_dir or config_manager.data_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)

    # Copia preventiva de los datos actuales antes de restaurar
    pre_restore_path = _create_pre_restore_snapshot(root)

    restored_files: list[str] = []
    restored_secrets = 0

    with zipfile.ZipFile(io.BytesIO(plaintext_zip), mode="r") as zf:
        for member in members:
            if member == "backup_manifest.json" or member.endswith("/"):
                continue
            # Protección estricta contra path traversal
            norm = member.replace("\\", "/")
            if norm.startswith("/") or ".." in norm.split("/"):
                continue

            if norm == "secrets.json":
                if restore_secrets and is_live_dir:
                    try:
                        sec_data = json.loads(zf.read(member).decode("utf-8"))
                        if isinstance(sec_data, dict):
                            for k, v in sec_data.items():
                                if isinstance(k, str) and isinstance(v, str) and v:
                                    if config_manager.set_secret(k, v):
                                        restored_secrets += 1
                    except Exception:
                        pass
                continue

            if norm == "google_oauth_client.json" and not restore_secrets:
                continue

            dest = (root / norm).resolve()
            if root not in dest.parents and dest != root:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = zf.read(member)
            tmp_dest = dest.with_suffix(dest.suffix + ".restore_tmp")
            tmp_dest.write_bytes(data)
            tmp_dest.replace(dest)
            restored_files.append(norm)

    # Recargar config y scheduler si se restauró sobre el directorio activo
    if is_live_dir:
        config_manager._config = config_manager._load()
        try:
            from backend.core.scheduler import automation_manager

            automation_manager.sync_all_jobs()
        except Exception:
            pass
        config_manager.log_event("info", "backup", f"Respaldo restaurado ({len(restored_files)} archivos)")

    return {
        "ok": True,
        "meta": meta,
        "restored_files": restored_files,
        "restored_secrets": restored_secrets,
        "pre_restore_backup": pre_restore_path,
        "restart_recommended": True,
        "tv_relink_note": "Si cambiás de PC, puede hacer falta volver a emparejar tu Smart TV TCL con PIN.",
    }

"""Encrypted portable backup (.sitgesbackup) using Scrypt + AES-256-GCM.

Packages:
- config.json
- hub.db (consistent SQLite WAL checkpoint + backup API snapshot)
- fixture JSON data files (apps.json, tuya_devices.json, android_tvs.json, sonoff_devices.json, wol_devices.json, ha_config.json, etc.)
- icons/* (local app favicons & custom images)
- Optional (on by default in UI): secrets from OS keyring + google_oauth_client.json (encrypted inside the archive)

Explicitly excludes:
- models/ (Vosk, Whisper, Piper)
- certs/ (Android TV private TLS certificates)
- browser_profiles/, backups/, logs/
"""

from __future__ import annotations

import base64
import gc
import hashlib
import io
import json
import logging
import os
import sqlite3
import tempfile
import traceback
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from backend.core.branding import BRANDING
from backend.core.config import config_manager

logger = logging.getLogger("sitges_home.backup")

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
    "shared_files",
    "__pycache__",
}

# Tablas de hub.db ligadas a los dispositivos / sesiones de una PC física (se excluyen en export y restore)
# Nota: radio_stations SÍ se conserva en el respaldo (preferencias del usuario sin credenciales).
EXCLUDED_DB_TABLES = (
    "scenes",
    "schedules",
    "pending_schedule_retries",
    "timers",
    "remote_sessions",
    "shared_items",
    "conditional_rules",
    "presence_devices",
)


def build_backup_filename(include_secrets: bool) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = "con_claves" if include_secrets else "sin_claves"
    return f"{BRANDING.app_slug}_{ts}_{suffix}{BRANDING.backup_extension}"


def _derive_key(password: str, salt: bytes, n: int = SCRYPT_N, r: int = SCRYPT_R, p: int = SCRYPT_P) -> bytes:
    kdf = Scrypt(salt=salt, length=SCRYPT_DKLEN, n=n, r=r, p=p)
    return kdf.derive(password.encode("utf-8"))


def _collect_known_secrets(root: Path) -> dict[str, str]:
    """Recopila secretos portables desde keyring para incluirlos cifrados cuando include_secrets=True.

    Nota: smartlife_cloud_session NO se exporta porque Tuya usa tokens rotativos de un solo uso
    vinculados a un único equipo (compartirlo entre 2 PCs provoca '(-9999999) sign invalid').
    """
    keys_to_check: list[str] = [
        "ai_api_key_gemini",
        "ai_api_key_groq",
        "ai_api_key_openrouter",
        "ai_api_key_mistral",
        "ai_api_key_openai",
        "ai_api_key_xai_grok",
        "ai_api_key_openai_compatible",
        "home_assistant_long_lived_token",
    ]
    # Claves locales Tuya por dispositivo
    tuya_path = root / "tuya_devices.json"
    if tuya_path.is_file():
        try:
            devs = json.loads(tuya_path.read_text(encoding="utf-8"))
            if isinstance(devs, list):
                for dev in devs:
                    did = dev.get("id") if isinstance(dev, dict) else None
                    if did:
                        keys_to_check.append(f"tuya_local_key_{did}")
        except Exception as exc:
            logger.warning("No se pudo leer tuya_devices.json para recolectar claves: %s", exc)

    # Claves locales Sonoff por dispositivo
    sonoff_path = root / "sonoff_devices.json"
    if sonoff_path.is_file():
        try:
            devs = json.loads(sonoff_path.read_text(encoding="utf-8"))
            if isinstance(devs, list):
                for dev in devs:
                    did = dev.get("id") if isinstance(dev, dict) else None
                    if did:
                        keys_to_check.append(f"sonoff_device_key_{did}")
        except Exception as exc:
            logger.warning("No se pudo leer sonoff_devices.json para recolectar claves: %s", exc)

    secrets_map: dict[str, str] = {}
    for k in dict.fromkeys(keys_to_check):
        val = config_manager.get_secret(k)
        if val:
            secrets_map[k] = val
    return secrets_map


def _clear_excluded_db_tables_conn(conn: sqlite3.Connection) -> list[str]:
    """Vacía las tablas de hub.db excluidas por seguridad (en copia temporal o tras restore)."""
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    cleared: list[str] = []
    for tbl in EXCLUDED_DB_TABLES:
        if tbl in tables:
            conn.execute(f"DELETE FROM {tbl}")
            cleared.append(tbl)
    if cleared:
        conn.commit()
    return cleared


def _snapshot_sqlite_bytes(db_path: Path, strip_machine_tables: bool = True) -> bytes | None:
    if not db_path.is_file():
        return None
    tmp_fd, tmp_name = tempfile.mkstemp(suffix=".db")
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    try:
        src = sqlite3.connect(str(db_path), timeout=10.0)
        try:
            try:
                src.execute("PRAGMA wal_checkpoint(FULL)")
            except Exception:
                pass
            dst = sqlite3.connect(str(tmp_path))
            try:
                src.backup(dst)
                if strip_machine_tables:
                    _clear_excluded_db_tables_conn(dst)
            finally:
                dst.close()
        finally:
            src.close()
        return tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)


def _sanitize_config_for_portable_backup(raw_bytes: bytes) -> bytes:
    """Elimina preferencias atadas a una PC física (IP LAN remota) y deja verbose_logging apagado en PROD."""
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
        if isinstance(data, dict):
            if isinstance(data.get("remote"), dict):
                data["remote"].pop("selected_ip", None)
            if isinstance(data.get("system"), dict):
                data["system"]["verbose_logging"] = False
        return json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
    except Exception:
        return raw_bytes


def _reset_cached_device_states(raw_bytes: bytes) -> tuple[bytes, bool]:
    """Limpia is_on/online cacheados en tuya_devices.json al restaurar para no mostrar estados falsos."""
    has_smartlife = False
    try:
        items = json.loads(raw_bytes.decode("utf-8"))
        if isinstance(items, list):
            for dev in items:
                if isinstance(dev, dict):
                    dev["is_on"] = None
                    dev["online"] = None
                    if dev.get("control_mode") == "smartlife_cloud":
                        has_smartlife = True
            return (json.dumps(items, indent=2, ensure_ascii=False).encode("utf-8"), has_smartlife)
    except Exception:
        pass
    return (raw_bytes, has_smartlife)


def export_backup_bytes(
    password: str,
    include_secrets: bool = True,
    data_dir: Path | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Genera un archivo .sitgesbackup cifrado en memoria y devuelve (bytes, metadata)."""
    if not password or len(password) < 8:
        raise ValueError("La contraseña de respaldo debe tener al menos 8 caracteres.")

    root = (data_dir or config_manager.data_dir).resolve()
    zip_buf = io.BytesIO()
    packed_files: list[str] = []

    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. JSON files in root (config.json, apps.json, tuya_devices.json, android_tvs.json, etc.)
        for item in sorted(root.iterdir()):
            if item.is_file() and item.suffix.lower() == ".json" and item.name not in EXCLUDED_TOP_FILES:
                if item.name == "config.json":
                    zf.writestr(item.name, _sanitize_config_for_portable_backup(item.read_bytes()))
                else:
                    zf.write(item, arcname=item.name)
                packed_files.append(item.name)

        # 2. Consistent SQLite snapshot of hub.db (with WAL checkpoint)
        db_bytes = _snapshot_sqlite_bytes(root / "hub.db")
        if db_bytes is not None:
            zf.writestr("hub.db", db_bytes)
            packed_files.append("hub.db")

        # 3. Local app custom icons (icons/*)
        icons_dir = root / "icons"
        icons_count = 0
        if icons_dir.is_dir():
            for icon_file in sorted(icons_dir.iterdir()):
                if icon_file.is_file():
                    arc = f"icons/{icon_file.name}"
                    zf.write(icon_file, arcname=arc)
                    packed_files.append(arc)
                    icons_count += 1

        # 4. Optional secrets from keyring + google_oauth_client.json
        secrets_count = 0
        if include_secrets:
            secrets_map = _collect_known_secrets(root)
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
            "includes_secrets": bool(include_secrets),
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
    filename = build_backup_filename(bool(include_secrets))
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
        "filename": filename,
        "created_at": created_at,
        "size_bytes": len(raw_out),
        "files_count": len(packed_files),
        "icons_count": icons_count,
        "includes_secrets": bool(include_secrets),
        "secrets_count": secrets_count,
    }
    logger.info(
        "[backup] export ok: filename=%s size=%d files=%d icons=%d includes_secrets=%s secrets=%d",
        filename,
        len(raw_out),
        len(packed_files),
        icons_count,
        bool(include_secrets),
        secrets_count,
    )
    return (raw_out, meta)


def _snapshot_sqlite_raw_bytes(db_path: Path) -> bytes | None:
    """Crea una copia consistente COMPLETA de hub.db (SIN vaciar ninguna tabla) para snapshots pre-restore."""
    if not db_path.is_file():
        return None
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        tmp_path = Path(tf.name)
    try:
        src = sqlite3.connect(str(db_path), timeout=5.0)
        try:
            try:
                src.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.OperationalError:
                pass
            dst = sqlite3.connect(str(tmp_path))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        return tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)


def _create_pre_restore_snapshot(root: Path, keep_last: int = 5) -> str:
    """Crea una copia local COMPLETA (sin vaciar tablas) antes de restaurar y rota dejando las últimas 5."""
    backups_dir = root / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    snap_path = backups_dir / f"pre_restore_{ts}.zip"
    with zipfile.ZipFile(snap_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(root.iterdir()):
            if item.is_file() and item.suffix.lower() == ".json" and item.name not in EXCLUDED_TOP_FILES:
                zf.write(item, arcname=item.name)
        db_bytes = _snapshot_sqlite_raw_bytes(root / "hub.db")
        if db_bytes is not None:
            zf.writestr("hub.db", db_bytes)
        icons_dir = root / "icons"
        if icons_dir.is_dir():
            for f in sorted(icons_dir.iterdir()):
                if f.is_file():
                    zf.write(f, arcname=f"icons/{f.name}")

    # Rotación: conservar solo las últimas N copias pre_restore_*
    try:
        snaps = sorted(
            [p for p in backups_dir.iterdir() if p.is_file() and p.name.startswith(("pre_restore_", "pre-restore-"))],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in snaps[max(1, keep_last) :]:
            old.unlink(missing_ok=True)
    except Exception as exc:
        logger.warning("[backup] error rotando snapshots pre_restore: %s", exc)

    logger.info("[backup] pre_restore snapshot creado: %s", snap_path)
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


def _summarize_restored_data(root: Path, restored_files: list[str]) -> dict[str, Any]:
    scenes_count = 0
    schedules_count = 0
    custom_devices_count = 0
    db_path = root / "hub.db"
    if db_path.is_file():
        try:
            conn = sqlite3.connect(str(db_path), timeout=5.0)
            try:
                tables = {
                    row[0]
                    for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                if "scenes" in tables:
                    scenes_count = int(conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0])
                if "schedules" in tables:
                    schedules_count = int(conn.execute("SELECT COUNT(*) FROM schedules").fetchone()[0])
                if "custom_device_configs" in tables:
                    custom_devices_count = int(
                        conn.execute("SELECT COUNT(*) FROM custom_device_configs").fetchone()[0]
                    )
            finally:
                conn.close()
        except Exception as exc:
            logger.warning("No se pudo resumir hub.db restaurado: %s", exc)

    apps_count = 0
    apps_path = root / "apps.json"
    if apps_path.is_file():
        try:
            parsed = json.loads(apps_path.read_text(encoding="utf-8"))
            if isinstance(parsed, list):
                apps_count = len(parsed)
        except Exception:
            pass

    devices_count = 0
    for dev_file in ("tuya_devices.json", "sonoff_devices.json", "wol_devices.json", "android_tvs.json"):
        p = root / dev_file
        if p.is_file():
            try:
                parsed = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(parsed, list):
                    devices_count += len(parsed)
            except Exception:
                pass

    location_configured = False
    cfg_path = root / "config.json"
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            loc = cfg.get("location") or {}
            location_configured = loc.get("latitude") is not None and loc.get("longitude") is not None
        except Exception:
            pass

    icons_count = sum(1 for f in restored_files if f.startswith("icons/"))
    return {
        "config_restored": "config.json" in restored_files,
        "location_configured": location_configured,
        "scenes_count": scenes_count,
        "schedules_count": schedules_count,
        "custom_devices_count": custom_devices_count,
        "apps_count": apps_count,
        "icons_count": icons_count,
        "devices_count": devices_count,
    }


def _replace_file_safe(dest: Path, data: bytes) -> None:
    """Reemplaza un archivo de forma atómica; si es hub.db elimina WAL/SHM residuales."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.name == "hub.db":
        gc.collect()
        for sidecar in (dest.with_name("hub.db-wal"), dest.with_name("hub.db-shm")):
            sidecar.unlink(missing_ok=True)

    tmp_dest = dest.with_suffix(dest.suffix + ".restore_tmp")
    tmp_dest.write_bytes(data)
    try:
        tmp_dest.replace(dest)
    except PermissionError:
        gc.collect()
        tmp_dest.replace(dest)
    finally:
        if tmp_dest.exists():
            tmp_dest.unlink(missing_ok=True)

    if dest.name == "hub.db":
        for sidecar in (dest.with_name("hub.db-wal"), dest.with_name("hub.db-shm")):
            sidecar.unlink(missing_ok=True)


def _count_db_tables(db_path: Path) -> dict[str, int]:
    counts: dict[str, int] = {
        "scenes": 0,
        "schedules": 0,
        "timers": 0,
        "conditional_rules": 0,
        "presence_devices": 0,
        "radio_stations": 0,
        "custom_device_configs": 0,
    }
    if not db_path.is_file():
        return counts
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for tbl in list(counts.keys()):
            if tbl in tables:
                try:
                    counts[tbl] = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                except Exception:
                    pass
    finally:
        conn.close()
    return counts


def preview_backup_bytes(
    raw_bytes: bytes,
    password: str,
    target_data_dir: Path | None = None,
) -> dict[str, Any]:
    """Descifra e inspecciona un .sitgesbackup en memoria sin modificar ningún archivo local."""
    plaintext_zip, meta = decrypt_backup_bytes(raw_bytes, password)
    try:
        with zipfile.ZipFile(io.BytesIO(plaintext_zip), mode="r") as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                raise ValueError(f"Archivo interno dañado: {bad_member}")
            members = [m.replace("\\", "/") for m in zf.namelist() if not m.endswith("/")]

            apps_count = 0
            if "apps.json" in members:
                try:
                    parsed = json.loads(zf.read("apps.json").decode("utf-8"))
                    if isinstance(parsed, list):
                        apps_count = len(parsed)
                except Exception:
                    pass

            devices_count = 0
            for dev_file in ("tuya_devices.json", "sonoff_devices.json", "wol_devices.json", "android_tvs.json"):
                if dev_file in members:
                    try:
                        parsed = json.loads(zf.read(dev_file).decode("utf-8"))
                        if isinstance(parsed, list):
                            devices_count += len(parsed)
                    except Exception:
                        pass

            icons_count = sum(1 for m in members if m.startswith("icons/"))
            has_config = "config.json" in members
            location_configured = False
            if has_config:
                try:
                    cfg = json.loads(zf.read("config.json").decode("utf-8"))
                    loc = cfg.get("location") or {}
                    location_configured = loc.get("latitude") is not None and loc.get("longitude") is not None
                except Exception:
                    pass

            secrets_count = 0
            if "secrets.json" in members:
                try:
                    sec = json.loads(zf.read("secrets.json").decode("utf-8"))
                    if isinstance(sec, dict):
                        secrets_count = len(
                            [k for k in sec.keys() if k not in ("smartlife_cloud_session", "smartlife_session")]
                        )
                except Exception:
                    pass

            db_counts = {
                "scenes": 0,
                "schedules": 0,
                "timers": 0,
                "conditional_rules": 0,
                "presence_devices": 0,
                "radio_stations": 0,
                "custom_device_configs": 0,
            }
            if "hub.db" in members:
                with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
                    tmp_db = Path(tf.name)
                try:
                    tmp_db.write_bytes(zf.read("hub.db"))
                    db_counts = _count_db_tables(tmp_db)
                finally:
                    tmp_db.unlink(missing_ok=True)
    except zipfile.BadZipFile as exc:
        raise ValueError("El contenido descifrado del respaldo no es un archivo válido.") from exc

    root = (target_data_dir or config_manager.data_dir).resolve()
    local_db = _count_db_tables(root / "hub.db")

    return {
        "ok": True,
        "meta": meta,
        "backup_contents": {
            "radios_count": db_counts["radio_stations"],
            "devices_count": devices_count,
            "custom_devices_count": db_counts["custom_device_configs"],
            "apps_count": apps_count,
            "icons_count": icons_count,
            "has_config": has_config,
            "location_configured": location_configured,
            "has_secrets": bool(meta.get("includes_secrets") or secrets_count > 0),
            "secrets_count": secrets_count,
            "legacy_scenes_count": db_counts["scenes"],
        },
        "local_preserved": {
            "scenes_count": local_db["scenes"],
            "schedules_count": local_db["schedules"],
            "timers_count": local_db["timers"],
            "conditional_rules_count": local_db["conditional_rules"],
            "presence_devices_count": local_db["presence_devices"],
            "radios_count": local_db["radio_stations"],
        },
    }


def _deep_merge_dicts(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in incoming.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge_dicts(out[k], v)
        else:
            out[k] = v
    return out


def _merge_json_list_by_id(dest: Path, incoming_bytes: bytes, mode: str) -> bytes:
    """Fusiona listas JSON de dispositivos o apps por `id` en modo merge, sin borrar locales."""
    if mode == "replace" or not dest.is_file():
        return incoming_bytes
    try:
        inc = json.loads(incoming_bytes.decode("utf-8"))
        cur = json.loads(dest.read_text(encoding="utf-8"))
        if not isinstance(inc, list) or not isinstance(cur, list):
            return incoming_bytes
        existing_ids = {
            str(item.get("id")) for item in cur if isinstance(item, dict) and item.get("id") is not None
        }
        merged = list(cur)
        for item in inc:
            if isinstance(item, dict):
                iid = item.get("id")
                if iid is not None and str(iid) in existing_ids:
                    continue
                merged.append(item)
                if iid is not None:
                    existing_ids.add(str(iid))
            else:
                merged.append(item)
        return json.dumps(merged, indent=2, ensure_ascii=False).encode("utf-8")
    except Exception:
        return incoming_bytes


def _merge_sqlite_tables(
    backup_db_bytes: bytes,
    live_db_path: Path,
    *,
    mode: str,
    restore_radios: bool,
    restore_devices: bool,
    restore_legacy_scenes: bool,
) -> dict[str, int]:
    """Restaura tabla por tabla desde hub.db del backup hacia hub.db local SIN pisar nunca tablas excluidas."""
    stats = {
        "radios_added": 0,
        "radios_skipped": 0,
        "custom_devices_added": 0,
        "scenes_added": 0,
    }
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        tmp_src = Path(tf.name)
    try:
        tmp_src.write_bytes(backup_db_bytes)
        src = sqlite3.connect(str(tmp_src), timeout=5.0)
        src.row_factory = sqlite3.Row
        live_db_path.parent.mkdir(parents=True, exist_ok=True)
        dst = sqlite3.connect(str(live_db_path), timeout=5.0)
        dst.row_factory = sqlite3.Row
        try:
            src_tables = {
                r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            dst_tables = {
                r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }

            # 1. Radios (radio_stations): merge por station_uuid o URL normalizada
            if restore_radios and "radio_stations" in src_tables:
                if "radio_stations" not in dst_tables:
                    ddl_row = src.execute(
                        "SELECT sql FROM sqlite_master WHERE type='table' AND name='radio_stations'"
                    ).fetchone()
                    if ddl_row and ddl_row[0]:
                        dst.execute(ddl_row[0])
                        dst_tables.add("radio_stations")

                # Asegurar columnas extendidas en destino si el backup las trae
                src_cols = [r["name"] for r in src.execute("PRAGMA table_info(radio_stations)").fetchall()]
                dst_cols = {r["name"] for r in dst.execute("PRAGMA table_info(radio_stations)").fetchall()}
                for col_row in src.execute("PRAGMA table_info(radio_stations)").fetchall():
                    cname = col_row["name"]
                    if cname not in dst_cols:
                        ctype = col_row["type"] or "TEXT"
                        dst.execute(f"ALTER TABLE radio_stations ADD COLUMN {cname} {ctype}")
                        dst_cols.add(cname)

                if mode == "replace":
                    dst.execute("DELETE FROM radio_stations")

                existing_uuids: set[str] = set()
                existing_urls: set[str] = set()
                if "station_uuid" in dst_cols:
                    for r in dst.execute("SELECT station_uuid, url FROM radio_stations").fetchall():
                        if r["station_uuid"]:
                            existing_uuids.add(str(r["station_uuid"]).strip())
                        if r["url"]:
                            existing_urls.add(str(r["url"]).strip().lower())
                else:
                    for r in dst.execute("SELECT url FROM radio_stations").fetchall():
                        if r["url"]:
                            existing_urls.add(str(r["url"]).strip().lower())

                common_cols = [c for c in src_cols if c in dst_cols]
                placeholders = ",".join("?" for _ in common_cols)
                col_list = ",".join(common_cols)

                for row in src.execute(f"SELECT {col_list} FROM radio_stations").fetchall():
                    rdict = dict(row)
                    uid = str(rdict.get("station_uuid") or "").strip()
                    url_norm = str(rdict.get("url") or "").strip().lower()
                    if mode == "merge":
                        if (uid and uid in existing_uuids) or (url_norm and url_norm in existing_urls):
                            stats["radios_skipped"] += 1
                            continue
                    # Evitar colisión de primary key `id` en merge
                    if mode == "merge" and rdict.get("id"):
                        exists_id = dst.execute(
                            "SELECT 1 FROM radio_stations WHERE id = ?", (rdict["id"],)
                        ).fetchone()
                        if exists_id:
                            import uuid as _uuid

                            rdict["id"] = _uuid.uuid4().hex[:10]
                    dst.execute(
                        f"INSERT INTO radio_stations ({col_list}) VALUES ({placeholders})",
                        [rdict[c] for c in common_cols],
                    )
                    if uid:
                        existing_uuids.add(uid)
                    if url_norm:
                        existing_urls.add(url_norm)
                    stats["radios_added"] += 1

            # 2. Dispositivos avanzados (custom_device_configs)
            if restore_devices and "custom_device_configs" in src_tables:
                if "custom_device_configs" not in dst_tables:
                    ddl_row = src.execute(
                        "SELECT sql FROM sqlite_master WHERE type='table' AND name='custom_device_configs'"
                    ).fetchone()
                    if ddl_row and ddl_row[0]:
                        dst.execute(ddl_row[0])
                        dst_tables.add("custom_device_configs")
                src_cols = [r["name"] for r in src.execute("PRAGMA table_info(custom_device_configs)").fetchall()]
                dst_cols = {r["name"] for r in dst.execute("PRAGMA table_info(custom_device_configs)").fetchall()}
                common_cols = [c for c in src_cols if c in dst_cols]
                if common_cols:
                    if mode == "replace":
                        dst.execute("DELETE FROM custom_device_configs")
                    placeholders = ",".join("?" for _ in common_cols)
                    col_list = ",".join(common_cols)
                    verb = "INSERT OR IGNORE" if mode == "merge" else "INSERT OR REPLACE"
                    for row in src.execute(f"SELECT {col_list} FROM custom_device_configs").fetchall():
                        cur = dst.execute(
                            f"{verb} INTO custom_device_configs ({col_list}) VALUES ({placeholders})",
                            [row[c] for c in common_cols],
                        )
                        if cur.rowcount > 0:
                            stats["custom_devices_added"] += 1

            # 3. Escenas legadas (SOLO si el usuario las marcó explícitamente)
            if restore_legacy_scenes and "scenes" in src_tables:
                if "scenes" not in dst_tables:
                    ddl_row = src.execute(
                        "SELECT sql FROM sqlite_master WHERE type='table' AND name='scenes'"
                    ).fetchone()
                    if ddl_row and ddl_row[0]:
                        dst.execute(ddl_row[0])
                        dst_tables.add("scenes")
                src_cols = [r["name"] for r in src.execute("PRAGMA table_info(scenes)").fetchall()]
                dst_cols = {r["name"] for r in dst.execute("PRAGMA table_info(scenes)").fetchall()}
                common_cols = [c for c in src_cols if c in dst_cols]
                if common_cols:
                    if mode == "replace":
                        dst.execute("DELETE FROM scenes")
                    placeholders = ",".join("?" for _ in common_cols)
                    col_list = ",".join(common_cols)
                    verb = "INSERT OR IGNORE" if mode == "merge" else "INSERT OR REPLACE"
                    for row in src.execute(f"SELECT {col_list} FROM scenes").fetchall():
                        cur = dst.execute(
                            f"{verb} INTO scenes ({col_list}) VALUES ({placeholders})",
                            [row[c] for c in common_cols],
                        )
                        if cur.rowcount > 0:
                            stats["scenes_added"] += 1

            dst.commit()
        finally:
            dst.close()
            src.close()
    finally:
        tmp_src.unlink(missing_ok=True)
    return stats


def import_backup_bytes(
    raw_bytes: bytes,
    password: str,
    target_data_dir: Path | None = None,
    restore_secrets: bool = True,
    *,
    mode: str = "merge",
    sections: dict[str, bool] | None = None,
) -> dict[str, Any]:
    """Restaura un .sitgesbackup de forma segura:
    - Crea respaldo automático íntegro (`pre_restore_<timestamp>.zip`, rota últimos 5) antes de tocar nada.
    - NUNCA borra ni pisa tablas excluidas locales (`scenes`, `schedules`, `timers`, `conditional_rules`,
      `presence_devices`, `shared_items`, `remote_sessions`, `stopwatch_logs`).
    - Soporta selección por sección (`radios`, `devices`, `apps`, `settings`, `legacy_scenes`) y modo
      `merge` (default, integra sin borrar lo existente) vs `replace` (reemplaza solo secciones elegidas).
    """
    clean_mode = mode if mode in ("merge", "replace") else "merge"
    sec_cfg = {
        "radios": True,
        "devices": True,
        "apps": True,
        "settings": True,
        "legacy_scenes": False,
    }
    if isinstance(sections, dict):
        for k in list(sec_cfg.keys()):
            if k in sections:
                sec_cfg[k] = bool(sections[k])

    plaintext_zip, meta = decrypt_backup_bytes(raw_bytes, password)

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

    # 1. Respaldo automático obligatorio e íntegro antes de aplicar cambios
    pre_restore_path = _create_pre_restore_snapshot(root, keep_last=5)

    restored_files: list[str] = []
    warnings: list[str] = []
    secrets_included = bool(meta.get("includes_secrets", False) or ("secrets.json" in members))
    secrets_restored = 0
    secrets_failed = 0
    machine_bound_secrets = {"smartlife_cloud_session", "smartlife_session"}
    db_merge_stats = {
        "radios_added": 0,
        "radios_skipped": 0,
        "custom_devices_added": 0,
        "scenes_added": 0,
    }

    device_json_files = {
        "tuya_devices.json",
        "sonoff_devices.json",
        "wol_devices.json",
        "android_tvs.json",
        "ha_config.json",
    }

    try:
        with zipfile.ZipFile(io.BytesIO(plaintext_zip), mode="r") as zf:
            for member in members:
                if member == "backup_manifest.json" or member.endswith("/"):
                    continue
                norm = member.replace("\\", "/")
                if norm.startswith("/") or ".." in norm.split("/"):
                    continue

                if norm == "secrets.json":
                    if restore_secrets and sec_cfg["settings"]:
                        try:
                            sec_data = json.loads(zf.read(member).decode("utf-8"))
                            if isinstance(sec_data, dict):
                                for k, v in sec_data.items():
                                    if k in machine_bound_secrets:
                                        continue
                                    if isinstance(k, str) and isinstance(v, str) and v:
                                        if config_manager.set_secret(k, v):
                                            secrets_restored += 1
                                        else:
                                            secrets_failed += 1
                                            warnings.append(f"No se pudo guardar la clave '{k}' en el almacén de Windows.")
                        except Exception as exc:
                            secrets_failed += 1
                            logger.error("Error restaurando secrets.json:\n%s", traceback.format_exc())
                            warnings.append(f"Error restaurando claves del respaldo: {exc}")
                    continue

                # hub.db: NUNCA pisar el archivo entero — fusionar/restaurar tabla por tabla
                if norm == "hub.db":
                    db_merge_stats = _merge_sqlite_tables(
                        zf.read(member),
                        root / "hub.db",
                        mode=clean_mode,
                        restore_radios=sec_cfg["radios"],
                        restore_devices=sec_cfg["devices"],
                        restore_legacy_scenes=sec_cfg["legacy_scenes"],
                    )
                    restored_files.append("hub.db")
                    continue

                # Filtrar por secciones elegidas
                if norm == "config.json" and not sec_cfg["settings"]:
                    continue
                if norm in device_json_files and not sec_cfg["devices"]:
                    continue
                if (norm == "apps.json" or norm.startswith("icons/")) and not sec_cfg["apps"]:
                    continue

                dest = (root / norm).resolve()
                if root not in dest.parents and dest != root:
                    continue
                data = zf.read(member)

                if norm == "config.json":
                    data = _sanitize_config_for_portable_backup(data)
                    if clean_mode == "merge" and dest.is_file():
                        try:
                            cur_cfg = json.loads(dest.read_text(encoding="utf-8"))
                            inc_cfg = json.loads(data.decode("utf-8"))
                            if isinstance(cur_cfg, dict) and isinstance(inc_cfg, dict):
                                merged_cfg = _deep_merge_dicts(cur_cfg, inc_cfg)
                                data = json.dumps(merged_cfg, indent=2, ensure_ascii=False).encode("utf-8")
                        except Exception:
                            pass
                elif norm == "tuya_devices.json":
                    data, _has_sl = _reset_cached_device_states(data)
                    data = _merge_json_list_by_id(dest, data, clean_mode)
                elif norm in ("sonoff_devices.json", "wol_devices.json", "android_tvs.json", "apps.json"):
                    data = _merge_json_list_by_id(dest, data, clean_mode)
                elif norm.startswith("icons/") and clean_mode == "merge" and dest.is_file():
                    # En modo merge no pisar íconos locales ya existentes
                    continue

                try:
                    _replace_file_safe(dest, data)
                    restored_files.append(norm)
                except Exception as exc:
                    logger.error("Error restaurando '%s':\n%s", norm, traceback.format_exc())
                    raise RuntimeError(f"No se pudo restaurar '{norm}': {exc}") from exc
    except RuntimeError:
        raise
    except Exception as exc:
        logger.error("Error inesperado en import_backup_bytes:\n%s", traceback.format_exc())
        raise RuntimeError(f"Error restaurando el respaldo: {exc}") from exc

    warnings.append(
        "Tus escenas, horarios, temporizadores, reglas condicionales, presencia Wi-Fi, archivos compartidos y sesiones locales se conservaron intactos."
    )
    if not secrets_included and sec_cfg["settings"]:
        warnings.append("Este respaldo fue creado sin claves: deberás volver a cargar tus API Keys de IA o token de Home Assistant.")

    # Recargar cachés en memoria si se restauró sobre el directorio activo
    if is_live_dir:
        try:
            with config_manager._lock:
                config_manager._config = config_manager._load_config()
            config_manager._init_db()
        except Exception as exc:
            logger.error("Error recargando config_manager tras restore:\n%s", traceback.format_exc())
            warnings.append(f"No se pudo recargar config.json en memoria: {exc}")

        try:
            from backend.core.scheduler import automation_manager

            automation_manager.sync_all_jobs()
        except Exception as exc:
            logger.warning("No se pudo recargar scheduler tras restore: %s", exc)

        try:
            from backend.core.weather import weather_service

            weather_service._cache = None
        except Exception:
            pass

        config_manager.log_event(
            "info",
            "backup",
            f"Respaldo restaurado (modo={clean_mode}, {len(restored_files)} archivos, {secrets_restored} claves, pre_restore={pre_restore_path})",
        )

    counts = _summarize_restored_data(root, restored_files)
    summary = {
        **counts,
        **db_merge_stats,
        "mode": clean_mode,
        "sections": sec_cfg,
        "scenes_excluded": not sec_cfg["legacy_scenes"],
        "schedules_excluded": True,
        "secrets_included": secrets_included,
        "secrets_restored": secrets_restored,
        "secrets_failed": secrets_failed,
        "missing_or_warnings": warnings,
    }
    logger.info("[backup] restore ok: mode=%s pre_restore=%s summary=%s", clean_mode, pre_restore_path, summary)

    return {
        "ok": True,
        "meta": meta,
        "restored_files": restored_files,
        "restored_secrets": secrets_restored,
        "summary": summary,
        "pre_restore_backup": pre_restore_path,
        "restart_recommended": True,
        "tv_relink_note": "Si cambiás de PC, puede hacer falta volver a emparejar tu Smart TV TCL con PIN.",
    }

"""Tests unitarios para restauración segura (preservación local, pre_restore íntegro, merge y preview)."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import zipfile
from pathlib import Path


def run_tests() -> None:
    tmp_src = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    tmp_dst = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    src_dir = Path(tmp_src.name)
    dst_dir = Path(tmp_dst.name)
    os.environ["SITGES_HOME_DATA_DIR"] = str(dst_dir)

    from backend.core.backup import (
        export_backup_bytes,
        import_backup_bytes,
        preview_backup_bytes,
    )
    from backend.core.radio_ambient import RadioAmbientManager

    # -------------------------------------------------------------------------
    # Preparar PC origen (dev) con 2 radios y 2 dispositivos Tuya
    # -------------------------------------------------------------------------
    ram_src = RadioAmbientManager(db_path=src_dir / "hub.db")
    ram_src.create_station(
        "Radio Compartida",
        "https://shared.example/stream.mp3",
        source="radio_browser",
        station_uuid="uuid-shared-1",
    )
    ram_src.create_station(
        "Radio Nueva Dev",
        "https://devonly.example/live.m3u8",
        source="radio_browser",
        station_uuid="uuid-dev-2",
        is_hls=True,
    )
    (src_dir / "tuya_devices.json").write_text(
        json.dumps(
            [
                {"id": "dev-shared", "name": "Sala (dev)", "is_on": True},
                {"id": "dev-new", "name": "Patio (dev)", "is_on": True},
            ]
        ),
        encoding="utf-8",
    )
    (src_dir / "config.json").write_text(
        json.dumps({"location": {"latitude": -38.95, "longitude": -68.05, "timezone": "America/Argentina/Buenos_Aires"}}),
        encoding="utf-8",
    )

    backup_blob, _meta = export_backup_bytes("ClaveSegura123!", include_secrets=False, data_dir=src_dir)

    # -------------------------------------------------------------------------
    # Preparar PC destino (prod) con escenas, horarios, timers, reglas, presencia,
    # 2 radios locales (1 repetida por UUID + 1 exclusiva local) y 2 dispositivos locales
    # -------------------------------------------------------------------------
    ram_dst = RadioAmbientManager(db_path=dst_dir / "hub.db")
    ram_dst.create_station(
        "Radio Compartida Local",
        "https://shared.example/stream.mp3",
        source="radio_browser",
        station_uuid="uuid-shared-1",
    )
    ram_dst.create_station(
        "Radio Exclusiva Prod",
        "https://prodonly.example/stream.mp3",
        source="manual",
    )

    conn = sqlite3.connect(dst_dir / "hub.db")
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS scenes (id TEXT PRIMARY KEY, name TEXT NOT NULL, enabled INTEGER DEFAULT 1)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schedules (id TEXT PRIMARY KEY, name TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS timers (id TEXT PRIMARY KEY, label TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS conditional_rules (id TEXT PRIMARY KEY, name TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS presence_devices (id TEXT PRIMARY KEY, name TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO scenes (id, name, enabled) VALUES ('sc1', 'Modo Cine Prod', 1)")
        conn.execute("INSERT INTO schedules (id, name) VALUES ('sh1', 'Luz noche')")
        conn.execute("INSERT INTO timers (id, label) VALUES ('tm1', 'Horno')")
        conn.execute("INSERT INTO conditional_rules (id, name) VALUES ('cr1', 'Auto-off estufa')")
        conn.execute("INSERT INTO presence_devices (id, name) VALUES ('pr1', 'Celular Maxi')")
        conn.commit()
    finally:
        conn.close()

    (dst_dir / "tuya_devices.json").write_text(
        json.dumps(
            [
                {"id": "dev-shared", "name": "Sala (prod)", "is_on": False},
                {"id": "dev-prod-only", "name": "Cocina (prod)", "is_on": True},
            ]
        ),
        encoding="utf-8",
    )

    # 1. Vista previa sin modificar disco
    prev = preview_backup_bytes(backup_blob, "ClaveSegura123!", target_data_dir=dst_dir)
    assert prev["ok"] is True
    assert prev["backup_contents"]["radios_count"] == 2
    assert prev["backup_contents"]["devices_count"] == 2
    assert prev["local_preserved"]["scenes_count"] == 1
    assert prev["local_preserved"]["conditional_rules_count"] == 1
    assert prev["local_preserved"]["presence_devices_count"] == 1
    print("[OK] 1. preview_backup_bytes reporta contenidos del backup y datos locales preservados")

    # 2. Restore en modo MERGE (default)
    res = import_backup_bytes(
        backup_blob,
        "ClaveSegura123!",
        target_data_dir=dst_dir,
        restore_secrets=False,
        mode="merge",
    )
    assert res["ok"] is True
    assert res["summary"]["mode"] == "merge"

    # Verificar que TODAS las tablas locales excluidas quedaron 100% intactas
    conn = sqlite3.connect(dst_dir / "hub.db")
    try:
        assert conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0] == 1
        assert conn.execute("SELECT name FROM scenes WHERE id='sc1'").fetchone()[0] == "Modo Cine Prod"
        assert conn.execute("SELECT COUNT(*) FROM schedules").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM timers").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM conditional_rules").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM presence_devices").fetchone()[0] == 1
    finally:
        conn.close()
    print("[OK] 2. Tablas locales (scenes, schedules, timers, conditional_rules, presence_devices) intactas")

    # Verificar merge de Radios (2 locales + 1 nueva de dev = 3 total, sin duplicar uuid-shared-1)
    radios_after = ram_dst.list_stations()
    assert len(radios_after) == 3, f"Esperaba 3 radios tras merge, obtuvo {len(radios_after)}: {radios_after}"
    assert res["summary"]["radios_added"] == 1
    assert res["summary"]["radios_skipped"] == 1

    # Verificar merge de Dispositivos (2 locales + 1 nuevo dev-new = 3 total, sin duplicar dev-shared)
    devs_after = json.loads((dst_dir / "tuya_devices.json").read_text(encoding="utf-8"))
    dev_ids = {d["id"] for d in devs_after}
    assert dev_ids == {"dev-shared", "dev-prod-only", "dev-new"}, f"Merge de dispositivos incorrecto: {dev_ids}"
    print("[OK] 3. Merge de Radios y Dispositivos (suma faltantes, no duplica, no borra locales)")

    # 4. Verificar respaldo automático pre_restore_*.zip con hub.db íntegro (incluyendo escenas locales!)
    pre_path = Path(res["pre_restore_backup"])
    assert pre_path.is_file() and pre_path.name.startswith("pre_restore_")
    with zipfile.ZipFile(pre_path, "r") as zf:
        assert "hub.db" in zf.namelist()
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
            snap_db = Path(tf.name)
        try:
            snap_db.write_bytes(zf.read("hub.db"))
            sconn = sqlite3.connect(snap_db)
            try:
                snap_scenes = sconn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0]
                assert snap_scenes == 1, f"El snapshot pre_restore debía conservar las escenas locales (got {snap_scenes})"
            finally:
                sconn.close()
        finally:
            snap_db.unlink(missing_ok=True)
    print("[OK] 4. Respaldo automático pre_restore_*.zip creado con hub.db íntegro (incluyendo escenas)")

    print("\nTODOS LOS TESTS DE RESTAURACIÓN SEGURA PASARON OK")


if __name__ == "__main__":
    run_tests()

"""Tests unitarios para Reglas Condicionales, Presencia Wi-Fi, Radios/Ambiente y Backup."""

from __future__ import annotations

import asyncio
import io
import json
import os
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


def run_all_tests() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        os.environ["SITGES_HOME_DATA_DIR"] = str(tmp_path)

        from backend.core.backup import EXCLUDED_DB_TABLES, export_backup_bytes, import_backup_bytes
        from backend.core.conditional_rules import ConditionalRulesManager
        from backend.core.config import ConfigManager, config_manager
        from backend.core.mobile_remote import RemoteManager
        from backend.core.presence import PresenceManager, is_in_hhmm_window
        from backend.core.radio_ambient import (
            RadioAmbientManager,
            compute_fade_volume,
            validate_stream_url,
        )
        from backend.core.router import hybrid_router
        from backend.core.scheduler import automation_manager

        # Redirigir config_manager a carpeta temporal limpia
        orig_data_dir = config_manager.data_dir
        orig_cfg_path = config_manager.config_path
        orig_db_path = config_manager.db_path
        config_manager.data_dir = tmp_path
        config_manager.config_path = tmp_path / "config.json"
        config_manager.db_path = tmp_path / "hub.db"
        config_manager._init_db()
        config_manager.update_section(
            "location",
            {
                "latitude": -38.9516,
                "longitude": -68.0591,
                "timezone": "America/Argentina/Buenos_Aires",
                "city_name": "Neuquén",
            },
        )

        try:
            # =================================================================
            # 1. REGLAS CONDICIONALES
            # =================================================================
            crm = ConditionalRulesManager()
            tts_spoken: list[str] = []
            crm.set_tts_callback(lambda t: tts_spoken.append(t))

            # 1a. Regla solar con offset
            solar_rule = crm.create_rule(
                {
                    "name": "Luz antes del atardecer",
                    "enabled": True,
                    "trigger_type": "solar",
                    "trigger_config": {"event": "sunset", "offset_minutes": -15, "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]},
                    "conditions": {},
                    "action": {"type": "tts", "text": "Atardecer cercano"},
                }
            )
            assert solar_rule["trigger_type"] == "solar"
            res_tts = crm.execute_rule(solar_rule["id"], force=True)
            assert res_tts["ok"] is True
            assert "Atardecer cercano" in tts_spoken

            # 1b. Respeto estricto a escenas deshabilitadas (enabled=False)
            automation_manager._init_tables()
            disabled_scene = automation_manager.create_scene(
                {
                    "name": "Escena Pausada Test",
                    "aliases": [],
                    "steps": [],
                    "announcement": "No debería sonar",
                    "enabled": False,
                }
            )
            scene_rule = crm.create_rule(
                {
                    "name": "Regla a escena pausada",
                    "enabled": True,
                    "trigger_type": "solar",
                    "trigger_config": {"event": "sunrise", "offset_minutes": 0},
                    "conditions": {},
                    "action": {"type": "scene", "scene_id": disabled_scene["id"]},
                }
            )
            res_disabled = crm.execute_rule(scene_rule["id"], force=True)
            assert res_disabled["ok"] is False, f"No debía correr escena deshabilitada: {res_disabled}"

            # 1c. Resiliencia ante escena/dispositivo inexistente (no lanza excepción)
            missing_rule = crm.create_rule(
                {
                    "name": "Regla equipo borrado",
                    "enabled": True,
                    "trigger_type": "solar",
                    "trigger_config": {"event": "sunset", "offset_minutes": 0},
                    "conditions": {},
                    "action": {"type": "scene", "scene_id": "no_existe_999"},
                }
            )
            res_missing = crm.execute_rule(missing_rule["id"], force=True)
            assert res_missing["ok"] is False

            # 1d. Clima con histéresis + cooldown
            weather_rule = crm.create_rule(
                {
                    "name": "Alerta calor",
                    "enabled": True,
                    "trigger_type": "weather",
                    "trigger_config": {
                        "metric": "temperature_2m",
                        "operator": ">",
                        "threshold": 30,
                        "hysteresis": 2,
                        "cooldown_minutes": 60,
                    },
                    "conditions": {},
                    "action": {"type": "tts", "text": "Hace más de 30 grados"},
                }
            )
            w_payload = {
                "available": True,
                "current": {"temperature": 33.0, "wind_speed": 10.0},
                "today": {"precipitation_probability_max": 5},
            }
            r1 = crm.evaluate_weather_and_duration_rules(weather_data=w_payload, now_ts=10000.0)
            assert any(item["rule_id"] == weather_rule["id"] for item in r1), f"Debía disparar regla clima: {r1}"
            # Segunda evaluación inmediata: bloqueada por histéresis/cooldown
            r2 = crm.evaluate_weather_and_duration_rules(weather_data=w_payload, now_ts=10060.0)
            assert not any(item["rule_id"] == weather_rule["id"] for item in r2), "No debía re-disparar por histéresis/cooldown"

            # 1e. Auto-apagado por duración
            dur_rule = crm.create_rule(
                {
                    "name": "Auto apagar estufa",
                    "enabled": True,
                    "trigger_type": "duration",
                    "trigger_config": {
                        "provider": "tuya_lan",
                        "device_id": "dev_estufa_1",
                        "duration_minutes": 1,
                        "tts_text": "Estufa apagada por seguridad",
                    },
                    "conditions": {},
                    "action": {
                        "type": "device",
                        "provider": "tuya_lan",
                        "device_id": "dev_estufa_1",
                        "on": False,
                        "tts_text": "Estufa apagada por seguridad",
                    },
                }
            )
            with patch(
                "backend.fixtures.tuya_lan.fixture._load_devices",
                return_value=[{"id": "dev_estufa_1", "name": "Estufa", "is_on": True}],
            ), patch(
                "backend.fixtures.tuya_lan.fixture.set_tuya_power",
                return_value={"ok": True, "on": False},
            ) as mock_power:
                # Primera lectura ON a t=20000, segunda a t=20090 (>60s)
                crm.evaluate_weather_and_duration_rules(
                    weather_data={"available": False},
                    device_states={"tuya_lan:dev_estufa_1": True},
                    now_ts=20000.0,
                )
                r_dur = crm.evaluate_weather_and_duration_rules(
                    weather_data={"available": False},
                    device_states={"tuya_lan:dev_estufa_1": True},
                    now_ts=20090.0,
                )
                assert any(item["rule_id"] == dur_rule["id"] for item in r_dur), f"Debía disparar auto-apagado: {r_dur}"
                mock_power.assert_called_once_with("dev_estufa_1", False)
                assert "Estufa apagada por seguridad" in tts_spoken

            # 1f. sync_all_jobs() sin crashear
            automation_manager.start()
            automation_manager.sync_all_jobs()
            automation_manager.stop()
            print("[OK] 1. Reglas condicionales (solar, clima+histéresis, duración, escena deshabilitada, sync_all_jobs)")

            # =================================================================
            # 2. PRESENCIA WI-FI
            # =================================================================
            pm = PresenceManager()
            presence_tts: list[str] = []
            pm.set_tts_callback(lambda t: presence_tts.append(t))
            pm.update_config(
                {
                    "enabled": True,
                    "present_hits_required": 2,
                    "away_after_minutes": 12,
                    "startup_grace_seconds": 60,
                    "greeting_enabled": True,
                    "greeting_text": "Hola Maxi, bienvenido",
                    "greeting_include_time": False,
                    "greeting_include_weather": False,
                    "quiet_hours_enabled": True,
                    "quiet_start_hhmm": "23:00",
                    "quiet_end_hhmm": "08:00",
                    "greeting_cooldown_minutes": 120,
                }
            )
            pdev = pm.add_device("Celular Maxi", "192.168.1.50", "aa:bb:cc:dd:ee:ff", enabled=True)
            assert pdev["mac"] == "aa:bb:cc:dd:ee:ff"

            # Ventana horaria nocturna (cruza medianoche)
            assert is_in_hhmm_window("23:30", "23:00", "08:00") is True
            assert is_in_hhmm_window("14:00", "23:00", "08:00") is False

            # Arranque: NO debe saludar aunque el celular ya esté presente
            base_ts = pm._started_at
            r_boot1 = pm.evaluate_poll(
                ping_fn=lambda _ip: True,
                arp_fn=lambda: {"192.168.1.50": "aa:bb:cc:dd:ee:ff"},
                now_ts=base_ts + 10.0,
                now_hhmm="15:00",
            )
            r_boot2 = pm.evaluate_poll(
                ping_fn=lambda _ip: True,
                arp_fn=lambda: {"192.168.1.50": "aa:bb:cc:dd:ee:ff"},
                now_ts=base_ts + 20.0,
                now_hhmm="15:01",
            )
            assert r_boot1.get("stabilizing") is True and r_boot2.get("stabilizing") is True
            assert len(presence_tts) == 0, "NO debe saludar al arrancar Sitges Home"

            # Finalizar gracia de arranque -> estabilizado en casa
            pm.evaluate_poll(
                ping_fn=lambda _ip: True,
                arp_fn=lambda: {"192.168.1.50": "aa:bb:cc:dd:ee:ff"},
                now_ts=base_ts + 80.0,
                now_hhmm="15:02",
            )
            assert pm._initialized is True and pm._was_home is True

            # Simular ausencia > 12 min -> transición Presente -> Ausente
            r_away = pm.evaluate_poll(
                ping_fn=lambda _ip: False,
                arp_fn=lambda: {},
                now_ts=base_ts + 80.0 + (15 * 60),
                now_hhmm="16:00",
            )
            assert r_away["home"] is False and r_away["transition"] == "left", f"Debía marcar ausente tras 15 min: {r_away}"

            # Transición real Ausente -> Presente (requiere 2 hits) fuera de horario silencio -> saluda
            t_arr = base_ts + 80.0 + (20 * 60)
            r_h1 = pm.evaluate_poll(
                ping_fn=lambda _ip: True,
                arp_fn=lambda: {"192.168.1.50": "aa:bb:cc:dd:ee:ff"},
                now_ts=t_arr,
                now_hhmm="18:00",
            )
            assert r_h1["home"] is False, "Con 1 hit todavía no debe cambiar"
            r_h2 = pm.evaluate_poll(
                ping_fn=lambda _ip: True,
                arp_fn=lambda: {"192.168.1.50": "aa:bb:cc:dd:ee:ff"},
                now_ts=t_arr + 45.0,
                now_hhmm="18:01",
            )
            assert r_h2["home"] is True and r_h2["transition"] == "arrived"
            assert len(presence_tts) == 1, f"Debía saludar al llegar: {presence_tts}"

            # Cooldown impide segundo saludo inmediato (10 min después)
            r_away2 = pm.evaluate_poll(
                ping_fn=lambda _ip: False,
                arp_fn=lambda: {},
                now_ts=t_arr + 45.0 + (15 * 60),
                now_hhmm="18:16",
            )
            assert r_away2["home"] is False
            pm.evaluate_poll(
                ping_fn=lambda _ip: True,
                arp_fn=lambda: {"192.168.1.50": "aa:bb:cc:dd:ee:ff"},
                now_ts=t_arr + 45.0 + (16 * 60),
                now_hhmm="18:17",
            )
            r_cool = pm.evaluate_poll(
                ping_fn=lambda _ip: True,
                arp_fn=lambda: {"192.168.1.50": "aa:bb:cc:dd:ee:ff"},
                now_ts=t_arr + 45.0 + (17 * 60),
                now_hhmm="18:18",
            )
            assert r_cool.get("greeting_skipped_reason") == "cooldown"
            assert len(presence_tts) == 1, "Cooldown de 120 min debía evitar repetir saludo"

            print("[OK] 2. Presencia Wi-Fi (sin saludo en arranque, histéresis, Ausente->Presente, cooldown, silencio)")

            # =================================================================
            # 3. RADIOS Y SONIDOS AMBIENTE + FADE-OUT + /remote 401 + VOZ CAPA 1
            # =================================================================
            ok_http, _ = validate_stream_url("https://stream.ejemplo.com/live.mp3")
            assert ok_http is True
            ok_js, _ = validate_stream_url("javascript:alert(1)")
            assert ok_js is False
            ok_file, _ = validate_stream_url("file:///C:/Windows/win.ini")
            assert ok_file is False

            # Cálculo de fade-out y ducking
            assert compute_fade_volume(0.8, 120, 60) == 0.8
            assert compute_fade_volume(0.8, 30, 60) == 0.4
            assert compute_fade_volume(0.8, 0, 60) == 0.0
            assert compute_fade_volume(1.0, None, 60, ducked=True, duck_factor=0.2) == 0.2

            ram = RadioAmbientManager(db_path=config_manager.db_path)
            st = ram.create_station("Radio Urbana", "https://stream.ejemplo.com/urbana.mp3", favorite=True)
            assert st["name"] == "Radio Urbana"

            # Voz Capa 1
            r_amb = hybrid_router.route("poné ruido de lluvia", simulate=True)
            assert r_amb["layer"] == "layer1" and r_amb["intent"] == "ambient_play"
            assert r_amb["params"]["ambient_id"] == "rain"

            r_amb2 = hybrid_router.route("poné ruido blanco", simulate=True)
            assert r_amb2["layer"] == "layer1" and r_amb2["params"]["ambient_id"] == "white"

            r_rad = hybrid_router.route("poné Radio Urbana", simulate=True)
            assert r_rad["layer"] == "layer1" and r_rad["intent"] == "radio_play"

            r_slp = hybrid_router.route("apagá la radio en treinta minutos", simulate=True)
            assert r_slp["layer"] == "layer1" and r_slp["intent"] == "radio_sleep_timer"
            assert r_slp["params"]["minutes"] == 30.0

            r_stp = hybrid_router.route("detené la radio", simulate=True)
            assert r_stp["layer"] == "layer1" and r_stp["intent"] == "radio_stop"

            # Seguridad /remote/api/radio/* -> 401 sin token
            rm = RemoteManager()
            client = TestClient(rm.app)
            assert client.get("/remote/api/radio/status").status_code == 401
            assert client.post("/remote/api/radio/stop").status_code == 401
            assert client.post("/remote/api/radio/play", json={"source_type": "ambient", "source_id": "rain"}).status_code == 401
            print("[OK] 3. Radios/Ambiente (URL validation, fade-out, ducking, Voz Capa 1, /remote 401)")

            # =================================================================
            # 4. BACKUP / RESTORE (excluye conditional_rules y presence_devices; CONSERVA radio_stations)
            # =================================================================
            assert "conditional_rules" in EXCLUDED_DB_TABLES
            assert "presence_devices" in EXCLUDED_DB_TABLES
            assert "radio_stations" not in EXCLUDED_DB_TABLES

            blob, meta = export_backup_bytes("ClaveSegura123!", include_secrets=False)
            assert meta["size_bytes"] > 100

            # Vaciar las 3 tablas en DB actual y restaurar
            conn = sqlite3.connect(config_manager.db_path)
            try:
                conn.execute("DELETE FROM radio_stations")
                conn.execute("DELETE FROM conditional_rules")
                conn.execute("DELETE FROM presence_devices")
                conn.commit()
            finally:
                conn.close()

            import_res = import_backup_bytes(blob, "ClaveSegura123!", restore_secrets=False)
            assert import_res["ok"] is True

            conn = sqlite3.connect(config_manager.db_path)
            try:
                n_radios = conn.execute("SELECT COUNT(*) FROM radio_stations").fetchone()[0]
                n_rules = conn.execute("SELECT COUNT(*) FROM conditional_rules").fetchone()[0]
                n_pres = conn.execute("SELECT COUNT(*) FROM presence_devices").fetchone()[0]
            finally:
                conn.close()

            assert n_radios == 1, f"radio_stations debía conservarse (got {n_radios})"
            assert n_rules == 0, f"conditional_rules debía excluirse (got {n_rules})"
            assert n_pres == 0, f"presence_devices debía excluirse (got {n_pres})"
            print("[OK] 4. Backup/Restore (conditional_rules=0, presence_devices=0, radio_stations=1)")

        finally:
            config_manager.data_dir = orig_data_dir
            config_manager.config_path = orig_cfg_path
            config_manager.db_path = orig_db_path

    print("\nTODOS LOS TESTS PASARON OK")


if __name__ == "__main__":
    run_all_tests()
